# SMA Sunny Boy Power Controller — Home Assistant Integration

<img src="logo.png" alt="SMA Sunny Boy Power Controller" width="120" align="right"/>

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://github.com/hacs/integration)

A local-polling Home Assistant integration for **SMA Sunny Boy** solar inverters using **Modbus TCP**.  
No cloud account required — communicates directly with the inverter on your local network.

![Device overview](images/entities.png)

---

## Features

| Entity | Type | Description |
|---|---|---|
| Current Power | Sensor | AC output power (W) |
| Today's Yield | Sensor | Energy produced today (kWh) |
| Total Yield | Sensor | Lifetime energy yield (kWh) |
| AC Voltage | Sensor | Grid voltage (V) |
| AC Current | Sensor | Grid current (A) |
| AC Frequency | Sensor | Grid frequency (Hz) |
| Temperature | Sensor | Inverter internal temperature (°C) |
| Status | Sensor | OK / Off / Warning / Error |
| Power Limit | Sensor | Active power limit (%) |
| Power Limit (W) | Sensor | Active power limit (W) |
| Power Control Mode | Sensor | Active control mode label |
| Operating Hours | Sensor | Total operating hours |
| **Power Limit** | **Number** | **Set power limit 0–100 % via slider** |
| **Power Limit (W)** | **Number** | **Set an absolute limit up to the detected inverter maximum** |

---

## Prerequisites

1. **SMA Sunny Boy** inverter with Modbus TCP enabled.
2. The inverter must be reachable on your local network (fixed IP recommended).
3. *(Optional)* Your **SMA Grid Guard code** (numeric, obtained from SMA) — required only if you want to **control** the power limit. Reading sensor data works without it.

### Enabling Modbus TCP on the inverter

- Log into the SMA web interface (usually `http://<inverter-ip>`)
- Navigate to **Device Parameters → External Communication → Modbus TCP**
- Set **Modbus TCP** to **Enabled**
- Note the **Unit ID** (default: `3`)

### Power limit control mode

The integration selects the manual control mode through register `40210` when a number is changed:

| Control changed | Setpoint register | Mode written to 40210 |
|---|---|---|
| Power Limit (%) | 40214 | 1078 — Manual (%) |
| Power Limit (W) | 40212 | 1077 — Manual (W) |

The most recently changed control takes effect. Both numbers display the same active ceiling in their respective units after refresh. The **Power Control Mode** sensor shows the inverter's reported mode. Another controller can change that mode or limit.

---

## Installation

### Via HACS (recommended)

1. Open **HACS** in Home Assistant.
2. Go to **Integrations → ⋮ → Custom repositories**.
3. Add `https://github.com/brambruning/ha-sunny-boy-power-control` with category **Integration**.
4. Search for **SMA Sunny Boy Power Controller** and click **Download**.
5. Restart Home Assistant.

### Manual

1. Copy the `custom_components/sma_sunny_boy_modbus/` folder into your Home Assistant `config/custom_components/` directory.
2. Restart Home Assistant.

---

## Configuration

1. Go to **Settings → Devices & Services → + Add Integration**.
2. Search for **SMA Sunny Boy Power Controller**.
3. Fill in the form:

| Field | Default | Description |
|---|---|---|
| IP Address | — | IP address of the inverter |
| Modbus Port | `502` | Modbus TCP port |
| Modbus Unit ID | `3` | Unit ID (check inverter settings) |
| Grid Guard Code | *(empty)* | Numeric code for write access (power limit control) |
| Update interval | `30` | Polling interval in seconds |
| Device name | `SMA Sunny Boy` | Friendly name shown in HA |

Home Assistant will attempt a test connection. If it fails, check the IP address and ensure Modbus TCP is enabled.

![Configuration](images/settings.png)

---

## Setting the power limit

The **Power Limit** number entity (range 0–100 %) is available on the device page and can be added to dashboards as a slider.

You can also call it from automations:

```yaml
# Set power limit to 50 %
service: number.set_value
target:
  entity_id: number.sma_sunny_boy_power_limit
data:
  value: 50
```

### Set an absolute Watt limit

The **Power Limit (W)** number accepts whole Watts, such as `800` or `4000`:

```yaml
action: number.set_value
target:
  entity_id: number.sma_sunny_boy_power_limit_w
data:
  value: 800
```

Changing this control automatically selects Watt mode. Changing the percentage slider selects percentage mode again; no separate mode selector is required. On a 4000 W inverter, 800 W corresponds to 20%. This is a ceiling on inverter AC output; actual output depends on sunlight and other device limits.

The upper bound comes from register `30203`, the maximum active power reported in OK status, rather than an assumed 4000 W. For example, the range is 0–1500 W on a device reporting 1500 W, and 0–6000 W on one reporting 6000 W. The last positive reading is retained in memory during standby. After a restart with no valid capacity reading yet, the Watt control stays unavailable until a positive reading arrives. It does not guess the inverter rating.

The device must support registers `40210`, `40212` and `40214` with the listed modes. SMA register support varies by model and firmware; automatic capacity detection alone does not establish compatibility with every Sunny Boy model. These registers were read successfully on the installed SB 4.0-1AV-41; other models require verification against their device-specific SMA register list.

> **Note:** The Grid Guard code is required for the write to succeed. The inverter may reset the limit after a restart or on the next communication cycle depending on firmware.

---

## Automation examples

The entity ID for the power limit slider follows the pattern `number.<device_name>_power_limit`.  
With the default device name **SMA Sunny Boy** this becomes `number.sma_sunny_boy_power_limit`.

### Limit power when electricity return price is negative (Tibber)

Automatically sets the inverter to 0 % when you are paying to feed back into the grid,
and restores it to 100 % when the price becomes positive again.

```yaml
description: "Limit SMA output on negative electricity price"
mode: single
triggers:
  - trigger: numeric_state
    entity_id: sensor.tibber_current_price
    below: 0
    id: price_negative
  - trigger: numeric_state
    entity_id: sensor.tibber_current_price
    above: 0
    id: price_positive
conditions: []
actions:
  - choose:
      - conditions:
          - condition: trigger
            id: price_negative
        sequence:
          - action: number.set_value
            target:
              entity_id: number.sma_sunny_boy_power_limit
            data:
              value: 0
      - conditions:
          - condition: trigger
            id: price_positive
        sequence:
          - action: number.set_value
            target:
              entity_id: number.sma_sunny_boy_power_limit
            data:
              value: 100
```

### Limit output during peak hours

Reduces output to 50 % between 17:00 and 21:00 (typical high-demand window) and
resets to 100 % outside those hours.

```yaml
description: "Limit SMA output during peak hours"
mode: single
triggers:
  - trigger: time
    at: "17:00:00"
    id: peak_start
  - trigger: time
    at: "21:00:00"
    id: peak_end
conditions: []
actions:
  - choose:
      - conditions:
          - condition: trigger
            id: peak_start
        sequence:
          - action: number.set_value
            target:
              entity_id: number.sma_sunny_boy_power_limit
            data:
              value: 50
      - conditions:
          - condition: trigger
            id: peak_end
        sequence:
          - action: number.set_value
            target:
              entity_id: number.sma_sunny_boy_power_limit
            data:
              value: 100
```

---

## Register map

The following SMA Modbus registers are used (all read with FC 0x03):

| Register | Type | Scale | Description |
|---|---|---|---|
| 30201 | U32 ENUM | — | Device status |
| 30203 | U32 | W | Nominal AC power |
| 30513 | U64 | Wh→kWh ÷1000 | Total yield |
| 30517 | U64 | Wh→kWh ÷1000 | Daily yield |
| 30521 | U64 | s→h ÷3600 | Operating time |
| 30775 | S32 | W | AC real power |
| 30783 | U32 | ÷100 → V | AC voltage |
| 30795 | U32 | ÷1000 → A | AC current |
| 30803 | U32 | ÷100 → Hz | AC frequency |
| 30835 | U32 ENUM | — | Active power mode (status) |
| 30837 | U32 | W | Active power setpoint (W) |
| 30839 | U32 | % | Active power setpoint (%) |
| 30953 | S32 | ÷10 → °C | Internal temperature |
| 40210 | U32 ENUM | — | Active power mode (config, writable) |
| 40212 | U32 | W | Power limit in Watts (writable) |
| 40214 | U32 | % | Power limit in % (writable) |
| 43090 | U32 | — | SMA Grid Guard login |

---

## Tested with

- SMA Sunny Boy SB 4.0-1AV-41

Other Sunny Boy models should work as long as they support Modbus TCP and use the same register map. Community reports of other tested models are welcome via GitHub Issues.

---

## Troubleshooting

**Cannot connect**
- Verify the IP address is correct and the inverter is reachable (`ping <ip>`).
- Check that Modbus TCP is enabled in the SMA web interface.
- Make sure no firewall is blocking port 502.

**Power limit write fails / no effect**
- The Grid Guard code is required. It is a numeric code (not the user or installer web password).
- Verify the code is correct and check inverter events; a write acknowledgement does not guarantee that write access was granted.
- Some firmware versions require the code to be entered within a short time window.

**Intermittent `Modbus write exception 0x01 at address 40214` when using the slider**
- `0x01` means the inverter rejected the function in its current state; it does not by itself identify the cause. Since the same command may succeed later, write timing or write-access readiness may be involved.
- The integration spaces parameter writes by one second and retries rejected power writes (`0x01` or `0x06`) up to three attempts, with waits of one and two seconds. A slider change can therefore take several seconds.
- Grid Guard login acknowledgements are checked. Login itself is not automatically retried. An acknowledgement confirms receipt, not that the code grants access.
- If all attempts fail, the error remains visible. Check the Grid Guard code, inverter events, reported control mode, and whether another controller is writing to the inverter.

**Sensors show `Unknown`**
- The inverter may be in night mode (no sun). Registers return invalid sentinel values (0xFFFF 0xFFFF) which the integration converts to `None`/`Unknown`.

**High polling errors in the log**
- Increase the update interval (default 30 s). The inverter's Modbus server may be slow to respond.

---

## Technical references

- [SMA Modbus Interface for Sunny Boy / Sunny Tripower, version 1.4](https://devicelib.my-gekko.com/download_docu.php?ext=pdf&fname=SMA_Modbus-TI-en-14.pdf&id_pk=304): register 30203 (page 21), status registers 30835–30839 (page 51), and writable control registers 40210–40214 (page 52). Check the device-specific list for the installed model and firmware.
- The config read batch starts at `40210` and reads six words, covering exactly the three U32 control registers. The previous `40209` start was rejected by the installed inverter.


---

## License

This project is released into the public domain — see [LICENSE](LICENSE) for details.
