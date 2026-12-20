"""Async virtual keypad client for the alarm panel."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
import random
import re
from typing import Callable

from .ccs_crypto import decrypt_packet, encrypt_packet

_LOGGER = logging.getLogger(__name__)

STX = 0x02
ETX = 0x03
DES3_BLOCK_SIZE = 8

_ERRORCODE_RE = re.compile(r'errorcode="(-?\d+)"')
_CTRL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f-\x9f\ufffd]")
_LCD_TOKEN_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ("[^]", "[↵]"),
)

KNOWN_KEYS: dict[str, int] = {
    # Digits
    "1": 0x4E,  # 'N'
    "2": 0x4D,  # 'M'
    "3": 0x4F,  # 'O'
    "4": 0x4A,  # 'J'
    "5": 0x4B,  # 'K'
    "6": 0x4C,  # 'L'
    "7": 0x48,  # 'H'
    "8": 0x50,  # 'P'
    "9": 0x58,  # 'X'
    "0": 0x49,  # 'I'
    # Navigation / Control
    "esc": 0x56,    # 'V' (Esc / Clear)
    "enter": 0x57,  # 'W' (Enter / OK)
    "left": 0x46,   # 'F' (Arrow Left)
    "right": 0x47,  # 'G' (Arrow Right)
    # Function & Special keys
    "f1": 0x45,      # 'E' (F1 / Up / Down)
    "f2": 0x44,      # 'D' (F2 / F1)
    "f3": 0x43,      # 'C' (F3 / F2)
    "police": 0x41,  # 'A' (F4 / F3)
    "u": 0x55,       # 'U' (Extra key)
    "fire": 0x51,    # 'Q' (Fire Alarm when pressed twice)
}


class KeypadError(Exception):
    """Base error for virtual keypad communication."""


class SessionActiveError(KeypadError):
    """Raised when the panel rejects the connection with errorcode -22."""


@dataclass(slots=True)
class KeypadState:
    """Snapshot of the virtual keypad display and LED status."""

    line1: str = ""
    line2: str = ""
    led_bytes: bytes = b""
    connected: bool = False
    last_error: str | None = None

    @property
    def lcd_text(self) -> str:
        """Combined single-line representation for HA sensors."""
        return f"{self.line1} | {self.line2}".strip(" |")

    @property
    def led_hex(self) -> str:
        return self.led_bytes.hex(" ")


StateCallback = Callable[[KeypadState], None]


def _extract_errorcode(xml_text: str) -> int | None:
    match = _ERRORCODE_RE.search(xml_text)
    return int(match.group(1)) if match else None


def _normalize_lcd_tokens(text: str) -> str:
    """Replace panel LCD symbol placeholders such as [^] with [↵]."""
    for src, dst in _LCD_TOKEN_REPLACEMENTS:
        text = text.replace(src, dst)
    return text


def _sanitize_lcd_line(
    text: str,
    *,
    keep_trailing_space: bool = False,
    keep_leading_space: bool = False,
) -> str:
    """Strip non-printable LCD control bytes and normalize LCD tokens."""
    cleaned = _CTRL_CHARS_RE.sub(" ", text)
    cleaned = _normalize_lcd_tokens(cleaned)
    cleaned = (
        re.sub(r" {2,}", " ", cleaned)
        if not (keep_leading_space or keep_trailing_space)
        else cleaned
    )
    if keep_leading_space:
        cleaned = cleaned.lstrip("\r\n")
    else:
        cleaned = cleaned.lstrip()
    return cleaned.rstrip() if keep_trailing_space else cleaned.strip()


def _parse_lcd_0x30(payload: bytes) -> tuple[str, str] | None:
    """Parse length-prefixed two-line LCD 0x30 payload: [len1][line1][len2][line2]."""
    if len(payload) < 2:
        return None
    len1 = payload[0]
    pos1 = 1 + len1
    if pos1 > len(payload):
        return None
    line1_raw = payload[1:pos1]

    if pos1 == len(payload):
        return (
            _sanitize_lcd_line(
                line1_raw.decode("latin-1", errors="replace"),
                keep_leading_space=True,
                keep_trailing_space=True,
            ),
            "",
        )

    len2 = payload[pos1]
    pos2 = pos1 + 1 + len2
    if pos2 != len(payload):
        return None

    line2_raw = payload[pos1 + 1 : pos2]
    return (
        _sanitize_lcd_line(
            line1_raw.decode("latin-1", errors="replace"),
            keep_leading_space=True,
            keep_trailing_space=True,
        ),
        _sanitize_lcd_line(
            line2_raw.decode("latin-1", errors="replace"),
            keep_leading_space=True,
            keep_trailing_space=True,
        ),
    )


def _safe_decrypt(data: bytes, label: str) -> str:
    """Decrypt 3DES ECB packets safely when framing may be partial."""
    if not data:
        return ""
    usable = (len(data) // DES3_BLOCK_SIZE) * DES3_BLOCK_SIZE
    if usable == 0:
        _LOGGER.debug("Ignoring short %s (%d B): %s", label, len(data), data.hex(" "))
        return ""
    if usable != len(data):
        _LOGGER.debug(
            "Trimming %d trailing bytes from %s (%d B)",
            len(data) - usable,
            label,
            len(data),
        )
    try:
        return decrypt_packet(data[:usable])
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Failed to decrypt %s: %s", label, err)
        return ""


class VirtualKeypad:
    """Manages a hijacked virtual keypad session with auto-reconnect."""

    def __init__(
        self,
        panel_ip: str,
        local_ip: str,
        *,
        panel_port: int = 20000,
        listen_port: int = 23456,
        keypad_id: int = 1,
        connect_timeout: float = 10.0,
        base_backoff: float = 2.0,
        max_backoff: float = 60.0,
        session_busy_backoff: float = 15.0,
        on_state_change: StateCallback | None = None,
    ) -> None:
        self.panel_ip = panel_ip
        self.local_ip = local_ip
        self.panel_port = panel_port
        self.listen_port = listen_port
        self.keypad_id = keypad_id
        self.connect_timeout = connect_timeout
        self.base_backoff = base_backoff
        self.max_backoff = max_backoff
        self.session_busy_backoff = session_busy_backoff
        self._on_state_change = on_state_change

        self.state = KeypadState()
        self._server: asyncio.AbstractServer | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._connected_event = asyncio.Event()
        self._disconnected_event = asyncio.Event()
        self._write_lock = asyncio.Lock()
        self._buffer = bytearray()

        self._stop_event = asyncio.Event()
        self._runner_task: asyncio.Task[None] | None = None

    @property
    def is_connected(self) -> bool:
        return self.state.connected and self._writer is not None

    async def start(self, *, wait_until_connected: bool = False) -> None:
        """Start the background reconnect supervisor task."""
        if self._runner_task is not None and not self._runner_task.done():
            return
        self._stop_event.clear()
        self._runner_task = asyncio.create_task(
            self._run_forever(),
            name=f"virtual_keypad_{self.keypad_id}",
        )
        if wait_until_connected:
            await asyncio.wait_for(
                self._connected_event.wait(),
                timeout=self.connect_timeout + 5.0,
            )

    async def stop(self) -> None:
        """Stop auto-reconnect and close active sockets cleanly."""
        self._stop_event.set()
        if self._runner_task is not None:
            self._runner_task.cancel()
            try:
                await self._runner_task
            except asyncio.CancelledError:
                pass
            self._runner_task = None
        await self._close_transport()

    async def _run_forever(self) -> None:
        """Connect, monitor the session, and reconnect with backoff on failure."""
        backoff = self.base_backoff

        while not self._stop_event.is_set():
            try:
                await self._connect_once()
                backoff = self.base_backoff
                await self._disconnected_event.wait()
                if self._stop_event.is_set():
                    break
                _LOGGER.info("Virtual keypad disconnected; scheduling reconnect")

            except asyncio.CancelledError:
                raise

            except SessionActiveError as err:
                self._set_error(str(err))
                wait_time = max(backoff, self.session_busy_backoff)
                _LOGGER.warning(
                    "Panel session already active (-22); retrying in %.1fs",
                    wait_time,
                )
                await self._sleep_or_stop(wait_time)
                backoff = min(
                    max(backoff * 2, self.session_busy_backoff), self.max_backoff
                )
                continue

            except (OSError, asyncio.TimeoutError, KeypadError) as err:
                self._set_error(str(err))
                jitter = random.uniform(0.0, min(1.0, backoff * 0.1))
                wait_time = backoff + jitter
                _LOGGER.warning(
                    "Virtual keypad connection failed (%s); retrying in %.1fs",
                    err,
                    wait_time,
                )
                await self._sleep_or_stop(wait_time)
                backoff = min(backoff * 2, self.max_backoff)
                continue

            finally:
                await self._close_transport()

            await self._sleep_or_stop(self.base_backoff)

    async def _sleep_or_stop(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass

    async def _connect_once(self) -> None:
        """Start the local callback server and trigger a single HIJACK handshake."""
        self._connected_event.clear()
        self._disconnected_event.clear()
        self._buffer.clear()

        self._server = await asyncio.start_server(
            self._handle_callback_client,
            host="0.0.0.0",
            port=self.listen_port,
            reuse_address=True,
        )
        _LOGGER.debug("Listening for keypad callback on port %s", self.listen_port)

        await self._send_hijack_command()
        await asyncio.wait_for(
            self._connected_event.wait(),
            timeout=self.connect_timeout,
        )

    def _reset_display_state(self) -> bool:
        """Clear stale LCD and LED values when disconnected."""
        changed = False
        if self.state.connected:
            self.state.connected = False
            changed = True
        if self.state.line1 or self.state.line2 or self.state.led_bytes:
            self.state.line1 = ""
            self.state.line2 = ""
            self.state.led_bytes = b""
            changed = True
        return changed

    async def _close_transport(self) -> None:
        """Close active callback connection and listening server."""
        if self._writer is not None:
            self._writer.close()
            try:
                await asyncio.wait_for(self._writer.wait_closed(), timeout=2.0)
            except (OSError, asyncio.TimeoutError):
                pass
            self._writer = None

        if self._server is not None:
            self._server.close()
            try:
                await asyncio.wait_for(self._server.wait_closed(), timeout=2.0)
            except (OSError, asyncio.TimeoutError):
                pass
            self._server = None

        self._buffer.clear()
        if self._reset_display_state():
            self._emit_state()

    async def send_key(self, key: str | int) -> None:
        """Send a single key press by name (e.g. '1', 'enter') or raw keycode."""
        if isinstance(key, str):
            norm = key.strip().lower()
            if norm not in KNOWN_KEYS:
                raise ValueError(f"Unknown key: {key!r}")
            keycode = KNOWN_KEYS[norm]
        else:
            keycode = key

        frame = bytes([STX, 0x0B, keycode, ETX])
        await self.send_raw(frame)

    async def send_sequence(
        self,
        keys: list[str | int] | str,
        *,
        delay: float = 0.25,
    ) -> None:
        """Send a sequence of keys (e.g. '1234' or ['1', '2', '3', '4', 'enter'])."""
        items: list[str | int] = list(keys) if isinstance(keys, str) else keys
        for idx, key in enumerate(items):
            await self.send_key(key)
            if delay > 0 and idx < len(items) - 1:
                await asyncio.sleep(delay)

    async def send_raw(self, frame: bytes) -> None:
        """Send a raw STX/ETX frame to the panel over the callback socket."""
        async with self._write_lock:
            if not self._writer or self._writer.is_closing():
                raise ConnectionError("Virtual keypad is not connected")
            self._writer.write(frame)
            await self._writer.drain()
            _LOGGER.debug("Sent frame (%d B): %s", len(frame), frame.hex(" "))

    async def _send_hijack_command(self) -> None:
        """Connect to the hijack port and issue the encrypted <HIJACK> XML command."""
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(self.panel_ip, self.panel_port),
            timeout=5.0,
        )
        try:
            banner_raw = await asyncio.wait_for(reader.read(4096), timeout=5.0)
            banner = _safe_decrypt(banner_raw, "banner")
            if banner:
                _LOGGER.debug("Panel banner: %s", banner)

            banner_code = _extract_errorcode(banner)
            if banner_code == -22:
                raise SessionActiveError("Panel reported active session (errorcode -22)")

            trigger_xml = (
                f'<HIJACK class="KEYPAD" id="{self.keypad_id}">'
                f"<IP>{self.local_ip}</IP>"
                f"<PORTNR>{self.listen_port}</PORTNR>"
                f"</HIJACK>"
            )
            writer.write(encrypt_packet(trigger_xml))
            await writer.drain()

            resp_raw = await asyncio.wait_for(reader.read(4096), timeout=5.0)
            if resp_raw:
                resp = _safe_decrypt(resp_raw, "HIJACK response")
                if resp:
                    _LOGGER.debug("HIJACK response: %s", resp)
                resp_code = _extract_errorcode(resp)
                if resp_code == -22:
                    raise SessionActiveError(
                        "HIJACK rejected: session already active (errorcode -22)"
                    )
                if resp_code is not None and resp_code != 1:
                    raise KeypadError(
                        f"HIJACK failed with errorcode {resp_code}: {resp}"
                    )
        finally:
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), timeout=2.0)
            except (OSError, asyncio.TimeoutError):
                pass

    async def _handle_callback_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        """Handle the panel's reverse TCP connection on listen_port."""
        peer = writer.get_extra_info("peername")
        _LOGGER.info("Keypad callback connected from %s", peer)

        if self._writer is not None and not self._writer.is_closing():
            self._writer.close()

        self._writer = writer
        self._buffer.clear()
        self.state.line1 = ""
        self.state.line2 = ""
        self.state.led_bytes = b""
        self.state.connected = True
        self.state.last_error = None
        self._connected_event.set()
        self._emit_state()

        try:
            while True:
                chunk = await reader.read(4096)
                if not chunk:
                    _LOGGER.info("Panel closed keypad callback")
                    break
                self._buffer.extend(chunk)
                self._drain_buffer()
        except asyncio.CancelledError:
            raise
        except OSError as err:
            _LOGGER.warning("Keypad socket error: %s", err)
            self.state.last_error = str(err)
        finally:
            if self._writer is writer:
                self._writer = None
                self._buffer.clear()
                if self._reset_display_state():
                    self._emit_state()
                self._disconnected_event.set()
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), timeout=2.0)
            except (OSError, asyncio.TimeoutError):
                pass

    def _drain_buffer(self) -> None:
        """Extract all complete STX..ETX frames from the stream buffer."""
        while True:
            start = self._buffer.find(bytes([STX]))
            if start == -1:
                self._buffer.clear()
                return
            end = self._buffer.find(bytes([ETX]), start + 1)
            if end == -1:
                if start > 0:
                    del self._buffer[:start]
                return
            frame = bytes(self._buffer[start + 1 : end])
            del self._buffer[: end + 1]
            self._parse_frame(frame)

    def _parse_frame(self, frame: bytes) -> None:
        """Decode a single STX/ETX payload and emit state updates on change."""
        if len(frame) < 2:
            return
        addr, cmd = frame[0], frame[1]
        payload = frame[2:]
        changed = False

        if addr == 0x07 and cmd in (0x10, 0x20, 0x30):
            new_l1 = self.state.line1
            new_l2 = self.state.line2

            if cmd == 0x10 and payload:
                length = min(payload[0], len(payload) - 1)
                new_l1 = _sanitize_lcd_line(
                    payload[1 : 1 + length].decode("latin-1", errors="replace")
                )
            elif cmd == 0x20 and payload:
                length = min(payload[0], len(payload) - 1)
                new_l2 = _sanitize_lcd_line(
                    payload[1 : 1 + length].decode("latin-1", errors="replace"),
                    keep_trailing_space=True,
                )
            elif cmd == 0x30:
                _LOGGER.debug(
                    "LCD 0x30 raw (%d B): %s | %r",
                    len(payload),
                    payload.hex(" "),
                    payload,
                )
                parsed = _parse_lcd_0x30(payload)
                if parsed is not None:
                    new_l1, new_l2 = parsed
                elif b"\x0e" in payload:
                    l1, _, l2 = payload.partition(b"\x0e")
                    new_l1 = _sanitize_lcd_line(
                        l1.lstrip(b"\x0a").decode("latin-1", errors="replace")
                    )
                    new_l2 = _sanitize_lcd_line(
                        l2.decode("latin-1", errors="replace"),
                        keep_trailing_space=True,
                    )
                elif b"\x10" in payload:
                    parts = [
                        _sanitize_lcd_line(p.decode("latin-1", errors="replace"))
                        for p in payload.split(b"\x10")
                        if p
                    ]
                    new_l1 = parts[0] if len(parts) > 0 else new_l1
                    new_l2 = parts[1] if len(parts) > 1 else ""
                else:
                    raw = payload.lstrip(b"\x0a").decode("latin-1", errors="replace")
                    if len(raw) == 40 and "\n" not in raw and "\x0e" not in raw:
                        new_l1 = _sanitize_lcd_line(raw[:20], keep_trailing_space=True)
                        new_l2 = _sanitize_lcd_line(raw[20:], keep_trailing_space=True)
                    elif len(raw) == 32 and "\n" not in raw and "\x0e" not in raw:
                        new_l1 = _sanitize_lcd_line(raw[:16], keep_trailing_space=True)
                        new_l2 = _sanitize_lcd_line(raw[16:], keep_trailing_space=True)
                    elif "<" in raw and "<>" not in raw:
                        raw_l1, raw_l2 = raw.split("<", 1)
                        new_l1 = _sanitize_lcd_line(raw_l1)
                        new_l2 = _sanitize_lcd_line(
                            "<" + raw_l2.lstrip(), keep_trailing_space=True
                        )
                    elif "\n" in raw:
                        raw_l1, raw_l2 = raw.split("\n", 1)
                        new_l1 = _sanitize_lcd_line(raw_l1)
                        new_l2 = _sanitize_lcd_line(raw_l2, keep_trailing_space=True)
                    elif len(raw) > 20:
                        new_l1 = _sanitize_lcd_line(raw[:20])
                        new_l2 = _sanitize_lcd_line(raw[20:], keep_trailing_space=True)
                    else:
                        new_l1 = _sanitize_lcd_line(raw)
                        new_l2 = ""

            if new_l1 != self.state.line1 or new_l2 != self.state.line2:
                self.state.line1 = new_l1
                self.state.line2 = new_l2
                changed = True

        elif addr == 0x07 and cmd == 0x40:
            if payload != self.state.led_bytes:
                self.state.led_bytes = payload
                changed = True

        else:
            _LOGGER.debug(
                "Unhandled frame addr=0x%02x cmd=0x%02x payload=%s",
                addr,
                cmd,
                payload.hex(" "),
            )

        if changed:
            self._emit_state()

    def _set_error(self, message: str) -> None:
        if self.state.last_error != message:
            self.state.last_error = message
            self._emit_state()

    def _emit_state(self) -> None:
        if self._on_state_change is not None:
            snapshot = KeypadState(
                line1=self.state.line1,
                line2=self.state.line2,
                led_bytes=self.state.led_bytes,
                connected=self.state.connected,
                last_error=self.state.last_error,
            )
            self._on_state_change(snapshot)