from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import logging
import re
import xml.dom.minidom
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape

from Crypto.Cipher import DES3
from Crypto.Util.Padding import pad, unpad
from homeassistant.util import dt as dt_util

from .const import BLOCK_SIZE, DEFAULT_PORT, DEFAULT_USERNAME, SALT

_LOGGER = logging.getLogger(__name__)

# Bekende eventcodes uit LogentryModel.as
LOG_EVENT_ZONE_ALARM = 5
LOG_EVENT_RESTORE_ZONE_ALARM = 6
LOG_EVENT_ZONE_TROUBLE = 7
LOG_EVENT_RESTORE_ZONE_TROUBLE = 8
LOG_EVENT_ZONE_TAMPER = 9
LOG_EVENT_RESTORE_ZONE_TAMPER = 10
LOG_EVENT_DISARMING = 13
LOG_EVENT_ARMING = 14
LOG_EVENT_TROUBLE = 24
LOG_EVENT_TROUBLE_RESTORE = 25
LOG_EVENT_BATT_LOW = 70
LOG_EVENT_BATT_RESTORE = 71
LOG_EVENT_ANTIMASK = 78
LOG_EVENT_ALARM_AND_ANTIMASK = 79

# Subcodes (ACTOR_NR) voor TROUBLE (24) en TROUBLE_RESTORE (25)
TROUBLE_LOSS_OF_MAIN_POWER = 1
TROUBLE_CONNECTION_LOST_WITH = 7
TROUBLE_FAILURE_TO_COMMUNICATE_WITH_ARC = 15
TROUBLE_LAN_LINK_DOWN = 25

# User OPTIONS bitmask posities uit UsersModel.as
USER_OPT_BYPASS = 0
USER_OPT_SET_OUTPUTS = 1
USER_OPT_ARM = 2
USER_OPT_DISARM = 3
USER_OPT_CANCEL_AUTO_ARM = 5
USER_OPT_START_WALKTEST = 7
USER_OPT_CHANGE_KEYPAD_SETTINGS = 9
USER_OPT_ARM_PARTLY = 12
USER_OPT_AREA_MASTER_CODE = 13
USER_OPT_DURESS_CODE = 14
USER_OPT_WEB_ACCESS = 15

USER_METHOD_LABELS: dict[int, str] = {
    1: "pin_only",
    2: "card_first",
    3: "card_only",
    4: "card_and_code",
    5: "card_or_code",
}

OUTPUT_FUNCTION_LABELS: dict[int, str] = {
    0: "No Function",
    1: "Strobe",
    2: "Siren",
    4: "Follow Entry / Exit Delay",
    5: "Follow Entry Delay",
    6: "Follow Exit Delay",
    8: "Follow Function Key",
    9: "System Trouble",
    13: "Zone Alarm (DEOL)",
    14: "Zone Fault (DEOL)",
    15: "Zone Tamper (DEOL)",
    16: "Zone Follow",
    17: "Buzzer Follow",
    18: "Armed Away",
    19: "Time Schedule Active",
    22: "Armed Stay",
    23: "Fire Alarm",
    25: "Fire And Alarm",
    32: "Permanent On",
    33: "Armed Stay / Away",
    34: "Lighting Control",
}

X10_HOUSE_CODES: dict[int, str] = {
    0x06: "A", 0x0E: "B", 0x02: "C", 0x0A: "D",
    0x01: "E", 0x09: "F", 0x05: "G", 0x0D: "H",
    0x07: "I", 0x0F: "J", 0x03: "K", 0x0B: "L",
    0x00: "M", 0x08: "N", 0x04: "O", 0x0C: "P",
}

X10_DEVICE_CODES: dict[int, str] = {
    0x06: "1", 0x0E: "2", 0x02: "3", 0x0A: "4",
    0x01: "5", 0x09: "6", 0x05: "7", 0x0D: "8",
    0x07: "9", 0x0F: "10", 0x03: "11", 0x0B: "12",
    0x00: "13", 0x08: "14", 0x04: "15", 0x0C: "16",
}

class CCSMuSDOError(Exception):
    """Basisfout voor communicatie met het ccsMuSDO-paneel."""


class CCSMuSDODisconnectedError(CCSMuSDOError):
    """Fout wanneer de verbinding handmatig is uitgeschakeld."""


@dataclass
class TroubleInfo:
    trouble_id: str
    name: str
    trouble_code: str | None = None
    source_code: str | None = None


@dataclass
class AreaInfo:
    area_id: str
    name: str
    curr_state: int | None = None
    open_zones: list[str] = field(default_factory=list)
    troubles: list[str] = field(default_factory=list)


@dataclass
class ZoneInfo:
    zone_id: str
    name: str
    curr_state: int | None = None
    zone_type: str | None = None
    bypass: str | None = None
    options: int | None = None
    areas: list[str] = field(default_factory=list)


@dataclass
class KeypadInfo:
    keypad_id: str
    name: str
    device_id: str | None = None
    blank_delay: int = 0
    color_key_active: tuple[int, int, int] = (255, 255, 255)
    color_key_deactive: tuple[int, int, int] = (0, 0, 0)
    color_amb_active: tuple[int, int, int] = (255, 255, 255)
    color_amb_deactive: tuple[int, int, int] = (0, 0, 0)


@dataclass
class OutputInfo:
    output_id: str
    name: str
    output_type: int = 0
    curr_state: int = 0
    output_function: int = 0
    time: int = 0
    options: int = 0
    output_triggers: list[str] = field(default_factory=list)
    x10_output_type: int = 0
    x10_dim_value: int = 0
    x10_house_code: int = 0
    x10_device_code: int = 0

    @property
    def allow_manual(self) -> bool:
        return bool(self.options & (1 << 4))

    @property
    def inverted(self) -> bool:
        return bool(self.options & (1 << 0))

    @property
    def is_x10(self) -> bool:
        return self.output_type == 1

    @property
    def is_dimmer(self) -> bool:
        return self.is_x10 and self.x10_output_type == 2

    @property
    def function_label(self) -> str:
        return OUTPUT_FUNCTION_LABELS.get(
            self.output_function, f"Unknown ({self.output_function})"
        )

    @property
    def x10_house_label(self) -> str | None:
        return X10_HOUSE_CODES.get(self.x10_house_code) if self.is_x10 else None

    @property
    def x10_device_label(self) -> str | None:
        return X10_DEVICE_CODES.get(self.x10_device_code) if self.is_x10 else None

    def to_dict(self) -> dict[str, object]:
        """Return output metadata with human-readable function and X10 labels."""
        return {
            "id": self.output_id,
            "name": self.name,
            "type": self.output_type,
            "curr_state": self.curr_state,
            "output_function": self.output_function,
            "function_label": self.function_label,
            "time": self.time,
            "options": self.options,
            "inverted": self.inverted,
            "allow_manual": self.allow_manual,
            "output_triggers": list(self.output_triggers),
            "is_x10": self.is_x10,
            "is_dimmer": self.is_dimmer,
            "x10_output_type": self.x10_output_type if self.is_x10 else None,
            "x10_dim_value": self.x10_dim_value if self.is_x10 else None,
            "x10_house_code": self.x10_house_code if self.is_x10 else None,
            "x10_house_label": self.x10_house_label,
            "x10_device_code": self.x10_device_code if self.is_x10 else None,
            "x10_device_label": self.x10_device_label,
        }

@dataclass
class UserInfo:
    user_id: str
    name: str
    pin: str = ""
    options: int = 0
    method: int = 1
    areas: list[str] = field(default_factory=list)

    @property
    def method_label(self) -> str:
        return USER_METHOD_LABELS.get(self.method, f"method_{self.method}")

    def has_option(self, bit: int) -> bool:
        return bool(self.options & (1 << bit))

    def to_public_dict(self) -> dict[str, object]:
        """Return safe user metadata without exposing raw PIN codes."""
        return {
            "id": self.user_id,
            "name": self.name,
            "method": self.method,
            "method_label": self.method_label,
            "options": self.options,
            "areas": list(self.areas),
            "bypass": self.has_option(USER_OPT_BYPASS),
            "set_outputs": self.has_option(USER_OPT_SET_OUTPUTS),
            "arm": self.has_option(USER_OPT_ARM),
            "disarm": self.has_option(USER_OPT_DISARM),
            "cancel_auto_arm": self.has_option(USER_OPT_CANCEL_AUTO_ARM),
            "start_walktest": self.has_option(USER_OPT_START_WALKTEST),
            "change_keypad_settings": self.has_option(USER_OPT_CHANGE_KEYPAD_SETTINGS),
            "arm_partly": self.has_option(USER_OPT_ARM_PARTLY),
            "area_master_code": self.has_option(USER_OPT_AREA_MASTER_CODE),
            "duress_code": self.has_option(USER_OPT_DURESS_CODE),
            "web_access": self.has_option(USER_OPT_WEB_ACCESS),
        }

@dataclass
class MBusInfo:
    mbus_id: str
    name: str
    device_type: int = 0
    version: str = ""
    ip: str = ""
    sn: int = 0
    connection_type: int = 0

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.mbus_id,
            "name": self.name,
            "type": self.device_type,
            "version": self.version,
            "ip": self.ip,
            "sn": self.sn,
            "connection_type": self.connection_type,
        }

@dataclass
class SystemInfo:
    system_id: str = "1"
    name: str = ""
    lock: int = 0
    lock_time: int = 0
    pre_auto_arm: int = 0
    next_auto_arm: int = 0
    disp_del: int = 0
    rep_del: int = 0
    pac_tx_delay: int = 0
    options: int = 0
    security: int = 0
    menu_logout_time: int = 0
    time_zone: int = 0
    dst: bool = False
    test_hours: int = 0
    test_minutes: int = 0

    @property
    def six_digit_pins(self) -> bool:
        return bool(self.options & (1 << 0))

    @property
    def allow_arm_230v_trouble(self) -> bool:
        return bool(self.options & (1 << 1))

    @property
    def allow_arm_battery_trouble(self) -> bool:
        return bool(self.options & (1 << 2))

    @property
    def allow_arm_any_trouble(self) -> bool:
        return bool(self.options & (1 << 3))

    @property
    def trouble_reset_by_installer(self) -> bool:
        return bool(self.options & (1 << 5))

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.system_id,
            "name": self.name,
            "six_digit_pins": self.six_digit_pins,
            "allow_arm_230v_trouble": self.allow_arm_230v_trouble,
            "allow_arm_battery_trouble": self.allow_arm_battery_trouble,
            "allow_arm_any_trouble": self.allow_arm_any_trouble,
            "trouble_reset_by_installer": self.trouble_reset_by_installer,
            "lock": self.lock,
            "lock_time": self.lock_time,
            "pre_auto_arm": self.pre_auto_arm,
            "next_auto_arm": self.next_auto_arm,
            "disp_del": self.disp_del,
            "rep_del": self.rep_del,
            "pac_tx_delay": self.pac_tx_delay,
            "options_raw": self.options,
            "security": self.security,
            "menu_logout_time": self.menu_logout_time,
            "time_zone": self.time_zone,
            "dst": self.dst,
            "test_hours": self.test_hours,
            "test_minutes": self.test_minutes,
        }

@dataclass
class LogEntryInfo:
    entry_id: int
    local_datetime: str
    event: int
    actor_nr: int
    victim_nr: int
    text: str
    severity: str
    description: str


@dataclass
class PanelSnapshot:
    areas: dict[str, AreaInfo] = field(default_factory=dict)
    zones: dict[str, ZoneInfo] = field(default_factory=dict)
    troubles: dict[str, TroubleInfo] = field(default_factory=dict)
    keypads: dict[str, KeypadInfo] = field(default_factory=dict)
    mbus_devices: dict[str, MBusInfo] = field(default_factory=dict)
    outputs: dict[str, OutputInfo] = field(default_factory=dict)
    users: dict[str, UserInfo] = field(default_factory=dict)
    log_entries: list[LogEntryInfo] = field(default_factory=list)
    product: str | None = None
    version: str | None = None
    udid: str | None = None
    session_started_at: datetime | None = None
    system_config: SystemInfo | None = None


def parse_panel_datetime(raw_value: str | None) -> datetime | None:
    """Parse paneel-<DATETIME> (zonder tijdzone) naar UTC datetime."""
    if not raw_value:
        return None
    cleaned = raw_value.strip()
    if not cleaned:
        return None

    parsed = dt_util.parse_datetime(cleaned)
    if parsed is None:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
            try:
                parsed = datetime.strptime(cleaned, fmt)
                break
            except ValueError:
                continue

    if parsed is None:
        return None

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt_util.DEFAULT_TIME_ZONE)

    return parsed.astimezone(timezone.utc)


def derive_3des_key(device_key: str) -> bytes:
    digest = hashlib.sha256((SALT + device_key).encode("utf-8")).digest()
    return digest[:24]


def encrypt_xml(xml_payload: str, key_24: bytes) -> bytes:
    cipher = DES3.new(key_24, DES3.MODE_ECB)
    padded = pad(xml_payload.encode("utf-8"), BLOCK_SIZE)
    return cipher.encrypt(padded)


def decrypt_blocks(data: bytes, key_24: bytes) -> str:
    cipher = DES3.new(key_24, DES3.MODE_ECB)
    decrypted = cipher.decrypt(data)
    try:
        text = unpad(decrypted, BLOCK_SIZE).decode("utf-8", errors="replace")
    except ValueError:
        text = decrypted.decode("utf-8", errors="replace")
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)


def sanitize_xml(raw_xml: str) -> str:
    return re.sub(
        r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)",
        "&amp;",
        raw_xml,
    )


def _format_xml(raw_xml: str) -> str:
    try:
        parsed = xml.dom.minidom.parseString(sanitize_xml(raw_xml))
        lines = parsed.toprettyxml(indent="  ").splitlines()
        if lines and lines[0].startswith("<?xml"):
            lines = lines[1:]
        return "\n".join(line for line in lines if line.strip())
    except Exception:
        return raw_xml


def _clamp_channel(raw_val: str | None, fallback: int) -> int:
    if raw_val is None:
        return fallback
    cleaned = raw_val.strip()
    if not cleaned:
        return fallback
    try:
        val = int(float(cleaned))
    except ValueError:
        return fallback
    return max(0, min(255, val))


def _parse_int(raw_val: str | None, fallback: int = 0) -> int:
    if raw_val is None:
        return fallback
    cleaned = raw_val.strip()
    if not cleaned:
        return fallback
    try:
        return int(cleaned)
    except ValueError:
        return fallback


def _parse_rgb_group(
    parent: ET.Element, tag_name: str, fallback: tuple[int, int, int]
) -> tuple[int, int, int]:
    el = parent.find(f"./{tag_name}")
    if el is None:
        return fallback
    return (
        _clamp_channel(el.findtext("RED"), fallback[0]),
        _clamp_channel(el.findtext("GREEN"), fallback[1]),
        _clamp_channel(el.findtext("BLUE"), fallback[2]),
    )


def extract_xml_chunks(buffer: str) -> tuple[list[str], str]:
    chunks: list[str] = []
    remaining = buffer

    while remaining:
        if not remaining.lstrip():
            remaining = ""
            break

        start_idx = remaining.find("<")
        if start_idx == -1:
            break
        if start_idx > 0:
            remaining = remaining[start_idx:]

        tag_end = 1
        while tag_end < len(remaining) and remaining[tag_end] not in (" ", ">", "/", "\r", "\n", "\t"):
            tag_end += 1

        if tag_end >= len(remaining):
            break

        root_tag = remaining[1:tag_end]
        if root_tag.startswith("?xml"):
            decl_end = remaining.find("?>")
            if decl_end == -1:
                break
            remaining = remaining[decl_end + 2 :].lstrip()
            continue

        if remaining[tag_end : tag_end + 2] == "/>":
            chunks.append(remaining[: tag_end + 2])
            remaining = remaining[tag_end + 2 :]
            continue

        closing_tag = f"</{root_tag}>"
        close_idx = remaining.find(closing_tag)
        if close_idx == -1:
            break

        end_idx = close_idx + len(closing_tag)
        chunks.append(remaining[:end_idx])
        remaining = remaining[end_idx:]

    return chunks, remaining


def _extract_result_error(raw_xml: str) -> str | None:
    """Controleert of een XML-bericht een geweigerde opdracht (<RESULT errorcode < 0>) bevat."""
    try:
        root = ET.fromstring(sanitize_xml(raw_xml))
    except ET.ParseError:
        return None

    if root.tag != "RESULT":
        return None

    err_code_raw = root.attrib.get("errorcode")
    err_msg = " ".join((root.findtext("ERRORMSG") or "").split()).strip()

    if err_code_raw is not None:
        try:
            err_code = int(err_code_raw)
        except ValueError:
            err_code = 0
        if err_code < 0:
            return err_msg or f"Paneel weigerde opdracht (errorcode={err_code})"

    return None


def _format_logentry(
    event: int,
    actor_nr: int,
    victim_nr: int,
    text: str,
    areas: dict[str, AreaInfo],
) -> tuple[str, str] | None:
    """Vertaalt alleen de bekende events uit LogentryModel.as naar (severity, omschrijving)."""
    area_obj = areas.get(str(victim_nr))
    area_name = area_obj.name if area_obj else f"Blok {victim_nr}"
    user_label = "App-gebruiker" if text == "XML GEBR." else text

    if event == LOG_EVENT_ZONE_ALARM:
        return "RED", f"Alarm van ingang {text} in {area_name}"
    if event == LOG_EVENT_RESTORE_ZONE_ALARM:
        return "GREEN", f"Alarm herstel van ingang {text} in {area_name}"
    if event == LOG_EVENT_ZONE_TROUBLE:
        return "YELLOW", f"Storing voor ingang {text} in {area_name}"
    if event == LOG_EVENT_RESTORE_ZONE_TROUBLE:
        return "GREEN", f"Storing herstel voor ingang {text} in {area_name}"
    if event == LOG_EVENT_ZONE_TAMPER:
        return "RED", f"Sabotage-alarm voor {text}"
    if event == LOG_EVENT_RESTORE_ZONE_TAMPER:
        return "GREEN", f"Sabotage-alarm herstel voor {text}"
    if event == LOG_EVENT_DISARMING:
        return "GREEN", f"{area_name} uitgeschakeld door {user_label}"
    if event == LOG_EVENT_ARMING:
        return "GREEN", f"{area_name} ingeschakeld door {user_label}"
    if event == LOG_EVENT_BATT_LOW:
        return "YELLOW", f"Batterij laag van ingang {text}"
    if event == LOG_EVENT_BATT_RESTORE:
        return "YELLOW", f"Batterij hersteld van ingang {text}"
    if event == LOG_EVENT_ANTIMASK:
        return "YELLOW", f"Antimask gemeld door ingang {text} in {area_name}"
    if event == LOG_EVENT_ALARM_AND_ANTIMASK:
        return "RED", f"Antimask en alarm gemeld door ingang {text} in {area_name}"

    if event == LOG_EVENT_TROUBLE:
        if actor_nr == TROUBLE_LOSS_OF_MAIN_POWER:
            return "YELLOW", "Netspanning uitgevallen"
        if actor_nr == TROUBLE_CONNECTION_LOST_WITH:
            return "YELLOW", f"Verbinding verbroken met {text}"
        if actor_nr == TROUBLE_FAILURE_TO_COMMUNICATE_WITH_ARC:
            return "YELLOW", f"Communicatiefout met meldkamer {victim_nr}"
        if actor_nr == TROUBLE_LAN_LINK_DOWN:
            return "YELLOW", "LAN-verbinding verbroken"
        return None

    if event == LOG_EVENT_TROUBLE_RESTORE:
        if actor_nr == TROUBLE_LOSS_OF_MAIN_POWER:
            return "YELLOW", "Netspanning hersteld"
        if actor_nr == TROUBLE_CONNECTION_LOST_WITH:
            return "YELLOW", f"Verbinding hersteld met {text}"
        if actor_nr == TROUBLE_FAILURE_TO_COMMUNICATE_WITH_ARC:
            return "YELLOW", f"Communicatie met meldkamer {victim_nr} hersteld"
        if actor_nr == TROUBLE_LAN_LINK_DOWN:
            return "YELLOW", "LAN-verbinding hersteld"
        return None

    return None


class CCSMuSDOClient:
    def __init__(
        self,
        host: str,
        pincode: str,
        device_key: str,
        port: int = DEFAULT_PORT,
        username: str = DEFAULT_USERNAME,
    ) -> None:
        self.host = host
        self.port = port
        self.pincode = pincode
        self.username = username
        self.key_24 = derive_3des_key(device_key)
        self.product: str | None = None
        self.version: str | None = None
        self.udid: str | None = None
        self.session_started_at: datetime | None = None
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._cipher_buf = bytearray()
        self._plain_buf = ""
        self._io_lock = asyncio.Lock()
        self._logged_in = False
        self._connection_enabled = True

    @property
    def connection_enabled(self) -> bool:
        return self._connection_enabled

    @property
    def is_connected(self) -> bool:
        return bool(
            self._connection_enabled
            and self._logged_in
            and self._writer is not None
            and not self._writer.is_closing()
        )

    def _parse_login_metadata(self, raw_xml: str) -> None:
        try:
            root = ET.fromstring(sanitize_xml(raw_xml))
        except ET.ParseError:
            return

        if root.tag == "RESULT" and root.attrib.get("type") == "LOGIN":
            product = (root.findtext("PRODUCT") or "").strip()
            version = (root.findtext("VERSION") or "").strip()
            udid = (root.findtext("UDID") or "").strip()
            started_at = parse_panel_datetime(root.findtext("DATETIME"))
            if product:
                self.product = product
            if version:
                self.version = version
            if udid:
                self.udid = udid
            if started_at is not None:
                self.session_started_at = started_at

    async def set_connection_enabled(self, enabled: bool) -> None:
        async with self._io_lock:
            self._connection_enabled = enabled
            if not enabled:
                await self._close_unlocked()
            else:
                await self._ensure_authenticated_unlocked()

    async def connect(self, timeout: float = 4.0) -> None:
        async with self._io_lock:
            await self._connect_unlocked(timeout=timeout)

    async def _connect_unlocked(self, timeout: float = 4.0) -> None:
        if not self._connection_enabled:
            raise CCSMuSDODisconnectedError("Verbinding met ccsMuSDO is uitgeschakeld.")
        if self._writer and not self._writer.is_closing():
            return
        self._cipher_buf.clear()
        self._plain_buf = ""
        self._logged_in = False
        self.session_started_at = None
        self._reader, self._writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port),
            timeout=timeout,
        )

    async def close(self) -> None:
        async with self._io_lock:
            await self._close_unlocked()

    async def _close_unlocked(self) -> None:
        self._logged_in = False
        self.session_started_at = None
        if self._writer:
            self._writer.close()
            try:
                await asyncio.wait_for(self._writer.wait_closed(), timeout=2.0)
            except Exception:
                pass
        self._reader = None
        self._writer = None

    async def _ensure_authenticated_unlocked(self) -> None:
        await self._connect_unlocked()
        if self._logged_in:
            return
        login_xml = (
            f"<LOGIN><USERNAME>{xml_escape(self.username)}</USERNAME>"
            f"<PASS>{xml_escape(self.pincode)}</PASS></LOGIN>"
        )
        responses = await self._send_and_read_unlocked(
            login_xml, wait_seconds=0.8, tail_seconds=0.05, stop_on_result=True
        )
        for raw in responses:
            err = _extract_result_error(raw)
            if err:
                self.session_started_at = None
                raise CCSMuSDOError(f"Login mislukt: {err}")
            self._parse_login_metadata(raw)
        self._logged_in = True

    async def _send_and_read_unlocked(
        self,
        xml_str: str,
        wait_seconds: float = 0.7,
        tail_seconds: float = 0.06,
        stop_on_result: bool = False,
    ) -> list[str]:
        if not self._connection_enabled:
            raise CCSMuSDODisconnectedError("Verbinding met ccsMuSDO is uitgeschakeld.")
        if not self._writer or not self._reader:
            raise CCSMuSDOError("Socket niet verbonden.")

        try:
            self._writer.write(encrypt_xml(xml_str, self.key_24))
            await asyncio.wait_for(self._writer.drain(), timeout=2.5)
        except Exception as err:
            await self._close_unlocked()
            raise CCSMuSDOError(f"Schrijven naar paneel mislukt: {err}") from err

        received: list[str] = []
        loop = asyncio.get_running_loop()
        deadline = loop.time() + wait_seconds

        while True:
            if not self._connection_enabled:
                raise CCSMuSDODisconnectedError("Verbinding met ccsMuSDO is uitgeschakeld.")
            remaining = deadline - loop.time()
            if remaining <= 0:
                break
            try:
                data = await asyncio.wait_for(self._reader.read(4096), timeout=remaining)
                if not data:
                    await self._close_unlocked()
                    raise CCSMuSDOError("Paneel heeft verbinding gesloten (EOF).")

                self._cipher_buf.extend(data)
                usable = (len(self._cipher_buf) // BLOCK_SIZE) * BLOCK_SIZE
                if usable > 0:
                    block_bytes = bytes(self._cipher_buf[:usable])
                    del self._cipher_buf[:usable]
                    self._plain_buf += decrypt_blocks(block_bytes, self.key_24)

                chunks, self._plain_buf = extract_xml_chunks(self._plain_buf)
                got_complete_result = False
                for chunk in chunks:
                    _LOGGER.debug("XML chunk:\n%s", _format_xml(chunk))
                    received.append(chunk)
                    if chunk.lstrip().startswith("<RESULT"):
                        got_complete_result = True

                if chunks:
                    if stop_on_result and got_complete_result:
                        deadline = min(deadline, loop.time() + 0.03)
                    else:
                        deadline = min(deadline, loop.time() + tail_seconds)
            except asyncio.TimeoutError:
                if not received and self._logged_in:
                    await self._close_unlocked()
                    raise CCSMuSDOError("Geen reactie van paneel binnen timeout.")
                break
            except OSError as err:
                await self._close_unlocked()
                raise CCSMuSDOError(f"Netwerkfout bij lezen van paneel: {err}") from err

        return received

    def _new_snapshot(self, previous: PanelSnapshot | None) -> PanelSnapshot:
        return PanelSnapshot(
            areas={k: AreaInfo(**v.__dict__) for k, v in (previous.areas.items() if previous else {})},
            zones={k: ZoneInfo(**v.__dict__) for k, v in (previous.zones.items() if previous else {})},
            troubles={
                k: TroubleInfo(**v.__dict__)
                for k, v in (previous.troubles.items() if previous else {})
            },
            keypads={
                k: KeypadInfo(**v.__dict__)
                for k, v in (previous.keypads.items() if previous else {})
            },
            mbus_devices={
                k: MBusInfo(**v.__dict__)
                for k, v in (previous.mbus_devices.items() if previous else {})
            },
            system_config=(
                SystemInfo(**previous.system_config.__dict__)
                if previous and previous.system_config
                else None
            ),
            outputs={
                k: OutputInfo(**{**v.__dict__, "output_triggers": list(v.output_triggers)})
                for k, v in (previous.outputs.items() if previous else {})
            },
            users={
                k: UserInfo(**{**v.__dict__, "areas": list(v.areas)})
                for k, v in (previous.users.items() if previous else {})
            },
            log_entries=list(previous.log_entries) if previous else [],
            product=(previous.product if previous and previous.product else self.product),
            version=(previous.version if previous and previous.version else self.version),
            udid=(previous.udid if previous and previous.udid else self.udid),
            session_started_at=self.session_started_at,
        )

    async def async_fetch_snapshot(self, previous: PanelSnapshot | None = None) -> PanelSnapshot:
        async with self._io_lock:
            if not self._connection_enabled:
                raise CCSMuSDODisconnectedError("Verbinding met ccsMuSDO is uitgeschakeld.")
            try:
                await self._ensure_authenticated_unlocked()
                snapshot = self._new_snapshot(previous)

                messages = []
                for xml_cmd in (
                    '<QUERY type="CONFIG" class="AREA"/>',
                    '<QUERY type="DIAGNOSTICS" class="AREA"/>',
                    '<QUERY type="CONFIG" class="INPUT"/>',
                    '<QUERY type="STATE" class="INPUT"/>',
                    '<QUERY type="TROUBLES"/>',
                    '<QUERY type="CONFIG" class="KEYPAD"/>',
                    '<QUERY type="CONFIG" class="MBUS"/>',
                    '<QUERY type="CONFIG" class="SYSTEM"/>',
                    '<QUERY type="CONFIG" class="OUTPUT"/>',
                    '<QUERY type="CONFIG" class="USER"/>',
                    '<QUERY type="LOGENTRY" id="0" from="0" count="10"/>',
                ):
                    messages.extend(
                        await self._send_and_read_unlocked(
                            xml_cmd, wait_seconds=0.65, tail_seconds=0.05, stop_on_result=True
                        )
                    )

                for raw in messages:
                    self._apply_xml_to_snapshot(raw, snapshot)

                return snapshot
            except CCSMuSDODisconnectedError:
                raise
            except Exception as err:
                await self._close_unlocked()
                raise CCSMuSDOError(str(err)) from err

    async def async_set_area_state(
        self, area_id: str, new_state: int, previous: PanelSnapshot | None = None
    ) -> PanelSnapshot:
        async with self._io_lock:
            if not self._connection_enabled:
                raise CCSMuSDODisconnectedError("Verbinding met ccsMuSDO is uitgeschakeld.")
            try:
                await self._ensure_authenticated_unlocked()
                cmd = f'<SET class="AREA" id="{area_id}"><NEW_STATE>{new_state}</NEW_STATE></SET>'
                responses = await self._send_and_read_unlocked(
                    cmd, wait_seconds=0.5, tail_seconds=0.05, stop_on_result=True
                )

                for raw in responses:
                    err = _extract_result_error(raw)
                    if err:
                        raise CCSMuSDOError(err)

                await asyncio.sleep(0.15)
                diag_responses = await self._send_and_read_unlocked(
                    '<QUERY type="DIAGNOSTICS" class="AREA"/>',
                    wait_seconds=0.5,
                    tail_seconds=0.05,
                    stop_on_result=True,
                )

                snapshot = self._new_snapshot(previous)
                for raw in responses + diag_responses:
                    self._apply_xml_to_snapshot(raw, snapshot)

                area = snapshot.areas.get(area_id)
                if (
                    new_state != 1
                    and area is not None
                    and area.curr_state == 1
                    and (area.open_zones or area.troubles)
                ):
                    reasons: list[str] = []
                    if area.open_zones:
                        reasons.append(f"open zones: {', '.join(area.open_zones)}")
                    if area.troubles:
                        reasons.append(f"storingen: {', '.join(area.troubles)}")
                    raise CCSMuSDOError(
                        f"Systeem niet gereed om in te schakelen ({'; '.join(reasons)})."
                    )

                return snapshot
            except CCSMuSDODisconnectedError:
                raise
            except Exception as err:
                await self._close_unlocked()
                raise CCSMuSDOError(str(err)) from err

    async def async_set_zone_bypass(
        self, zone_id: str, bypass: int, previous: PanelSnapshot | None = None
    ) -> PanelSnapshot:
        async with self._io_lock:
            if not self._connection_enabled:
                raise CCSMuSDODisconnectedError("Verbinding met ccsMuSDO is uitgeschakeld.")
            try:
                await self._ensure_authenticated_unlocked()
                cmd = f'<SET class="INPUT" id="{zone_id}"><BYPASS>{bypass}</BYPASS></SET>'
                responses = await self._send_and_read_unlocked(
                    cmd, wait_seconds=0.55, tail_seconds=0.05, stop_on_result=True
                )
                for raw in responses:
                    err = _extract_result_error(raw)
                    if err:
                        raise CCSMuSDOError(err)

                await asyncio.sleep(0.2)
                state_responses = await self._send_and_read_unlocked(
                    '<QUERY type="STATE" class="INPUT"/>',
                    wait_seconds=0.55,
                    tail_seconds=0.05,
                    stop_on_result=True,
                )

                snapshot = self._new_snapshot(previous)
                for raw in responses + state_responses:
                    self._apply_xml_to_snapshot(raw, snapshot)

                zone = snapshot.zones.get(zone_id)
                if zone is not None:
                    zone.bypass = str(bypass)

                return snapshot
            except CCSMuSDODisconnectedError:
                raise
            except Exception as err:
                await self._close_unlocked()
                raise CCSMuSDOError(str(err)) from err

    async def async_set_output_state(
        self,
        output_id: str,
        *,
        curr_state: int | None = None,
        x10_dim_value: int | None = None,
        previous: PanelSnapshot | None = None,
    ) -> PanelSnapshot:
        """Stel de live toestand of dimwaarde van een uitgang (systeem of X10) in."""
        async with self._io_lock:
            if not self._connection_enabled:
                raise CCSMuSDODisconnectedError("Verbinding met ccsMuSDO is uitgeschakeld.")
            try:
                await self._ensure_authenticated_unlocked()
                snapshot = self._new_snapshot(previous)
                output = snapshot.outputs.get(output_id)
                if output is None:
                    raise CCSMuSDOError(f"Onbekende output id={output_id}")

                if output.is_x10:
                    dim_val = (
                        output.x10_dim_value
                        if x10_dim_value is None
                        else max(0, min(22, int(x10_dim_value)))
                    )
                    if output.x10_output_type == 1:
                        state_val = 1 if dim_val > 0 else 0
                        dim_val = state_val
                    else:
                        state_val = 1 if dim_val > 0 else 0

                    output.x10_dim_value = dim_val
                    output.curr_state = state_val

                    triggers_xml = "".join(
                        f'<INPUT id="{xml_escape(tid)}"/>' for tid in output.output_triggers
                    )
                    trigger_block = (
                        f"<OUTPUT_TRIGGER>{triggers_xml}</OUTPUT_TRIGGER>"
                        if triggers_xml
                        else "<OUTPUT_TRIGGER/>"
                    )
                    update_xml = (
                        "<CONFIG>"
                        f'<UPDATE class="OUTPUT" id="{xml_escape(output.output_id)}" type="{output.output_type}">'
                        f"<NAME>{xml_escape(output.name)}</NAME>"
                        f"<CURR_STATE>{output.curr_state}</CURR_STATE>"
                        f"<FUNCTION>{output.output_function}</FUNCTION>"
                        f"<TIME>{output.time}</TIME>"
                        f"<OPTIONS>{output.options}</OPTIONS>"
                        f"{trigger_block}"
                        "<X10>"
                        f"<OUTPUT_TYPE>{output.x10_output_type}</OUTPUT_TYPE>"
                        f"<DIM_VALUE>{output.x10_dim_value}</DIM_VALUE>"
                        f"<HOUSE_CODE>{output.x10_house_code}</HOUSE_CODE>"
                        f"<DEVICE_CODE>{output.x10_device_code}</DEVICE_CODE>"
                        "</X10>"
                        "</UPDATE>"
                        "</CONFIG>"
                    )
                    update_responses = await self._send_and_read_unlocked(
                        update_xml, wait_seconds=0.6, tail_seconds=0.05, stop_on_result=True
                    )
                    for raw in update_responses:
                        err = _extract_result_error(raw)
                        if err:
                            raise CCSMuSDOError(err)
                else:
                    if curr_state is not None:
                        output.curr_state = int(curr_state)
                    else:
                        output.curr_state = 1 if output.curr_state == 2 else 0

                set_xml = (
                    f'<SET class="OUTPUT" id="{xml_escape(output.output_id)}">'
                    f"<NEW_STATE>{output.curr_state}</NEW_STATE>"
                    "</SET>"
                )
                set_responses = await self._send_and_read_unlocked(
                    set_xml, wait_seconds=0.6, tail_seconds=0.05, stop_on_result=True
                )
                for raw in set_responses:
                    err = _extract_result_error(raw)
                    if err:
                        raise CCSMuSDOError(err)

                snapshot.outputs[output_id] = output
                return snapshot
            except CCSMuSDODisconnectedError:
                raise
            except Exception as err:
                await self._close_unlocked()
                raise CCSMuSDOError(str(err)) from err

    async def async_set_keypad_colors(
        self,
        keypad_id: str,
        *,
        blank_delay: int | None = None,
        color_key_active: tuple[int, int, int] | None = None,
        color_key_deactive: tuple[int, int, int] | None = None,
        color_amb_active: tuple[int, int, int] | None = None,
        color_amb_deactive: tuple[int, int, int] | None = None,
        previous: PanelSnapshot | None = None,
    ) -> PanelSnapshot:
        """Update keypad LED colors and/or blank delay without stale read-back bounce."""
        async with self._io_lock:
            if not self._connection_enabled:
                raise CCSMuSDODisconnectedError("Verbinding met ccsMuSDO is uitgeschakeld.")
            try:
                await self._ensure_authenticated_unlocked()
                snapshot = self._new_snapshot(previous)
                existing = snapshot.keypads.get(
                    keypad_id, KeypadInfo(keypad_id=keypad_id, name=f"Keypad {keypad_id}")
                )

                delay_val = (
                    existing.blank_delay
                    if blank_delay is None
                    else max(0, min(200, int(blank_delay)))
                )
                ka = color_key_active or existing.color_key_active
                kd = color_key_deactive or existing.color_key_deactive
                aa = color_amb_active or existing.color_amb_active
                ad = color_amb_deactive or existing.color_amb_deactive

                update_xml = (
                    "<CONFIG>"
                    f'<UPDATE class="KEYPAD" id="{keypad_id}">'
                    f"<BLANK_DELAY>{delay_val}</BLANK_DELAY>"
                    f"<COLOR_KEY_ACTIVE><RED>{ka[0]}</RED><GREEN>{ka[1]}</GREEN><BLUE>{ka[2]}</BLUE></COLOR_KEY_ACTIVE>"
                    f"<COLOR_KEY_DEACTIVE><RED>{kd[0]}</RED><GREEN>{kd[1]}</GREEN><BLUE>{kd[2]}</BLUE></COLOR_KEY_DEACTIVE>"
                    f"<COLOR_AMB_ACTIVE><RED>{aa[0]}</RED><GREEN>{aa[1]}</GREEN><BLUE>{aa[2]}</BLUE></COLOR_AMB_ACTIVE>"
                    f"<COLOR_AMB_DEACTIVE><RED>{ad[0]}</RED><GREEN>{ad[1]}</GREEN><BLUE>{ad[2]}</BLUE></COLOR_AMB_DEACTIVE>"
                    "</UPDATE>"
                    "</CONFIG>"
                )

                responses = await self._send_and_read_unlocked(
                    update_xml, wait_seconds=0.6, tail_seconds=0.04, stop_on_result=True
                )
                for raw in responses:
                    err = _extract_result_error(raw)
                    if err:
                        raise CCSMuSDOError(err)

                snapshot.keypads[keypad_id] = KeypadInfo(
                    keypad_id=keypad_id,
                    name=existing.name,
                    device_id=existing.device_id,
                    blank_delay=delay_val,
                    color_key_active=ka,
                    color_key_deactive=kd,
                    color_amb_active=aa,
                    color_amb_deactive=ad,
                )

                return snapshot
            except CCSMuSDODisconnectedError:
                raise
            except Exception as err:
                await self._close_unlocked()
                raise CCSMuSDOError(str(err)) from err

    async def async_update_user(
        self,
        user_id: str,
        *,
        name: str | None = None,
        pin: str | None = None,
        options: int | None = None,
        method: int | None = None,
        areas: list[str] | None = None,
        previous: PanelSnapshot | None = None,
    ) -> PanelSnapshot:
        """Maak een gebruiker aan (user_id='0') of werk een bestaande gebruiker bij."""
        async with self._io_lock:
            if not self._connection_enabled:
                raise CCSMuSDODisconnectedError("Verbinding met ccsMuSDO is uitgeschakeld.")
            try:
                await self._ensure_authenticated_unlocked()
                snapshot = self._new_snapshot(previous)

                is_new = str(user_id).strip() in ("", "0")
                target_id = "0" if is_new else str(user_id).strip()
                existing = None if is_new else snapshot.users.get(target_id)
                if not is_new and existing is None:
                    raise CCSMuSDOError(f"Onbekende gebruiker id={target_id}")

                final_name = name if name is not None else (existing.name if existing else "")
                final_pin = (pin if pin is not None else (existing.pin if existing else "")).strip()
                final_options = int(options) if options is not None else (existing.options if existing else 0)
                final_method = int(method) if method is not None else (existing.method if existing else 1)
                final_areas = [str(a).strip() for a in (areas if areas is not None else (existing.areas if existing else [])) if str(a).strip()]

                if not final_name:
                    raise CCSMuSDOError("Gebruikersnaam mag niet leeg zijn.")
                if not final_pin.isdigit() or len(final_pin) not in (4, 6):
                    raise CCSMuSDOError("Pincode moet uit 4 of 6 cijfers bestaan.")
                for uid, other in snapshot.users.items():
                    if uid != target_id and other.pin == final_pin:
                        raise CCSMuSDOError("Deze pincode is al in gebruik door een andere gebruiker.")

                areas_xml = "".join(
                    f'<AREA id="{xml_escape(aid)}"/>' for aid in final_areas
                )
                update_xml = (
                    "<CONFIG>"
                    f'<UPDATE class="USER" id="{xml_escape(target_id)}">'
                    f"<NAME>{xml_escape(final_name)}</NAME>"
                    f"<PIN>{xml_escape(final_pin)}</PIN>"
                    f"<OPTIONS>{final_options}</OPTIONS>"
                    f"<METHOD>{final_method}</METHOD>"
                    f"<AREAS>{areas_xml}</AREAS>"
                    "</UPDATE>"
                    "</CONFIG>"
                )
                responses = await self._send_and_read_unlocked(
                    update_xml, wait_seconds=0.65, tail_seconds=0.05, stop_on_result=True
                )
                for raw in responses:
                    err = _extract_result_error(raw)
                    if err:
                        raise CCSMuSDOError(err)

                user_responses = await self._send_and_read_unlocked(
                    '<QUERY type="CONFIG" class="USER"/>',
                    wait_seconds=0.65,
                    tail_seconds=0.05,
                    stop_on_result=True,
                )
                snapshot.users = {}
                for raw in user_responses:
                    self._apply_xml_to_snapshot(raw, snapshot)

                return snapshot
            except CCSMuSDODisconnectedError:
                raise
            except Exception as err:
                await self._close_unlocked()
                raise CCSMuSDOError(str(err)) from err

    async def async_delete_user(
        self,
        user_id: str,
        previous: PanelSnapshot | None = None,
    ) -> PanelSnapshot:
        """Verwijder een gebruiker op basis van user_id."""
        async with self._io_lock:
            if not self._connection_enabled:
                raise CCSMuSDODisconnectedError("Verbinding met ccsMuSDO is uitgeschakeld.")
            try:
                await self._ensure_authenticated_unlocked()
                target_id = str(user_id).strip()
                if not target_id or target_id == "0":
                    raise CCSMuSDOError("Ongeldige user_id om te verwijderen.")

                delete_xml = f'<CONFIG><DELETE class="USER" id="{xml_escape(target_id)}"/></CONFIG>'
                responses = await self._send_and_read_unlocked(
                    delete_xml, wait_seconds=0.65, tail_seconds=0.05, stop_on_result=True
                )
                for raw in responses:
                    err = _extract_result_error(raw)
                    if err:
                        raise CCSMuSDOError(err)

                snapshot = self._new_snapshot(previous)
                user_responses = await self._send_and_read_unlocked(
                    '<QUERY type="CONFIG" class="USER"/>',
                    wait_seconds=0.65,
                    tail_seconds=0.05,
                    stop_on_result=True,
                )
                snapshot.users = {}
                for raw in user_responses:
                    self._apply_xml_to_snapshot(raw, snapshot)

                return snapshot
            except CCSMuSDODisconnectedError:
                raise
            except Exception as err:
                await self._close_unlocked()
                raise CCSMuSDOError(str(err)) from err

    async def async_sync_time(self, timestamp: str | None = None) -> None:
        """Synchronize the panel system clock (YYYY-MM-DD HH:MM:SS)."""
        async with self._io_lock:
            if not self._connection_enabled:
                raise CCSMuSDODisconnectedError("Verbinding met ccsMuSDO is uitgeschakeld.")
            try:
                await self._ensure_authenticated_unlocked()
                if timestamp is None:
                    timestamp = dt_util.now().strftime("%Y-%m-%d %H:%M:%S")
                update_xml = (
                    "<CONFIG>"
                    "<SYSDATE>"
                    f"<DATETIME>{xml_escape(timestamp)}</DATETIME>"
                    "</SYSDATE>"
                    "</CONFIG>"
                )
                responses = await self._send_and_read_unlocked(
                    update_xml, wait_seconds=0.6, tail_seconds=0.05, stop_on_result=True
                )
                for raw in responses:
                    err = _extract_result_error(raw)
                    if err:
                        raise CCSMuSDOError(err)
            except CCSMuSDODisconnectedError:
                raise
            except Exception as err:
                await self._close_unlocked()
                raise CCSMuSDOError(str(err)) from err

    @staticmethod
    def _apply_xml_to_snapshot(raw_xml: str, snapshot: PanelSnapshot) -> None:
        try:
            root = ET.fromstring(sanitize_xml(raw_xml))
        except ET.ParseError as exc:
            _LOGGER.debug("Kon XML-fragment niet parsen: %s", exc)
            return

        if root.tag == "RESULT" and root.attrib.get("type") == "LOGIN":
            product = (root.findtext("PRODUCT") or "").strip()
            version = (root.findtext("VERSION") or "").strip()
            udid = (root.findtext("UDID") or "").strip()
            started_at = parse_panel_datetime(root.findtext("DATETIME"))
            if product:
                snapshot.product = product
            if version:
                snapshot.version = version
            if udid:
                snapshot.udid = udid
            if started_at is not None:
                snapshot.session_started_at = started_at

        if root.tag == "RESULT" and root.attrib.get("type") == "TROUBLES":
            updated_troubles: dict[str, TroubleInfo] = {}
            for idx, tr_el in enumerate(root.findall(".//TROUBLE"), start=1):
                tid = (tr_el.attrib.get("id") or str(idx)).strip()
                name = " ".join((tr_el.findtext("NAME") or f"Trouble {tid}").split())
                tcode = (tr_el.findtext("TROUBLE_CODE") or "").strip() or None
                scode = (tr_el.findtext("SOURCE_CODE") or "").strip() or None
                updated_troubles[tid] = TroubleInfo(
                    trouble_id=tid,
                    name=name,
                    trouble_code=tcode,
                    source_code=scode,
                )
            snapshot.troubles = updated_troubles

        if root.tag == "RESULT" and root.attrib.get("type") == "LOGENTRY":
            entries: list[LogEntryInfo] = []
            for le_el in root.findall(".//LOGENTRY"):
                eid = _parse_int(le_el.attrib.get("id"), 0)
                event = _parse_int(le_el.findtext("EVENT"), -1)
                actor_nr = _parse_int(le_el.findtext("ACTOR_NR"), 0)
                victim_nr = _parse_int(le_el.findtext("VICTIM_NR"), 0)
                text = (le_el.findtext("TEXT") or "").strip()
                local_dt = (
                    le_el.findtext("LOCAL_DATETIME")
                    or le_el.findtext("DATETIME")
                    or ""
                ).strip()

                formatted = _format_logentry(
                    event=event,
                    actor_nr=actor_nr,
                    victim_nr=victim_nr,
                    text=text,
                    areas=snapshot.areas,
                )
                if formatted is None:
                    continue

                severity, description = formatted
                entries.append(
                    LogEntryInfo(
                        entry_id=eid,
                        local_datetime=local_dt,
                        event=event,
                        actor_nr=actor_nr,
                        victim_nr=victim_nr,
                        text=text,
                        severity=severity,
                        description=description,
                    )
                )

            entries.reverse()
            snapshot.log_entries = entries

        for area_el in root.findall(".//AREA"):
            aid = (area_el.attrib.get("id") or "").strip()
            if not aid:
                continue
            area = snapshot.areas.get(aid) or AreaInfo(area_id=aid, name=f"Area {aid}")

            name = (area_el.findtext("NAME") or "").strip()
            if name:
                area.name = name

            curr_state = (area_el.findtext("CURR_STATE") or "").strip()
            if curr_state.isdigit():
                area.curr_state = int(curr_state)

            open_zone_els = area_el.findall("./OPEN_ZONES/OPEN_ZONE")
            if open_zone_els:
                area.open_zones = [
                    " ".join((oz.findtext("NAME") or oz.attrib.get("id") or "").split())
                    for oz in open_zone_els
                ]
            elif area_el.find("./OPEN_ZONES") is not None:
                area.open_zones = []

            trouble_els = area_el.findall("./TROUBLES/TROUBLE")
            if trouble_els:
                area.troubles = [
                    " ".join((tr.findtext("NAME") or tr.attrib.get("id") or "").split())
                    for tr in trouble_els
                ]
            elif area_el.find("./TROUBLES") is not None:
                area.troubles = []

            snapshot.areas[aid] = area

        for inp_el in root.findall(".//INPUT"):
            zid = (inp_el.attrib.get("id") or "").strip()
            if not zid:
                continue
            zone = snapshot.zones.get(zid) or ZoneInfo(zone_id=zid, name=f"Zone {zid}")

            name = (inp_el.findtext("NAME") or "").strip()
            if name:
                zone.name = name

            ztype = (inp_el.findtext("TYPE") or "").strip()
            if ztype:
                zone.zone_type = ztype

            bypass_el = inp_el.find("BYPASS")
            if bypass_el is not None and bypass_el.text is not None:
                bypass = bypass_el.text.strip()
                if bypass != "":
                    zone.bypass = bypass

            options = (inp_el.findtext("OPTIONS") or "").strip()
            if options.isdigit():
                zone.options = int(options)

            curr_state = (inp_el.findtext("CURR_STATE") or "").strip()
            if curr_state.isdigit():
                zone.curr_state = int(curr_state)

            area_refs = [
                (a.attrib.get("id") or "").strip()
                for a in inp_el.findall("./AREAS/AREA")
                if (a.attrib.get("id") or "").strip()
            ]
            if area_refs:
                zone.areas = area_refs

            snapshot.zones[zid] = zone

        for out_el in root.findall(".//OUTPUT"):
            oid = (out_el.attrib.get("id") or "").strip()
            if not oid:
                continue
            output = snapshot.outputs.get(oid) or OutputInfo(
                output_id=oid, name=f"Output {oid}"
            )

            otype_attr = out_el.attrib.get("type")
            if otype_attr is not None:
                output.output_type = _parse_int(otype_attr, output.output_type)

            name = (out_el.findtext("NAME") or "").strip()
            if name:
                output.name = name

            output.curr_state = _parse_int(out_el.findtext("CURR_STATE"), output.curr_state)
            output.output_function = _parse_int(
                out_el.findtext("FUNCTION"), output.output_function
            )
            output.time = _parse_int(out_el.findtext("TIME"), output.time)
            output.options = _parse_int(out_el.findtext("OPTIONS"), output.options)

            x10_el = out_el.find("./X10")
            if x10_el is not None:
                output.x10_output_type = _parse_int(
                    x10_el.findtext("OUTPUT_TYPE"), output.x10_output_type
                )
                output.x10_dim_value = _parse_int(
                    x10_el.findtext("DIM_VALUE"), output.x10_dim_value
                )
                output.x10_house_code = _parse_int(
                    x10_el.findtext("HOUSE_CODE"), output.x10_house_code
                )
                output.x10_device_code = _parse_int(
                    x10_el.findtext("DEVICE_CODE"), output.x10_device_code
                )

            trigger_els = out_el.findall("./OUTPUT_TRIGGER/INPUT")
            if trigger_els:
                output.output_triggers = [
                    (tr.attrib.get("id") or "").strip()
                    for tr in trigger_els
                    if (tr.attrib.get("id") or "").strip()
                ]
            elif out_el.find("./OUTPUT_TRIGGER") is not None:
                output.output_triggers = []

            snapshot.outputs[oid] = output

        for kp_el in root.findall(".//KEYPAD"):
            kid = (kp_el.attrib.get("id") or "").strip()
            if not kid:
                continue
            keypad = snapshot.keypads.get(kid) or KeypadInfo(
                keypad_id=kid, name=f"Keypad {kid}"
            )

            name = " ".join((kp_el.findtext("NAME") or "").split()).strip()
            if name:
                keypad.name = name

            dev_id = (kp_el.findtext("DEVICE_ID") or "").strip()
            if dev_id:
                keypad.device_id = dev_id

            keypad.blank_delay = _clamp_channel(
                kp_el.findtext("BLANK_DELAY"), keypad.blank_delay
            )
            keypad.color_key_active = _parse_rgb_group(
                kp_el, "COLOR_KEY_ACTIVE", keypad.color_key_active
            )
            keypad.color_key_deactive = _parse_rgb_group(
                kp_el, "COLOR_KEY_DEACTIVE", keypad.color_key_deactive
            )
            keypad.color_amb_active = _parse_rgb_group(
                kp_el, "COLOR_AMB_ACTIVE", keypad.color_amb_active
            )
            keypad.color_amb_deactive = _parse_rgb_group(
                kp_el, "COLOR_AMB_DEACTIVE", keypad.color_amb_deactive
            )

            snapshot.keypads[kid] = keypad

        for mbus_el in root.findall(".//MBUS"):
            mid = (mbus_el.attrib.get("id") or "").strip()
            if not mid:
                continue
            dev = snapshot.mbus_devices.get(mid) or MBusInfo(
                mbus_id=mid, name=f"MBUS {mid}"
            )

            name = (mbus_el.findtext("NAME") or "").strip()
            if name:
                dev.name = name

            dev.device_type = _parse_int(mbus_el.findtext("TYPE"), dev.device_type)
            dev.version = (mbus_el.findtext("VERSION") or "").strip() or dev.version
            dev.ip = (mbus_el.findtext("IP") or "").strip() or dev.ip
            dev.sn = _parse_int(mbus_el.findtext("SN"), dev.sn)
            dev.connection_type = _parse_int(
                mbus_el.findtext("CONNECTION_TYPE"), dev.connection_type
            )

            snapshot.mbus_devices[mid] = dev

        for usr_el in root.findall(".//USER"):
            uid = (usr_el.attrib.get("id") or "").strip()
            if not uid:
                continue
            user = snapshot.users.get(uid) or UserInfo(user_id=uid, name=f"User {uid}")

            name = (usr_el.findtext("NAME") or "").strip()
            if name:
                user.name = name

            pin_el = usr_el.find("PIN")
            if pin_el is not None and pin_el.text is not None:
                user.pin = pin_el.text.strip()

            user.options = _parse_int(usr_el.findtext("OPTIONS"), user.options)
            user.method = _parse_int(usr_el.findtext("METHOD"), user.method)

            area_refs = [
                (a.attrib.get("id") or "").strip()
                for a in usr_el.findall("./AREAS/AREA")
                if (a.attrib.get("id") or "").strip()
            ]
            if area_refs or usr_el.find("./AREAS") is not None:
                user.areas = area_refs

            snapshot.users[uid] = user

        for sys_el in root.findall(".//SYSTEM"):
            sid = (sys_el.attrib.get("id") or "1").strip()
            cfg = snapshot.system_config or SystemInfo(system_id=sid)
            name = (sys_el.findtext("NAME") or "").strip()
            if name:
                cfg.name = name
            cfg.lock = _parse_int(sys_el.findtext("LOCK"), cfg.lock)
            cfg.lock_time = _parse_int(sys_el.findtext("LOCK_TIME"), cfg.lock_time)
            cfg.pre_auto_arm = _parse_int(sys_el.findtext("PRE_AUTO_ARM"), cfg.pre_auto_arm)
            cfg.next_auto_arm = _parse_int(sys_el.findtext("NEXT_AUTO_ARM"), cfg.next_auto_arm)
            cfg.disp_del = _parse_int(sys_el.findtext("DISP_DEL"), cfg.disp_del)
            cfg.rep_del = _parse_int(sys_el.findtext("REP_DEL"), cfg.rep_del)
            cfg.pac_tx_delay = _parse_int(sys_el.findtext("PAC_TX_DELAY"), cfg.pac_tx_delay)
            cfg.options = _parse_int(sys_el.findtext("OPTIONS"), cfg.options)
            cfg.security = _parse_int(sys_el.findtext("SECURITY"), cfg.security)
            cfg.menu_logout_time = _parse_int(sys_el.findtext("MENU_LOGOUT_TIME"), cfg.menu_logout_time)
            cfg.time_zone = _parse_int(sys_el.findtext("TIMEZONE"), cfg.time_zone)
            dst_raw = (sys_el.findtext("DST") or "").strip().lower()
            if dst_raw:
                cfg.dst = dst_raw in {"1", "true", "yes"}
            cfg.test_hours = _parse_int(sys_el.findtext("TEST_HOURS"), cfg.test_hours)
            cfg.test_minutes = _parse_int(sys_el.findtext("TEST_MINUTES"), cfg.test_minutes)
            snapshot.system_config = cfg