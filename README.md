# ccsMuSDO for Home Assistant

![preview](https://github.com/user-attachments/assets/8c783ee3-6375-40af-ba3e-524f5d7d722e)


A Home Assistant integration for ccsMuSDO — the burglary alarm system series by ASB Security. The integration auto-discovers your ccsMuSDO devices and exposes them as full Home Assistant devices with entities and services.

## Features
- **Auto-Discovery:** Auto-Discovers the device by it's MAC-address.
- **Controls:** (Dis)arming the system, toggle outputs, configure colors of the keypads, bypass inputs, toggle connection.
- **Sensors:** Inputs, outputs, latest log entry, product, troubles, system state, UDID, time connected, firmware version.
- **Actions:** User management; creating, update and delete users. Virtual Keypad.
- **Card:** Custom card based on the CCS4010 for the virtual keypad.

## Installation
### Marketplace
ccsMusdo needs a GitHub-link to be installed.

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=Manticore-007&repository=https%3A%2F%2Fgithub.com%2FManticore-007%2FHA-ccsMuSDO&category=integration)
1. Open ***Marketplace*** in Home Assistant
2. Click **Add from link**.
3. Copy the URL from this page to the box and click **Add*.
4. Search for **ccsMuSDO**.
5. Click **Install**.
6. Restart Home Assistant.

### Devices and Integrations
#### Auto-Discovery:
1. The ccsMuSDO must be rebooted or disconnect and reconnect it's ethernet cable.
2. The device will be discovered automatically.
3. Click **Add**.

#### Manual:
1. Click **Add Integration**.
2. Search for **ccsMuSDO**.
3. Click **ccsMuSDO**.

#### ----------
4. Enter **IP address** of ccsMuSDO.
5. Enter **port**.
6. Enter **PIN code**.
7. Enter **WUI mCCS key**, to be found in [0] - System Menu -> [9] WUI mCCS key.
8. Set **poll interval** to your liking.

> **Tested Hardware & Firmware**  
> This integration has been tested with an **CCS7100** running firmware **V2.69_R7** on PCB hardware version **2.6**. Behavior on other models, firmware revisions, or hardware versions may vary.

## ⚠️ Disclaimer

This is an **unofficial, community-developed** Home Assistant integration and is **not affiliated with, developed by, maintained by, or endorsed by ASB Security** in any way. All product names, trademarks, and registered trademarks (such as *ASB Security*, *ccsMuSDO*, and *CCS7100*) are the property of their respective owners.

**Security & Compliance Notice:**  
Connecting your alarm panel to a third-party home automation system, storing credentials locally, or exposing arm/disarm and zone-bypass controls outside the manufacturer's official ecosystem **may void warranties, violate your insurer's policy terms, or compromise security standards and regulations in your country** (such as EN 50131 / VEB / BORG certifications). Use this integration entirely at your own risk.
