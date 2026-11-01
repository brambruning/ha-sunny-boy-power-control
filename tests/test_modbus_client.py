"""Protocol and power-control regression tests, without Home Assistant installed.

Run with: python3 -m unittest discover -s tests -v
"""

import asyncio
import importlib.util
from pathlib import Path
import struct
import sys
import types
import unittest
from unittest.mock import AsyncMock, Mock, call, patch

# Load just the standalone protocol module; the integration __init__ needs HA.
PACKAGE = "_sma_protocol_tests"
ROOT = Path(__file__).resolve().parents[1] / "custom_components/sma_sunny_boy_modbus"
package = types.ModuleType(PACKAGE)
package.__path__ = [str(ROOT)]
sys.modules[PACKAGE] = package
spec = importlib.util.spec_from_file_location(f"{PACKAGE}.modbus_client", ROOT / "modbus_client.py")
modbus = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = modbus
spec.loader.exec_module(modbus)


class WriteProtocolTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = modbus.SMAModbusClient("inverter")
        self.client._writer = Mock()
        self.client._writer.is_closing.return_value = False
        self.client._writer.drain = AsyncMock()
        self.client._reader = asyncio.StreamReader()

    def response(self, body, *, tid=1, protocol=0):
        self.client._reader.feed_data(struct.pack(">HHH", tid, protocol, len(body)) + body)

    async def test_valid_write_and_wire_encoding(self):
        self.response(struct.pack(">BBHH", 3, 0x10, 40214, 2))
        await self.client._write_u32_register(40214, 42)
        self.client._writer.write.assert_called_once_with(
            struct.pack(">HHHBBHHBHH", 1, 0, 11, 3, 0x10, 40214, 2, 4, 0, 42)
        )

    async def test_exception_retains_address_and_code(self):
        self.response(bytes([3, 0x90, 1]))
        with self.assertRaises(modbus.SMAModbusWriteError) as raised:
            await self.client._write_u32_register(40214, 42)
        self.assertEqual((raised.exception.address, raised.exception.code), (40214, 1))

    async def test_rejects_invalid_acknowledgements(self):
        for body, tid, protocol in [
            (struct.pack(">BBHH", 3, 0x10, 40212, 2), 1, 0),
            (struct.pack(">BBHH", 3, 0x10, 40214, 1), 1, 0),
            (struct.pack(">BBHH", 4, 0x10, 40214, 2), 1, 0),
            (bytes([3, 0x10]), 1, 0),
            (bytes([3, 0x90]), 1, 0),
            (struct.pack(">BBHH", 3, 0x10, 40214, 2), 2, 0),
            (struct.pack(">BBHH", 3, 0x10, 40214, 2), 1, 1),
        ]:
            with self.subTest(body=body, tid=tid, protocol=protocol):
                self.setUp()
                self.response(body, tid=tid, protocol=protocol)
                with self.assertRaises(modbus.SMAModbusError):
                    await self.client._write_u32_register(40214, 42)

    async def test_wire_exception_then_successful_retry_and_mode(self):
        self.response(bytes([3, 0x90, 1]), tid=1)
        self.response(struct.pack(">BBHH", 3, 0x10, 40214, 2), tid=2)
        self.response(struct.pack(">BBHH", 3, 0x10, 40210, 2), tid=3)
        with patch.object(modbus.asyncio, "sleep", new_callable=AsyncMock):
            await self.client.set_power_limit_percent(42)
        requests = [args.args[0] for args in self.client._writer.write.call_args_list]
        self.assertEqual([struct.unpack_from(">H", request, 0)[0] for request in requests], [1, 2, 3])
        self.assertEqual([struct.unpack_from(">H", request, 8)[0] for request in requests], [40214, 40214, 40210])
        self.assertEqual(len(self.client._reader._buffer), 0)

    async def test_login_rejection_stops_before_setpoint(self):
        self.response(bytes([3, 0x90, 1]))
        with patch.object(modbus.asyncio, "sleep", new_callable=AsyncMock):
            with self.assertRaises(modbus.SMAModbusWriteError) as raised:
                await self.client.set_power_limit_percent(42, "12345678")
        self.assertEqual(raised.exception.address, 43090)
        self.client._writer.write.assert_called_once()


class PowerControlTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = modbus.SMAModbusClient("inverter")
        self.write = self.client._write_u32_register = AsyncMock()
        self.sleep_patch = patch.object(modbus.asyncio, "sleep", new_callable=AsyncMock)
        self.sleep = self.sleep_patch.start()
        self.addCleanup(self.sleep_patch.stop)

    async def test_login_setpoint_mode_are_paced(self):
        events = Mock()
        events.attach_mock(self.write, "write")
        events.attach_mock(self.sleep, "sleep")
        await self.client.set_power_limit_percent(42, "12345678")
        self.assertEqual(events.mock_calls, [
            call.write(43090, 12345678), call.sleep(1.0),
            call.write(40214, 42), call.sleep(1.0),
            call.write(40210, 1078), call.sleep(1.0),
        ])

    async def test_transient_rejection_recovers(self):
        for code in (1, 6):
            with self.subTest(code=code):
                self.write.reset_mock(side_effect=True)
                self.write.side_effect = [modbus.SMAModbusWriteError(40214, code), None, None]
                await self.client.set_power_limit_percent(42)
                self.assertEqual(self.write.call_args_list, [
                    call(40214, 42), call(40214, 42), call(40210, 1078),
                ])

    async def test_repeated_rejection_is_bounded_and_propagates(self):
        self.write.side_effect = modbus.SMAModbusWriteError(40214, 1)
        with self.assertRaises(modbus.SMAModbusWriteError):
            await self.client.set_power_limit_percent(42)
        self.assertEqual(self.write.await_count, 3)
        self.assertEqual(self.sleep.call_args_list, [call(1.0), call(2.0), call(1.0)])

    async def test_permanent_errors_and_transport_errors_are_not_retried(self):
        for error in [
            modbus.SMAModbusWriteError(40214, 2),
            modbus.SMAModbusWriteError(40214, 3),
            modbus.SMAModbusError("Timeout writing address 40214"),
        ]:
            with self.subTest(error=error):
                self.write.reset_mock(side_effect=True)
                self.write.side_effect = error
                with self.assertRaises(modbus.SMAModbusError):
                    await self.client.set_power_limit_percent(42)
                self.write.assert_awaited_once_with(40214, 42)

    async def test_mode_retry_does_not_repeat_setpoint(self):
        self.write.side_effect = [None, modbus.SMAModbusWriteError(40210, 6), None]
        await self.client.set_power_limit_percent(42)
        self.assertEqual(self.write.call_args_list, [
            call(40214, 42), call(40210, 1078), call(40210, 1078),
        ])

    async def test_watts_uses_same_recovery(self):
        self.write.side_effect = [modbus.SMAModbusWriteError(40212, 1), None, None]
        await self.client.set_power_limit_watt(1200)
        self.assertEqual(self.write.call_args_list, [
            call(40212, 1200), call(40212, 1200), call(40210, 1077),
        ])

    async def test_invalid_login_is_not_written(self):
        for password in ("abc", "0", "4294967296", "１２３"):
            with self.subTest(password=password):
                with self.assertRaises(modbus.SMAModbusError):
                    await self.client.set_power_limit_percent(42, password)
        self.write.assert_not_awaited()

    async def test_simultaneous_changes_keep_setpoint_and_mode_together(self):
        real_sleep = asyncio.tasks.sleep

        async def yield_on_write(*args):
            await real_sleep(0)

        self.write.side_effect = yield_on_write
        await asyncio.gather(
            self.client.set_power_limit_percent(30),
            self.client.set_power_limit_percent(60),
        )
        self.assertEqual(self.write.call_args_list, [
            call(40214, 30), call(40210, 1078),
            call(40214, 60), call(40210, 1078),
        ])


if __name__ == "__main__":
    unittest.main()
