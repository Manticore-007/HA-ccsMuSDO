# ASB Security ccsMuSDO voor Home Assistant

Lokale integratie voor het ASB Security ccsMuSDO-alarmpaneel via versleutelde (3DES/ECB) XML-communicatie over TCP.

## Onderdelen
- **Alarm Control Panel:** Area-status (`disarmed`, `arming`, `armed_home`, `armed_away`, `triggered`), inschakelen/uitschakelen en foutmeldingen (`open_zones`, `troubles`, `last_error`) in de attributen.
- **Zone-sensoren:** Één `sensor`-entiteit per zone met paneelstatus (`safe`, `open`, `tamper`, `trouble`, `bypassed`) en details in de attributen.
- **Schakelaars:**
  - `Verbinding` in *Bediening* om de TCP-verbinding aan/uit te zetten.
  - Zone-bypass-schakelaars (`EntityCategory.CONFIG`) om zones te overbruggen.