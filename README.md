# ccsMuSDO for Home Assistant

<img width="1280" height="640" alt="preview" src="https://github.com/user-attachments/assets/8c783ee3-6375-40af-ba3e-524f5d7d722e" />

Local integration for the ccsMuSDO alarm system by ASB Security via encrypted (3DES/ECB) XML communication over TCP.

## Components
- **Alarm Control Panel:** Area status (`disarmed`, `arming`, `armed_home`, `armed_away`, `triggered`), arming/disarming, and error details (`open_zones`, `troubles`, `last_error`) in the attributes.
- **Zone Sensors:** One `sensor` entity per zone with panel status (`safe`, `open`, `tamper`, `trouble`, `bypassed`) and details in the attributes.
- **Switches:**
  - `Connection` under *Controls* to toggle the TCP connection on/off.
  - Zone bypass switches (`EntityCategory.CONFIG`) to bypass zones.

> **Tested Hardware & Firmware**  
> This integration has been tested with an **CCS7100** running firmware **V2.69_R7** on PCB hardware version **2.6**. Behavior on other models, firmware revisions, or hardware versions may vary.

## ⚠️ Disclaimer

This is an **unofficial, community-developed** Home Assistant integration and is **not affiliated with, developed by, maintained by, or endorsed by ASB Security** in any way. All product names, trademarks, and registered trademarks (such as *ASB Security*, *ccsMuSDO*, and *CCS7100*) are the property of their respective owners.

**Security & Compliance Notice:**  
Connecting your alarm panel to a third-party home automation system, storing credentials locally, or exposing arm/disarm and zone-bypass controls outside the manufacturer's official ecosystem **may void warranties, violate your insurer's policy terms, or compromise security standards and regulations in your country** (such as EN 50131 / VEB / BORG certifications). Use this integration entirely at your own risk.
