"""3DES ECB helpers for CCS virtual keypad packets."""

from __future__ import annotations

import hashlib
import sys
from typing import Final

from Crypto.Cipher import DES3

BLOCK_SIZE: Final[int] = 8
DEFAULT_KEY_HEX: Final[str] = "6a234611eb8c48d1f9084aaee8f7fb779efc8748cfecbace"
KEY: Final[bytes] = bytes.fromhex(DEFAULT_KEY_HEX)


def derive_key_from_device_key(device_key: str, salt: str = "") -> bytes:
    """Derive a 24-byte 3DES key matching client.py key derivation when needed."""
    digest = hashlib.sha256((salt + device_key).encode("utf-8")).digest()
    return digest[:24]


def _normalize_key(key: bytes | None) -> bytes:
    resolved = KEY if key is None else key
    if len(resolved) not in (16, 24):
        raise ValueError(f"Invalid 3DES key length: {len(resolved)} bytes")
    return DES3.adjust_key_parity(resolved)


def decrypt_packet(
    hex_or_bytes: str | bytes | bytearray | memoryview,
    *,
    key: bytes | None = None,
    strict_blocks: bool = False,
) -> str:
    """Decrypt 3DES ECB bytes (or hex string), tolerating trailing/partial bytes."""
    if isinstance(hex_or_bytes, str):
        cleaned = hex_or_bytes.replace(" ", "").replace(":", "").strip()
        if not cleaned:
            return ""
        data = bytes.fromhex(cleaned)
    else:
        data = bytes(hex_or_bytes)

    if not data:
        return ""

    usable = (len(data) // BLOCK_SIZE) * BLOCK_SIZE
    if strict_blocks and usable != len(data):
        raise ValueError(f"Ciphertext length {len(data)} is not a multiple of {BLOCK_SIZE}")
    if usable == 0:
        return ""

    cipher = DES3.new(_normalize_key(key), DES3.MODE_ECB)
    decrypted = cipher.decrypt(data[:usable])
    return decrypted.rstrip(b"\x00").decode("latin-1", errors="replace")


def encrypt_packet(
    xml: str,
    *,
    key: bytes | None = None,
) -> bytes:
    """Encrypt an XML payload with zero-padding to an 8-byte 3DES ECB boundary."""
    raw = xml.encode("latin-1")
    pad_len = (-len(raw)) % BLOCK_SIZE
    padded = raw + (b"\x00" * pad_len)
    cipher = DES3.new(_normalize_key(key), DES3.MODE_ECB)
    return cipher.encrypt(padded)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("Usage: python ccs_crypto.py <hex_payload>")
    print(decrypt_packet(sys.argv[1]))