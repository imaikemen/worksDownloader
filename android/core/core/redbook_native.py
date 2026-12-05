"""Pure-Python Xiaohongshu / RedNote read client and API signer.

Replaces the external Node.js ``@lucasygu/redbook`` ``read-daemon`` subprocess
with an in-process, zero-external-dependency implementation suitable for iOS
(where ``fork``/``exec`` and V8 JIT are prohibited) as well as desktop/Android.

Signing algorithm matches ``@lucasygu/redbook@0.8.2`` (``signing.js``, ported
from MIT-licensed ``Cloxl/xhshow``) including both ``XYS_`` (v4.3.1/4.3.5
144-byte payload) and ``XYW_`` (AES-128-CBC) formats plus ``x-s-common``.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
import gzip
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import random
import re
import socket
import ssl
import struct
import threading
import time
from typing import Any, Callable
import urllib.error
from urllib.parse import parse_qs, quote, urlencode, urljoin, urlsplit
import urllib.request
import zlib

# ---------------------------------------------------------------------------
# Platform configuration (matches @lucasygu/redbook/dist/lib/platform.js)
# ---------------------------------------------------------------------------

PLATFORMS: dict[str, dict[str, str]] = {
    "xhs": {
        "id": "xhs",
        "edithHost": "https://edith.xiaohongshu.com",
        "creatorHost": "https://creator.xiaohongshu.com",
        "homeUrl": "https://www.xiaohongshu.com",
        "uploadHost": "https://ros-upload.xiaohongshu.com",
        "cookieUrl": "https://www.xiaohongshu.com/",
        "signLocation": "https://www.xiaohongshu.com/explore",
    },
    "rednote": {
        "id": "rednote",
        "edithHost": "https://webapi.rednote.com",
        "creatorHost": "https://creator.rednote.com",
        "homeUrl": "https://www.rednote.com",
        "uploadHost": "https://ros-upload.rednote.com",
        "cookieUrl": "https://www.rednote.com/",
        "signLocation": "https://www.rednote.com/explore",
    },
}


def resolve_platform(explicit: str | None = None) -> dict[str, str]:
    raw = str(explicit or os.environ.get("REDBOOK_PLATFORM") or "xhs").strip().lower()
    base = PLATFORMS["rednote"] if raw in {"rednote", "global"} else PLATFORMS["xhs"]
    resolved = dict(base)
    if os.environ.get("REDBOOK_EDITH_HOST"):
        resolved["edithHost"] = os.environ["REDBOOK_EDITH_HOST"]
    if os.environ.get("REDBOOK_CREATOR_HOST"):
        resolved["creatorHost"] = os.environ["REDBOOK_CREATOR_HOST"]
    return resolved


# ---------------------------------------------------------------------------
# Signing & fingerprint constants (matches signing.js & fingerprint-data.js)
# ---------------------------------------------------------------------------

STANDARD_BASE64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
CUSTOM_BASE64 = "ZmserbBoHQtNP+wOcza/LpngG8yJq42KWYj0DSfdikx3VT16IlUAFM97hECvuRX5"
X3_BASE64 = "MfgqrsbcyzPQRStuvC7mn501HIJBo2DEFTKdeNOwxWXYZap89+/A4UVLhijkl63G"

_CUSTOM_B64_TRANS = str.maketrans(STANDARD_BASE64, CUSTOM_BASE64)
_X3_B64_TRANS = str.maketrans(STANDARD_BASE64, X3_BASE64)

HEX_KEY = (
    "71a302257793271ddd273bcee3e4b98d9d7935e1da33f5765e2ea8afb6dc77a5"
    "1a499d23b67c20660025860cbf13d4540d92497f58686c574e508f46e1956344"
    "f39139bf4faf22a3eef120b79258145b2feb5193b6478669961298e79bedca64"
    "6e1a693a926154a5a7a1bd1cf0dedb742f917a747a1e388b234f2277516db711"
    "6035439730fa61e9822a0eca7bff72d8"
)
_HEX_KEY_BYTES = bytes.fromhex(HEX_KEY)

VERSION_BYTES = (121, 104, 96, 41)
PAYLOAD_LENGTH = 144

ENV_TABLE = (115, 248, 83, 102, 103, 201, 181, 131, 99, 94, 4, 68, 250, 132, 21)
ENV_CHECKS_DEFAULT = (0, 1, 18, 1, 0, 0, 0, 0, 0, 0, 3, 0, 0, 0, 0)

A3_PREFIX = (2, 97, 51, 16)
HASH_IV = (1831565813, 461845907, 2246822507, 3266489909)
MAX_32BIT = 0xFFFFFFFF

SDK_VERSION = "4.3.5"
APP_ID = "xhs-pc-web"
PLATFORM_NAME = "Windows"
X3_PREFIX = "mns0301_"
XYS_PREFIX = "XYS_"
XYW_PREFIX = "XYW_"

XYW_AES_KEY = b"7cc4adla5ay0701v"
XYW_AES_IV = b"4uzjr7mbsibcaldp"
XYW_ENV_FLAGS = "0|0|0|1|0|0|1|0|0|0|1|0|0|0|0|1|0|0|1"
B1_SECRET_KEY = "xhswebmplfbt"
HEX_CHARS = "abcdef0123456789"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36 Edg/142.0.0.0"
)

GPU_VENDORS = (
    "Google Inc. (Intel)|ANGLE (Intel, Intel(R) HD Graphics 520 (0x1912) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "Google Inc. (Intel)|ANGLE (Intel, Intel(R) UHD Graphics 620 (0x00003EA0) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "Google Inc. (Intel)|ANGLE (Intel, Intel(R) UHD Graphics 630 (0x00003E9B) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "Google Inc. (Intel)|ANGLE (Intel, Intel(R) Iris(R) Xe Graphics (0x000046A8) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "Google Inc. (AMD)|ANGLE (AMD, AMD Radeon Graphics (0x00001636) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "Google Inc. (AMD)|ANGLE (AMD, AMD Radeon RX 580 2048SP (0x00006FDF) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "Google Inc. (AMD)|ANGLE (AMD, AMD Radeon RX 6600 XT (0x000073FF) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "Google Inc. (NVIDIA)|ANGLE (NVIDIA, NVIDIA GeForce GTX 1060 6GB (0x000010DE) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "Google Inc. (NVIDIA)|ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 (0x0000250F) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "Google Inc. (NVIDIA)|ANGLE (NVIDIA, NVIDIA GeForce RTX 3070 (0x00002488) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "Google Inc. (NVIDIA)|ANGLE (NVIDIA, NVIDIA GeForce RTX 4060 (0x00002882) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "Google Inc. (NVIDIA)|ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 (0x00002786) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "Google Inc. (NVIDIA)|ANGLE (NVIDIA, NVIDIA GeForce RTX 4090 (0x00002684) Direct3D11 vs_5_0 ps_5_0, D3D11)",
    "Google Inc. (Google)|ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver)",
)

SCREEN_RESOLUTIONS = (
    "1366;768",
    "1600;900",
    "1920;1080",
    "2560;1440",
    "3840;2160",
)
SCREEN_RESOLUTION_WEIGHTS = (0.25, 0.15, 0.4, 0.15, 0.05)

BROWSER_PLUGINS = (
    "PDF Viewer,Chrome PDF Viewer,Chromium PDF Viewer,"
    "Microsoft Edge PDF Viewer,WebKit built-in PDF"
)
FINGERPRINT_FONTS = (
    'system-ui, "Apple Color Emoji", "Segoe UI Emoji", "Segoe UI Symbol", '
    '"Noto Color Emoji", -apple-system, "Segoe UI", Roboto, Ubuntu, Cantarell, '
    '"Noto Sans", sans-serif, BlinkMacSystemFont, "Helvetica Neue", Arial, '
    '"PingFang SC", "PingFang TC", "PingFang HK", "Microsoft Yahei", "Microsoft JhengHei"'
)

# ---------------------------------------------------------------------------
# Pure-Python AES-128-CBC (FIPS-197 + PKCS#7) — zero third-party deps
# ---------------------------------------------------------------------------

_AES_SBOX = (
    0x63, 0x7C, 0x77, 0x7B, 0xF2, 0x6B, 0x6F, 0xC5, 0x30, 0x01, 0x67, 0x2B, 0xFE, 0xD7, 0xAB, 0x76,
    0xCA, 0x82, 0xC9, 0x7D, 0xFA, 0x59, 0x47, 0xF0, 0xAD, 0xD4, 0xA2, 0xAF, 0x9C, 0xA4, 0x72, 0xC0,
    0xB7, 0xFD, 0x93, 0x26, 0x36, 0x3F, 0xF7, 0xCC, 0x34, 0xA5, 0xE5, 0xF1, 0x71, 0xD8, 0x31, 0x15,
    0x04, 0xC7, 0x23, 0xC3, 0x18, 0x96, 0x05, 0x9A, 0x07, 0x12, 0x80, 0xE2, 0xEB, 0x27, 0xB2, 0x75,
    0x09, 0x83, 0x2C, 0x1A, 0x1B, 0x6E, 0x5A, 0xA0, 0x52, 0x3B, 0xD6, 0xB3, 0x29, 0xE3, 0x2F, 0x84,
    0x53, 0xD1, 0x00, 0xED, 0x20, 0xFC, 0xB1, 0x5B, 0x6A, 0xCB, 0xBE, 0x39, 0x4A, 0x4C, 0x58, 0xCF,
    0xD0, 0xEF, 0xAA, 0xFB, 0x43, 0x4D, 0x33, 0x85, 0x45, 0xF9, 0x02, 0x7F, 0x50, 0x3C, 0x9F, 0xA8,
    0x51, 0xA3, 0x40, 0x8F, 0x92, 0x9D, 0x38, 0xF5, 0xBC, 0xB6, 0xDA, 0x21, 0x10, 0xFF, 0xF3, 0xD2,
    0xCD, 0x0C, 0x13, 0xEC, 0x5F, 0x97, 0x44, 0x17, 0xC4, 0xA7, 0x7E, 0x3D, 0x64, 0x5D, 0x19, 0x73,
    0x60, 0x81, 0x4F, 0xDC, 0x22, 0x2A, 0x90, 0x88, 0x46, 0xEE, 0xB8, 0x14, 0xDE, 0x5E, 0x0B, 0xDB,
    0xE0, 0x32, 0x3A, 0x0A, 0x49, 0x06, 0x24, 0x5C, 0xC2, 0xD3, 0xAC, 0x62, 0x91, 0x95, 0xE4, 0x79,
    0xE7, 0xC8, 0x37, 0x6D, 0x8D, 0xD5, 0x4E, 0xA9, 0x6C, 0x56, 0xF4, 0xEA, 0x65, 0x7A, 0xAE, 0x08,
    0xBA, 0x78, 0x25, 0x2E, 0x1C, 0xA6, 0xB4, 0xC6, 0xE8, 0xDD, 0x74, 0x1F, 0x4B, 0xBD, 0x8B, 0x8A,
    0x70, 0x3E, 0xB5, 0x66, 0x48, 0x03, 0xF6, 0x0E, 0x61, 0x35, 0x57, 0xB9, 0x86, 0xC1, 0x1D, 0x9E,
    0xE1, 0xF8, 0x98, 0x11, 0x69, 0xD9, 0x8E, 0x94, 0x9B, 0x1E, 0x87, 0xE9, 0xCE, 0x55, 0x28, 0xDF,
    0x8C, 0xA1, 0x89, 0x0D, 0xBF, 0xE6, 0x42, 0x68, 0x41, 0x99, 0x2D, 0x0F, 0xB0, 0x54, 0xBB, 0x16,
)
_AES_RCON = (0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36)


def _xtime(a: int) -> int:
    return ((a << 1) ^ 0x1B) & 0xFF if (a & 0x80) else (a << 1)


def _aes128_expand_key(key: bytes) -> list[bytes]:
    if len(key) != 16:
        raise ValueError("AES-128 key must be 16 bytes")
    words = [list(key[i : i + 4]) for i in range(0, 16, 4)]
    for i in range(4, 44):
        temp = words[i - 1][:]
        if i % 4 == 0:
            temp = [_AES_SBOX[temp[1]] ^ _AES_RCON[(i // 4) - 1], _AES_SBOX[temp[2]], _AES_SBOX[temp[3]], _AES_SBOX[temp[0]]]
        words.append([words[i - 4][j] ^ temp[j] for j in range(4)])
    return [bytes(words[r * 4] + words[r * 4 + 1] + words[r * 4 + 2] + words[r * 4 + 3]) for r in range(11)]


def _aes128_encrypt_block(block: bytes, round_keys: list[bytes]) -> bytes:
    s = [block[i] ^ round_keys[0][i] for i in range(16)]
    for rnd in range(1, 11):
        # SubBytes + ShiftRows (column-major layout)
        s = [
            _AES_SBOX[s[0]], _AES_SBOX[s[5]], _AES_SBOX[s[10]], _AES_SBOX[s[15]],
            _AES_SBOX[s[4]], _AES_SBOX[s[9]], _AES_SBOX[s[14]], _AES_SBOX[s[3]],
            _AES_SBOX[s[8]], _AES_SBOX[s[13]], _AES_SBOX[s[2]], _AES_SBOX[s[7]],
            _AES_SBOX[s[12]], _AES_SBOX[s[1]], _AES_SBOX[s[6]], _AES_SBOX[s[11]],
        ]
        if rnd < 10:
            for c in range(0, 16, 4):
                a0, a1, a2, a3 = s[c], s[c + 1], s[c + 2], s[c + 3]
                t = a0 ^ a1 ^ a2 ^ a3
                s[c] = a0 ^ t ^ _xtime(a0 ^ a1)
                s[c + 1] = a1 ^ t ^ _xtime(a1 ^ a2)
                s[c + 2] = a2 ^ t ^ _xtime(a2 ^ a3)
                s[c + 3] = a3 ^ t ^ _xtime(a3 ^ a0)
        rk = round_keys[rnd]
        for i in range(16):
            s[i] ^= rk[i]
    return bytes(s)


def aes128_cbc_encrypt_pkcs7(plaintext: bytes, key: bytes, iv: bytes) -> bytes:
    if len(iv) != 16:
        raise ValueError("AES-128-CBC IV must be 16 bytes")
    pad_len = 16 - (len(plaintext) % 16)
    padded = plaintext + bytes([pad_len]) * pad_len
    round_keys = _aes128_expand_key(key)
    prev = iv
    out = bytearray()
    for offset in range(0, len(padded), 16):
        block = bytes(padded[offset + i] ^ prev[i] for i in range(16))
        enc = _aes128_encrypt_block(block, round_keys)
        out.extend(enc)
        prev = enc
    return bytes(out)


# ---------------------------------------------------------------------------
# Low-level signing primitives (exact parity with signing.js)
# ---------------------------------------------------------------------------

def _json_compact(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def custom_base64_encode(data: str | bytes | bytearray) -> str:
    raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    standard = base64.b64encode(raw).decode("ascii")
    return standard.translate(_CUSTOM_B64_TRANS)


def x3_base64_encode(data: bytes | bytearray) -> str:
    standard = base64.b64encode(bytes(data)).decode("ascii")
    return standard.translate(_X3_B64_TRANS)


def _rotate_left(val: int, n: int) -> int:
    return (((val << n) | (val >> (32 - n))) & MAX_32BIT)


def custom_hash_v2(input_bytes: bytes | bytearray | list[int]) -> list[int]:
    buf = bytes(input_bytes)
    length = len(buf)
    s0, s1, s2, s3 = HASH_IV
    s0 = (s0 ^ length) & MAX_32BIT
    s1 = (s1 ^ ((length << 8) & MAX_32BIT)) & MAX_32BIT
    s2 = (s2 ^ ((length << 16) & MAX_32BIT)) & MAX_32BIT
    s3 = (s3 ^ ((length << 24) & MAX_32BIT)) & MAX_32BIT

    for i in range(length // 8):
        v0, v1 = struct.unpack_from("<II", buf, i * 8)
        s0 = _rotate_left(((s0 + v0) & MAX_32BIT) ^ s2, 7)
        s1 = _rotate_left(((v0 ^ s1) + s3) & MAX_32BIT, 11)
        s2 = _rotate_left(((s2 + v1) & MAX_32BIT) ^ s0, 13)
        s3 = _rotate_left(((s3 ^ v1) + s1) & MAX_32BIT, 17)

    t0 = (s0 ^ length) & MAX_32BIT
    t1 = (s1 ^ t0) & MAX_32BIT
    t2 = (s2 + t1) & MAX_32BIT
    t3 = (s3 ^ t2) & MAX_32BIT

    rot_t0 = _rotate_left(t0, 9)
    rot_t1 = _rotate_left(t1, 13)
    rot_t2 = _rotate_left(t2, 17)
    rot_t3 = _rotate_left(t3, 19)

    s0 = (rot_t0 + rot_t2) & MAX_32BIT
    s1 = (rot_t1 ^ rot_t3) & MAX_32BIT
    s2 = (rot_t2 + s0) & MAX_32BIT
    s3 = (rot_t3 ^ s1) & MAX_32BIT

    return list(struct.pack("<4I", s0, s1, s2, s3))


_CRC32_POLY = 0xEDB88320
_CRC32_TABLE: tuple[int, ...] | None = None


def _ensure_crc32_table() -> tuple[int, ...]:
    global _CRC32_TABLE
    if _CRC32_TABLE is not None:
        return _CRC32_TABLE
    table: list[int] = []
    for d in range(256):
        r = d
        for _ in range(8):
            r = ((r >> 1) ^ _CRC32_POLY) if (r & 1) else (r >> 1)
        table.append(r & MAX_32BIT)
    _CRC32_TABLE = tuple(table)
    return _CRC32_TABLE


def crc32_js_int(data: str) -> int:
    table = _ensure_crc32_table()
    c = 0xFFFFFFFF
    for ch in data:
        b = ord(ch) & 0xFF
        c = (table[(c & 0xFF) ^ b] ^ (c >> 8)) & MAX_32BIT
    u = ((0xFFFFFFFF ^ c) ^ _CRC32_POLY) & MAX_32BIT
    return u - 0x100000000 if u > 0x7FFFFFFF else u


def rc4_encrypt(key: str | bytes, data: str | bytes) -> bytes:
    key_buf = key.encode("utf-8") if isinstance(key, str) else key
    data_buf = data.encode("utf-8") if isinstance(data, str) else data
    s = list(range(256))
    j = 0
    klen = len(key_buf)
    for i in range(256):
        j = (j + s[i] + key_buf[i % klen]) & 0xFF
        s[i], s[j] = s[j], s[i]
    out = bytearray(len(data_buf))
    i2 = 0
    j2 = 0
    for k, b in enumerate(data_buf):
        i2 = (i2 + 1) & 0xFF
        j2 = (j2 + s[i2]) & 0xFF
        s[i2], s[j2] = s[j2], s[i2]
        out[k] = b ^ s[(s[i2] + s[j2]) & 0xFF]
    return bytes(out)


def xor_transform(source: bytes | bytearray | list[int]) -> bytes:
    key_len = len(_HEX_KEY_BYTES)
    out = bytearray(len(source))
    for i, b in enumerate(source):
        out[i] = ((b ^ _HEX_KEY_BYTES[i]) & 0xFF) if i < key_len else (b & 0xFF)
    return bytes(out)


def build_payload_array(
    hex_parameter: str,
    md5_path_hex: str,
    a1_value: str,
    content_string: str,
    timestamp: float | None = None,
    *,
    seed: int | None = None,
    time_offset: int | None = None,
    sequence_value: int | None = None,
    window_props_length: int | None = None,
) -> list[int]:
    payload: list[int] = []
    # [0-3] version
    payload.extend(VERSION_BYTES)
    # [4-7] random seed
    if seed is None:
        seed = int.from_bytes(os.urandom(4), "little")
    seed_bytes = struct.pack("<I", seed & MAX_32BIT)
    payload.extend(seed_bytes)
    seed_byte0 = seed_bytes[0]
    # [8-15] timestamp ms (raw LE int64)
    ts = time.time() if timestamp is None else float(timestamp)
    ts_ms = math.floor(ts * 1000)
    ts_bytes = struct.pack("<Q", ts_ms)
    payload.extend(ts_bytes)
    # [16-23] page load timestamp
    if time_offset is None:
        time_offset = random.randint(10, 50)
    page_load_ts = math.floor((ts - time_offset) * 1000)
    payload.extend(struct.pack("<Q", page_load_ts))
    # [24-27] sequence counter
    if sequence_value is None:
        sequence_value = random.randint(15, 50)
    payload.extend(struct.pack("<I", sequence_value & MAX_32BIT))
    # [28-31] window props length
    if window_props_length is None:
        window_props_length = random.randint(1000, 1200)
    payload.extend(struct.pack("<I", window_props_length & MAX_32BIT))
    # [32-35] content string UTF-8 byte length
    payload.extend(struct.pack("<I", len(content_string.encode("utf-8")) & MAX_32BIT))
    # [36-43] MD5 XOR segment
    md5_bytes = bytes.fromhex(hex_parameter)
    for i in range(8):
        payload.append(md5_bytes[i] ^ seed_byte0)
    # [44] + [45-96] a1 marker + 52-byte padded/truncated a1
    payload.append(52)
    a1_bytes = a1_value.encode("utf-8")[:52].ljust(52, b"\x00")
    payload.extend(a1_bytes)
    # [97] + [98-107] source marker + 10-byte APP_ID
    payload.append(10)
    source_bytes = APP_ID.encode("utf-8")[:10].ljust(10, b"\x00")
    payload.extend(source_bytes)
    # [108-123] Part 11: environment detection (16 bytes)
    payload.append(1)
    payload.append(seed_byte0 ^ ENV_TABLE[0])
    for i in range(1, 15):
        payload.append(ENV_TABLE[i] ^ ENV_CHECKS_DEFAULT[i])
    # [124-143] A3 hash segment (20 bytes)
    md5_path_bytes = bytes.fromhex(md5_path_hex)
    hash_output = custom_hash_v2(ts_bytes + md5_path_bytes)
    payload.extend(A3_PREFIX)
    for b in hash_output:
        payload.append(b ^ seed_byte0)
    return payload


def _weighted_choice(options: tuple[Any, ...], weights: tuple[float, ...], rng: random.Random) -> Any:
    total = sum(weights)
    r = rng.random() * total
    for option, weight in zip(options, weights):
        r -= weight
        if r <= 0:
            return option
    return options[-1]


def generate_fingerprint(
    cookies: dict[str, str],
    user_agent: str = USER_AGENT,
    sign_location: str = "https://www.xiaohongshu.com/explore",
    *,
    rng: random.Random | None = None,
    now_ms: int | None = None,
) -> dict[str, Any]:
    r = rng or random
    cookie_string = "; ".join(f"{k}={v}" for k, v in cookies.items())
    gpu_entry = GPU_VENDORS[math.floor(r.random() * len(GPU_VENDORS))]
    vendor, renderer = gpu_entry.split("|", 1)
    screen_res = _weighted_choice(SCREEN_RESOLUTIONS, SCREEN_RESOLUTION_WEIGHTS, r)
    width_str, height_str = screen_res.split(";", 1)
    width, height = int(width_str), int(height_str)
    avail_width = (
        width - _weighted_choice((0, 30, 60, 80), (0.1, 0.4, 0.3, 0.2), r)
        if r.random() > 0.5
        else width
    )
    avail_height = (
        height
        if r.random() > 0.5
        else height - _weighted_choice((30, 60, 80, 100), (0.2, 0.5, 0.2, 0.1), r)
    )
    color_depth = _weighted_choice((16, 24, 30, 32), (0.05, 0.6, 0.05, 0.3), r)
    device_memory = _weighted_choice((1, 2, 4, 8, 12, 16), (0.1, 0.25, 0.4, 0.2, 0.03, 0.01), r)
    cores = _weighted_choice((2, 4, 6, 8, 12, 16, 24, 32), (0.1, 0.4, 0.2, 0.15, 0.08, 0.04, 0.02, 0.01), r)
    webgl_hash = hashlib.md5(r.randbytes(32) if hasattr(r, "randbytes") else os.urandom(32)).hexdigest()
    x53_hash = hashlib.md5(r.randbytes(32) if hasattr(r, "randbytes") else os.urandom(32)).hexdigest()
    is_incognito = "true" if r.random() > 0.95 else "false"
    x78y = r.randint(2350, 2450)
    ts_now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    return {
        "x1": user_agent,
        "x2": "false",
        "x3": "zh-CN",
        "x4": str(color_depth),
        "x5": str(device_memory),
        "x6": "24",
        "x7": f"{vendor},{renderer}",
        "x8": str(cores),
        "x9": f"{width};{height}",
        "x10": f"{avail_width};{avail_height}",
        "x11": "-480",
        "x12": "Asia/Shanghai",
        "x13": is_incognito,
        "x14": is_incognito,
        "x15": is_incognito,
        "x16": "false",
        "x17": "false",
        "x18": "un",
        "x19": "Win32",
        "x20": "",
        "x21": BROWSER_PLUGINS,
        "x22": webgl_hash,
        "x23": "false",
        "x24": "false",
        "x25": "false",
        "x26": "false",
        "x27": "false",
        "x28": "0,false,false",
        "x29": "4,7,8",
        "x30": "swf object not loaded",
        "x33": "0",
        "x34": "0",
        "x35": "0",
        "x36": str(r.randint(1, 20)),
        "x37": "0|0|0|0|0|0|0|0|0|1|0|0|0|0|0|0|0|0|1|0|0|0|0|0",
        "x38": "0|0|1|0|1|0|0|0|0|0|1|0|1|0|1|0|0|0|0|0|0|0|0|0|0|0|0|0|0|0|0|0|0|0|0|0|0|0|0",
        "x39": 0,
        "x40": "0",
        "x41": "0",
        "x42": "3.4.4",
        "x43": "742cc32c",
        "x44": str(ts_now_ms),
        "x45": "__SEC_CAV__1-1-1-1-1|__SEC_WSA__|",
        "x46": "false",
        "x47": "1|0|0|0|0|0",
        "x48": "",
        "x49": "{list:[],type:}",
        "x50": "",
        "x51": "",
        "x52": "",
        "x55": "380,380,360,400,380,400,420,380,400,400,360,360,440,420",
        "x56": f"{vendor}|{renderer}|{webgl_hash}|35",
        "x57": cookie_string,
        "x58": "180",
        "x59": "2",
        "x60": "63",
        "x61": "1291",
        "x62": "2047",
        "x63": "0",
        "x64": "0",
        "x65": "0",
        "x66": {
            "referer": "",
            "location": sign_location,
            "frame": 0,
        },
        "x67": "1|0",
        "x68": "0",
        "x69": "326|1292|30",
        "x70": ["location"],
        "x71": "true",
        "x72": "complete",
        "x73": "1191",
        "x74": "0|0|0",
        "x75": "Google Inc.",
        "x76": "true",
        "x77": "1|1|1|1|1|1|1|1|1|1",
        "x78": {
            "x": 0,
            "y": x78y,
            "left": 0,
            "right": 290.828125,
            "bottom": x78y + 18,
            "height": 18,
            "top": x78y,
            "width": 290.828125,
            "font": FINGERPRINT_FONTS,
        },
        "x82": "_0x17a2|_0x1954",
        "x31": "124.04347527516074",
        "x79": "144|599565058866",
        "x53": x53_hash,
        "x54": "10311144241322244122",
        "x80": "1|[object FileSystemDirectoryHandle]",
    }


_B1_KEYS = (
    "x33", "x34", "x35", "x36", "x37", "x38", "x39",
    "x42", "x43", "x44", "x45", "x46", "x48", "x49",
    "x50", "x51", "x52", "x82",
)


def generate_b1(fp: dict[str, Any]) -> str:
    b1_fields = {k: fp[k] for k in _B1_KEYS}
    b1_json = _json_compact(b1_fields)
    ciphertext = rc4_encrypt(B1_SECRET_KEY, b1_json)
    # Match JS encodeURIComponent(ciphertext.toString("latin1")):
    # Latin-1 code points >= 0x80 are UTF-8 encoded before percent-escaping.
    latin1 = ciphertext.decode("latin1")
    encoded = quote(latin1, safe="!'()*~._-")
    out = bytearray()
    for part in encoded.split("%")[1:]:
        out.append(int(part[:2], 16))
        for ch in part[2:]:
            out.append(ord(ch))
    return custom_base64_encode(out)


def generate_b3_trace_id(rng: random.Random | None = None) -> str:
    r = rng or random
    return "".join(HEX_CHARS[math.floor(r.random() * 16)] for _ in range(16))


def generate_xray_trace_id(timestamp_ms: int | None = None, rng: random.Random | None = None) -> str:
    r = rng or random
    ts = int(time.time() * 1000) if timestamp_ms is None else int(timestamp_ms)
    seq = math.floor(r.random() * 8388607)
    part1 = f"{((ts << 23) | seq):016x}"
    part2 = "".join(HEX_CHARS[math.floor(r.random() * 16)] for _ in range(16))
    return part1 + part2


def extract_uri(url: str) -> str:
    parsed = urlsplit(url)
    if parsed.scheme and parsed.netloc:
        return parsed.path or "/"
    return url.split("?", 1)[0]


def encode_query_value(value: str) -> str:
    return quote(value, safe=",")


def build_get_uri(uri: str, params: dict[str, Any] | None = None) -> str:
    if not params:
        return uri
    parts: list[str] = []
    for key, value in params.items():
        if isinstance(value, (list, tuple)):
            str_val = ",".join(str(item) for item in value)
        elif isinstance(value, bool):
            str_val = "true" if value else "false"
        elif value is None:
            str_val = ""
        else:
            str_val = str(value)
        parts.append(f"{key}={encode_query_value(str_val)}")
    return f"{uri}?{'&'.join(parts)}"


def build_content_string(method: str, uri: str, payload: Any = None) -> str:
    if method == "POST":
        if not payload:
            return uri
        return uri + _json_compact(payload)
    return uri


def build_xyw_signature(content_string: str, a1: str, ts_ms: int) -> str:
    x1 = hashlib.md5(f"url={content_string}".encode("utf-8")).hexdigest()
    message = f"x1={x1};x2={XYW_ENV_FLAGS};x3={a1};x4={ts_ms};"
    plaintext = base64.b64encode(message.encode("utf-8"))
    payload_hex = aes128_cbc_encrypt_pkcs7(plaintext, XYW_AES_KEY, XYW_AES_IV).hex()
    envelope = _json_compact({
        "signSvn": "56",
        "signType": "x2",
        "appId": APP_ID,
        "signVersion": "1",
        "payload": payload_hex,
    })
    return XYW_PREFIX + base64.b64encode(envelope.encode("utf-8")).decode("ascii")


def sign_main_api(
    method: str,
    uri: str,
    cookies: dict[str, str],
    params: dict[str, Any] | None = None,
    payload: Any = None,
    timestamp: float | None = None,
    sign_location: str = "https://www.xiaohongshu.com/explore",
    sign_format: str = "xys",
    *,
    _deterministic: dict[str, Any] | None = None,
) -> dict[str, str]:
    a1 = cookies.get("a1", "")
    if not a1:
        raise ValueError("Missing 'a1' in cookies")

    ts = time.time() if timestamp is None else float(timestamp)
    ts_ms = math.floor(ts * 1000)

    uri_path = extract_uri(uri)
    full_uri = build_get_uri(uri_path, params) if method == "GET" else uri_path
    content_string = build_content_string(method, full_uri, payload)
    d_value = hashlib.md5(content_string.encode("utf-8")).hexdigest()

    det = _deterministic or {}
    if sign_format == "xyw":
        xs = build_xyw_signature(content_string, a1, ts_ms)
    else:
        md5_path_hex = (
            d_value
            if method == "GET"
            else hashlib.md5(uri_path.encode("utf-8")).hexdigest()
        )
        payload_array = build_payload_array(
            d_value,
            md5_path_hex,
            a1,
            content_string,
            ts,
            seed=det.get("seed"),
            time_offset=det.get("time_offset"),
            sequence_value=det.get("sequence_value"),
            window_props_length=det.get("window_props_length"),
        )
        xor_result = xor_transform(payload_array)
        x3_sig = x3_base64_encode(xor_result[:PAYLOAD_LENGTH])
        sig_data = {
            "x0": SDK_VERSION,
            "x1": APP_ID,
            "x2": PLATFORM_NAME,
            "x3": X3_PREFIX + x3_sig,
            "x4": "object",
        }
        xs = XYS_PREFIX + custom_base64_encode(_json_compact(sig_data))

    fp = det.get("fingerprint") or generate_fingerprint(cookies, USER_AGENT, sign_location)
    b1 = generate_b1(fp)
    x9 = crc32_js_int(b1)
    xs_common_struct = {
        "s0": 5,
        "s1": "",
        "x0": "1",
        "x1": SDK_VERSION,
        "x2": PLATFORM_NAME,
        "x3": APP_ID,
        "x4": "4.86.0",
        "x5": a1,
        "x6": "",
        "x7": "",
        "x8": b1,
        "x9": x9,
        "x10": 0,
        "x11": "normal",
    }
    xs_common = custom_base64_encode(_json_compact(xs_common_struct))

    return {
        "x-s": xs,
        "x-s-common": xs_common,
        "x-t": str(ts_ms),
        "x-b3-traceid": det.get("b3_trace_id") or generate_b3_trace_id(),
        "x-xray-traceid": det.get("xray_trace_id") or generate_xray_trace_id(ts_ms),
    }


# ---------------------------------------------------------------------------
# Cookie & URL helpers (matches cli.js, cookies.js, url.js)
# ---------------------------------------------------------------------------

def parse_cookie_string(cookie_string: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for pair in str(cookie_string or "").split(";"):
        if "=" not in pair:
            continue
        name, value = pair.split("=", 1)
        name = name.strip()
        value = value.strip()
        if name:
            result[name] = value
    return result


def cookies_to_string(cookies: dict[str, str]) -> str:
    return "; ".join(f"{k}={v}" for k, v in cookies.items() if k and v is not None)


def load_saved_cookie_file(file_path: str | Path) -> dict[str, str]:
    path = Path(file_path)
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        raise ValueError(f"Cookie file is empty: {path}")
    if not raw.startswith("{"):
        return parse_cookie_string(raw)
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError(f"Cookie file must be a JSON object: {path}")
    if isinstance(parsed.get("cookieString"), str):
        return parse_cookie_string(parsed["cookieString"])
    if isinstance(parsed.get("cookies"), dict):
        return {str(k): str(v) for k, v in parsed["cookies"].items() if k and v is not None}
    return {str(k): str(v) for k, v in parsed.items() if k and isinstance(v, (str, int, float))}


def build_web_url(note_id: str, xsec_token: str | None, source: str = "pc_feed") -> str:
    base = f"https://www.xiaohongshu.com/explore/{note_id}"
    if not xsec_token:
        return base
    return f"{base}?{urlencode({'xsec_token': xsec_token, 'xsec_source': source})}"


def enrich_with_web_url(obj: Any, source: str = "pc_feed") -> Any:
    def _walk(value: Any) -> None:
        if isinstance(value, list):
            for item in value:
                _walk(item)
            return
        if not isinstance(value, dict):
            return
        note_id = value.get("note_id") or value.get("id")
        token = value.get("xsec_token")
        if isinstance(note_id, str) and isinstance(token, str) and token and not value.get("webUrl"):
            value["webUrl"] = build_web_url(note_id, token, source)
        for child in value.values():
            _walk(child)

    _walk(obj)
    return obj


_NOTE_HOSTS = {"xiaohongshu.com", "www.xiaohongshu.com", "rednote.com", "www.rednote.com"}


def parse_note_url(url: str) -> dict[str, str | None]:
    note_id = url
    xsec_token: str | None = None
    xsec_source = "pc_feed"
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme in {"http", "https"} and host in _NOTE_HOSTS:
        parts = [p for p in parsed.path.split("/") if p]
        if parts:
            note_id = parts[-1]
        qs = parse_qs(parsed.query, keep_blank_values=True)
        if "xsec_token" in qs and qs["xsec_token"]:
            xsec_token = qs["xsec_token"][0] or None
        if "xsec_source" in qs and qs["xsec_source"] and qs["xsec_source"][0]:
            xsec_source = qs["xsec_source"][0]
    return {"noteId": note_id, "xsecToken": xsec_token, "xsecSource": xsec_source}


def parse_user_profile_arg(user_arg: str, opts: dict[str, Any] | None = None) -> dict[str, str | None]:
    opts = opts or {}
    user_id = str(user_arg)
    xsec_token = opts.get("xsecToken")
    xsec_source = opts.get("xsecSource")
    parsed = urlsplit(user_id)
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        parts = [p for p in parsed.path.split("/") if p]
        if "profile" in parts:
            idx = parts.index("profile")
            if idx + 1 < len(parts):
                user_id = parts[idx + 1]
        elif parts:
            user_id = parts[-1]
        qs = parse_qs(parsed.query, keep_blank_values=True)
        if qs.get("xsec_token") and qs["xsec_token"][0]:
            xsec_token = qs["xsec_token"][0]
        if qs.get("xsec_source") and qs["xsec_source"][0]:
            xsec_source = qs["xsec_source"][0]
    if re.fullmatch(r"\d+", user_id) and len(user_id) != 24:
        raise ValueError(
            f'"{user_id}" looks like a 小红书号 (Red ID), not a user ID. '
            "Use the 24-character ID from the profile URL (/user/profile/<id>), or pass the full profile URL."
        )
    if xsec_token and not xsec_source:
        xsec_source = "pc_search"
    return {"userId": user_id, "xsecToken": xsec_token, "xsecSource": xsec_source}


# ---------------------------------------------------------------------------
# Errors & HTTP transport
# ---------------------------------------------------------------------------

class XhsApiError(Exception):
    def __init__(
        self,
        message: str,
        code: Any = None,
        response: Any = None,
        status: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.response = response
        self.status = status


class NeedVerifyError(XhsApiError):
    def __init__(self, verify_type: str, verify_uuid: str, status: int = 461) -> None:
        super().__init__(f"Captcha required: type={verify_type}, uuid={verify_uuid}", status=status)
        self.verify_type = verify_type
        self.verify_uuid = verify_uuid


@dataclass
class HttpResponse:
    status: int
    headers: dict[str, str]
    body: bytes

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")

    def get_header(self, name: str, default: str | None = None) -> str | None:
        lower = name.lower()
        for k, v in self.headers.items():
            if k.lower() == lower:
                return v
        return default


def _decode_body(raw: bytes, content_encoding: str | None) -> bytes:
    enc = (content_encoding or "").strip().lower()
    if not raw or not enc or enc == "identity":
        return raw
    if "gzip" in enc:
        try:
            return gzip.decompress(raw)
        except OSError:
            return raw
    if "deflate" in enc:
        try:
            return zlib.decompress(raw)
        except zlib.error:
            try:
                return zlib.decompress(raw, -zlib.MAX_WBITS)
            except zlib.error:
                return raw
    return raw


def _is_transient_exception(exc: BaseException) -> bool:
    if isinstance(exc, (TimeoutError, socket.timeout, ConnectionError, http.client.HTTPException)):
        return True
    if isinstance(exc, urllib.error.URLError):
        return True
    if isinstance(exc, OSError):
        return True
    detail = f"{type(exc).__name__} {exc}"
    return bool(re.search(r"ECONNRESET|ETIMEDOUT|EAI_AGAIN|ECONNREFUSED|timed out|socket", detail, re.I))


class _KeepAliveHttpsTransport:
    """Thread-safe persistent HTTPS transport with automatic proxy fallback."""

    def __init__(self, ssl_context: ssl.SSLContext | None = None) -> None:
        self._ssl_context = ssl_context or ssl.create_default_context()
        self._local = threading.local()

    def _get_pool(self) -> dict[tuple[str, int], http.client.HTTPSConnection]:
        pool = getattr(self._local, "conns", None)
        if pool is None:
            pool = {}
            self._local.conns = pool
        return pool

    def _close_host(self, key: tuple[str, int]) -> None:
        pool = self._get_pool()
        conn = pool.pop(key, None)
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    def close_thread(self) -> None:
        pool = getattr(self._local, "conns", None)
        if not pool:
            return
        for conn in list(pool.values()):
            try:
                conn.close()
            except Exception:
                pass
        pool.clear()

    def _send_via_urllib(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None,
        timeout: float,
    ) -> HttpResponse:
        req_headers = {"Accept-Encoding": "gzip, deflate", **headers}
        req = urllib.request.Request(url, data=body, headers=req_headers, method=method)
        opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=self._ssl_context))
        try:
            with opener.open(req, timeout=timeout) as resp:
                raw = resp.read()
                resp_headers = {k: v for k, v in resp.headers.items()}
                return HttpResponse(
                    status=int(resp.status),
                    headers=resp_headers,
                    body=_decode_body(raw, resp.headers.get("Content-Encoding")),
                )
        except urllib.error.HTTPError as err:
            raw = err.read() if err.fp else b""
            resp_headers = {k: v for k, v in err.headers.items()} if err.headers else {}
            return HttpResponse(
                status=int(err.code),
                headers=resp_headers,
                body=_decode_body(raw, resp_headers.get("Content-Encoding")),
            )

    def send(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None = None,
        timeout: float = 12.0,
    ) -> HttpResponse:
        parsed = urlsplit(url)
        if parsed.scheme != "https" or urllib.request.getproxies():
            return self._send_via_urllib(method, url, headers, body, timeout)

        host = parsed.hostname or ""
        port = parsed.port or 443
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"
        key = (host, port)
        req_headers = {"Accept-Encoding": "gzip, deflate", "Connection": "keep-alive", **headers}

        # Allow one immediate reconnect if a pooled keep-alive socket was closed by server.
        for conn_try in range(2):
            pool = self._get_pool()
            conn = pool.get(key)
            reused = conn is not None
            if conn is None:
                conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=self._ssl_context)
                pool[key] = conn
            else:
                conn.timeout = timeout
                if conn.sock is not None:
                    try:
                        conn.sock.settimeout(timeout)
                    except OSError:
                        pass
            try:
                conn.request(method, path, body=body, headers=req_headers)
                resp = conn.getresponse()
                raw = resp.read()
                resp_headers = {k: v for k, v in resp.getheaders()}
                if (resp.getheader("Connection") or "").lower() == "close":
                    self._close_host(key)
                return HttpResponse(
                    status=int(resp.status),
                    headers=resp_headers,
                    body=_decode_body(raw, resp.getheader("Content-Encoding")),
                )
            except (http.client.RemoteDisconnected, http.client.CannotSendRequest, http.client.BadStatusLine, BrokenPipeError, ConnectionResetError):
                self._close_host(key)
                if reused and conn_try == 0:
                    continue
                raise
            except Exception:
                self._close_host(key)
                raise
        raise ConnectionError("HTTPS keep-alive request failed")


# ---------------------------------------------------------------------------
# XhsClient (matches @lucasygu/redbook/dist/lib/client.js read methods)
# ---------------------------------------------------------------------------

_INITIAL_STATE_RE = re.compile(r"window\.__INITIAL_STATE__\s*=\s*(\{[\s\S]*?\})\s*;?</script>")
_JS_STATE_SANITIZE_RE = re.compile(
    r'"(?:\\.|[^"\\])*"|new\s+(?:Set|Map)\(\s*(?:\[\s*\])?\s*\)|\bundefined\b'
)


def _sanitize_initial_state(raw_js: str) -> str:
    def _repl(match: re.Match[str]) -> str:
        val = match.group(0)
        if val.startswith('"'):
            return val
        if val == "undefined":
            return "null"
        return "[]"

    return _JS_STATE_SANITIZE_RE.sub(_repl, raw_js)


class XhsClient:
    def __init__(
        self,
        cookies: dict[str, str],
        platform: dict[str, str] | None = None,
        *,
        timeout: float = 12.0,
        max_retries: int = 2,
        transport: Callable[..., HttpResponse] | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        self.cookies = dict(cookies)
        self.platform = dict(platform or PLATFORMS["xhs"])
        self.timeout = float(timeout)
        self.max_retries = int(max_retries)
        self._sleep = sleep_fn
        self._owned_transport = None if transport is not None else _KeepAliveHttpsTransport(ssl_context=ssl_context)
        self._transport = transport if transport is not None else self._owned_transport.send
        self._lock = threading.Lock()
        self._sign_format_cache: dict[str, str] = {}
        self._user_notes_endpoint: str | None = None

    @property
    def platform_id(self) -> str:
        return self.platform["id"]

    @property
    def platform_label(self) -> str:
        return "RedNote (global)" if self.platform_id == "rednote" else "Xiaohongshu"

    def base_headers(self) -> dict[str, str]:
        return {
            "user-agent": USER_AGENT,
            "content-type": "application/json",
            "cookie": cookies_to_string(self.cookies),
            "origin": self.platform["homeUrl"],
            "referer": f"{self.platform['homeUrl']}/",
        }

    def _fetch_read(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
    ) -> HttpResponse:
        req_timeout = self.timeout if timeout is None else float(timeout)
        retries = self.max_retries if max_retries is None else int(max_retries)
        attempt = 0
        while True:
            retry_delay = 0.25 if attempt == 0 else 0.6
            try:
                resp = self._transport(method, url, headers, body, req_timeout)
                if attempt >= retries or resp.status not in {429, 502, 503, 504}:
                    return resp
                if resp.status == 429:
                    retry_delay = 0.8 * (attempt + 1)
            except Exception as exc:
                if attempt >= retries or not _is_transient_exception(exc):
                    raise
            attempt += 1
            self._sleep(retry_delay)

    def handle_response(self, resp: HttpResponse) -> Any:
        if resp.status in {461, 471}:
            raise NeedVerifyError(
                resp.get_header("verifytype") or "unknown",
                resp.get_header("verifyuuid") or "unknown",
                status=resp.status,
            )
        text = resp.text()
        if not text:
            return None
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise XhsApiError(
                f"Non-JSON response: {text[:200]}",
                code=resp.status,
                response=text,
                status=resp.status,
            ) from exc
        if not isinstance(data, dict):
            return data
        if data.get("success"):
            return data["data"] if "data" in data and data["data"] is not None else data["success"]

        code = data.get("code")
        if resp.status == 406:
            raise XhsApiError(
                "Request signature rejected (HTTP 406) — XHS may have changed its web signing.",
                code=code,
                response=data,
                status=resp.status,
            )
        if code == -104:
            msg = f": {data['msg']}" if isinstance(data.get("msg"), str) and data.get("msg") else ""
            raise XhsApiError(
                f"No API permission for this account (-104{msg}).",
                code=code,
                response=data,
                status=resp.status,
            )
        if code == 300012:
            raise XhsApiError("IP blocked by XHS", code=code, response=data, status=resp.status)
        if code == 300015:
            raise XhsApiError("Signature verification failed", code=code, response=data, status=resp.status)
        if code == -100:
            raise XhsApiError("Session expired — please re-login", code=code, response=data, status=resp.status)
        if code == -101:
            raise XhsApiError(
                "Missing or incomplete login cookies — the 'web_session' cookie may not have been extracted.",
                code=code,
                response=data,
                status=resp.status,
            )
        raise XhsApiError(
            f"API error: {json.dumps(data, ensure_ascii=False)[:300]}",
            code=code,
            response=data,
            status=resp.status,
        )

    def main_api_get(self, uri: str, params: dict[str, Any] | None = None, *, timeout: float | None = None) -> Any:
        full_uri = build_get_uri(uri, params)
        url = f"{self.platform['edithHost']}{full_uri}"

        def _send(sign_format: str) -> HttpResponse:
            sign_headers = sign_main_api(
                "GET",
                uri,
                self.cookies,
                params=params,
                sign_location=self.platform["signLocation"],
                sign_format=sign_format,
            )
            return self._fetch_read("GET", url, {**self.base_headers(), **sign_headers}, None, timeout=timeout)

        with self._lock:
            preferred = self._sign_format_cache.get(uri, "xys")
        fallback = "xyw" if preferred == "xys" else "xys"

        resp = _send(preferred)
        if resp.status == 406:
            resp = _send(fallback)
            if resp.ok:
                with self._lock:
                    self._sign_format_cache[uri] = fallback
        elif resp.ok:
            with self._lock:
                self._sign_format_cache[uri] = preferred
        return self.handle_response(resp)

    def main_api_post(
        self,
        uri: str,
        data: dict[str, Any],
        *,
        read_only: bool = False,
        timeout: float | None = None,
    ) -> Any:
        sign_headers = sign_main_api(
            "POST",
            uri,
            self.cookies,
            payload=data,
            sign_location=self.platform["signLocation"],
        )
        url = f"{self.platform['edithHost']}{uri}"
        body = _json_compact(data).encode("utf-8")
        headers = {**self.base_headers(), **sign_headers}
        if read_only:
            resp = self._fetch_read("POST", url, headers, body, timeout=timeout)
        else:
            resp = self._transport("POST", url, headers, body, self.timeout if timeout is None else float(timeout))
        return self.handle_response(resp)

    # ── Reading endpoints ────────────────────────────────────────────────

    def get_self_info(self) -> Any:
        return self.main_api_get("/api/sns/web/v2/user/me")

    def get_user_info(self, user_id: str, options: dict[str, Any] | None = None) -> Any:
        opts = options or {}
        return self.main_api_get(
            "/api/sns/web/v1/user/otherinfo",
            {
                "target_user_id": user_id,
                "xsec_token": opts.get("xsecToken") or "",
                "xsec_source": opts.get("xsecSource") or "",
            },
        )

    def get_user_notes(self, user_id: str, cursor: str = "", options: dict[str, Any] | None = None) -> Any:
        opts = options or {}
        params = {
            "num": 30,
            "cursor": cursor,
            "user_id": user_id,
            "image_formats": "jpg,webp,avif",
            "xsec_token": opts.get("xsecToken") or "",
            "xsec_source": opts.get("xsecSource") or "",
        }
        with self._lock:
            cached_ep = self._user_notes_endpoint
        if cached_ep:
            endpoints = [cached_ep]
        elif self.platform_id == "rednote":
            endpoints = ["/api/sns/web/v1/user_posted"]
        else:
            endpoints = ["/api/sns/web/v2/user_posted", "/api/sns/web/v1/user_posted"]

        for idx, endpoint in enumerate(endpoints):
            try:
                res = self.main_api_get(endpoint, params)
                with self._lock:
                    self._user_notes_endpoint = endpoint
                return res
            except Exception as err:
                is_auth = isinstance(err, NeedVerifyError) or (
                    isinstance(err, XhsApiError)
                    and (err.code in {-100, -101, -104} or err.status in {401, 403})
                )
                can_fallback = idx < len(endpoints) - 1 and not is_auth
                if not can_fallback:
                    raise
        raise XhsApiError("No user-posted endpoint configured")

    def get_note_by_id(self, note_id: str, xsec_token: str = "", xsec_source: str = "pc_feed") -> Any:
        return self.main_api_post(
            "/api/sns/web/v1/feed",
            {
                "source_note_id": note_id,
                "image_formats": ["jpg", "webp", "avif"],
                "extra": {"need_body_topic": 1},
                "xsec_source": xsec_source or "pc_feed",
                "xsec_token": xsec_token or "",
            },
            read_only=True,
        )

    def read_page_state(self, path: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
        opts = options or {}
        base_url = urljoin(self.platform["homeUrl"] + "/", path.lstrip("/"))
        query_items: list[tuple[str, str]] = []
        if opts.get("xsecToken"):
            query_items.append(("xsec_token", str(opts["xsecToken"])))
        if opts.get("xsecSource"):
            query_items.append(("xsec_source", str(opts["xsecSource"])))
        url = f"{base_url}?{urlencode(query_items)}" if query_items else base_url
        resp = self._fetch_read(
            "GET",
            url,
            {
                "user-agent": USER_AGENT,
                "referer": f"{self.platform['homeUrl']}/",
                "cookie": cookies_to_string(self.cookies),
            },
        )
        html = resp.text()
        match = _INITIAL_STATE_RE.search(html)
        if not match:
            raise XhsApiError("Could not parse __INITIAL_STATE__ from HTML", status=resp.status)
        state_str = _sanitize_initial_state(match.group(1))
        parsed = json.loads(state_str)
        if not isinstance(parsed, dict):
            raise XhsApiError("Invalid __INITIAL_STATE__ object", status=resp.status)
        return parsed

    def get_user_from_html(self, user_id: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
        state = self.read_page_state(f"/user/profile/{quote(user_id, safe='')}", options)
        user = state.get("user")
        if not isinstance(user, dict):
            return {}
        if user.get("currentPageUserId") and user.get("currentPageUserId") != user_id:
            return {}
        page_data = user.get("userPageData")
        if isinstance(page_data, dict) and isinstance(page_data.get("basicInfo"), dict):
            return page_data["basicInfo"]
        return {}

    def get_note_from_html(self, note_id: str, xsec_token: str | None = None, xsec_source: str = "pc_feed") -> dict[str, Any]:
        state = self.read_page_state(
            f"/explore/{quote(note_id, safe='')}",
            {"xsecToken": xsec_token, "xsecSource": xsec_source},
        )
        note_section = state.get("note")
        detail_map = note_section.get("noteDetailMap") if isinstance(note_section, dict) else None
        if isinstance(detail_map, dict):
            entry = detail_map.get(note_id)
            if isinstance(entry, dict) and isinstance(entry.get("note"), dict):
                return entry["note"]
        raise XhsApiError("Note not found in HTML state")


# ---------------------------------------------------------------------------
# High-level read workflows (matches readNoteWithClient & readUserPostsWithClient)
# ---------------------------------------------------------------------------

def read_note_with_client(client: XhsClient, url: str, api_only: bool = True) -> dict[str, Any]:
    parsed = parse_note_url(url)
    note_id = parsed["noteId"] or ""
    xsec_token = parsed["xsecToken"]
    xsec_source = parsed["xsecSource"] or "pc_feed"

    result: Any = None
    if api_only or xsec_token:
        try:
            feed_result = client.get_note_by_id(note_id, xsec_token or "", xsec_source)
            candidates: list[Any] = []
            if isinstance(feed_result, dict) and isinstance(feed_result.get("items"), list):
                for item in feed_result["items"]:
                    if isinstance(item, dict):
                        candidates.append(item.get("note_card") or item.get("noteCard"))
            candidates.append(feed_result)
            for cand in candidates:
                if isinstance(cand, dict) and (cand.get("note_id") or cand.get("noteId") or cand.get("id")) == note_id:
                    result = cand
                    break
            if result is None:
                raise XhsApiError("No matching note in the detail response")
        except Exception as err:
            is_auth = isinstance(err, NeedVerifyError) or (
                isinstance(err, XhsApiError)
                and (err.code in {-100, -101, -104} or err.status in {401, 403})
            )
            if is_auth:
                raise
            try:
                result = client.get_note_from_html(note_id, xsec_token, xsec_source)
            except Exception:
                raise err
    else:
        result = client.get_note_from_html(note_id, xsec_token, xsec_source)

    if isinstance(result, dict) and xsec_token and not result.get("webUrl"):
        result["webUrl"] = build_web_url(note_id, xsec_token, "pc_share")
    return result


def read_user_posts_with_client(
    client: XhsClient,
    user_arg: str,
    opts: dict[str, Any] | None = None,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    opts = opts or {}
    started_at = time.monotonic()
    max_duration_ms = max(0, int(opts.get("maxDuration") or opts.get("maxDurationMs") or 0))
    delay_ms_raw = opts.get("delay") if opts.get("delay") is not None else opts.get("delayMs")
    delay_ms = max(0, int(3000 if delay_ms_raw is None else delay_ms_raw))

    user = parse_user_profile_arg(user_arg, opts)
    user_id = user["userId"] or ""

    raw_targets = opts.get("targetIds")
    if isinstance(raw_targets, (list, tuple, set)):
        target_ids = {str(x) for x in raw_targets if x}
    else:
        target_ids = {part for part in str(raw_targets or "").split(",") if part}
    filtered = bool(target_ids)

    raw_known = opts.get("knownIds")
    if isinstance(raw_known, (list, tuple, set)):
        known = {str(x) for x in raw_known if x}
    elif opts.get("knownPosts"):
        known = {str(x) for x in json.loads(Path(opts["knownPosts"]).read_text(encoding="utf-8")) if x}
    else:
        known = set()

    with_profile = opts.get("withProfile", True) is not False
    profile_box: dict[str, Any] = {"value": None, "err": None}
    profile_thread: threading.Thread | None = None

    if with_profile:
        def _fetch_profile() -> None:
            try:
                p: Any = None
                try:
                    p = client.get_user_info(user_id, user)
                except NeedVerifyError as err:
                    profile_box["err"] = err
                    return
                except Exception:
                    p = None
                basic = (p.get("basic_info") or p.get("basicInfo") or {}) if isinstance(p, dict) else {}
                if not isinstance(basic, dict):
                    basic = {}
                if not (basic.get("red_id") or basic.get("redId")):
                    try:
                        page_basic = client.get_user_from_html(user_id, user)
                        if isinstance(page_basic, dict):
                            merged_basic = {**basic, **page_basic}
                            merged_basic["red_id"] = page_basic.get("redId") or page_basic.get("red_id") or ""
                            p = {**(p if isinstance(p, dict) else {}), "basic_info": merged_basic}
                    except Exception:
                        pass
                profile_box["value"] = p
            except Exception as err:
                profile_box["err"] = err

        profile_thread = threading.Thread(target=_fetch_profile, name="redbook-native-profile", daemon=True)
        profile_thread.start()

    cursor = str(opts.get("cursor") or "")
    all_notes: list[dict[str, Any]] = []
    scanned = 0
    page = 1
    complete = True

    while True:
        try:
            res = client.get_user_notes(user_id, cursor, user)
        except Exception as err:
            if all_notes and not isinstance(err, NeedVerifyError):
                complete = False
                break
            raise
        notes = res.get("notes") if isinstance(res, dict) and isinstance(res.get("notes"), list) else []
        scanned += len(notes)
        enrich_with_web_url(notes, "pc_user")
        new_in_page = 0
        for note in notes:
            if not isinstance(note, dict):
                continue
            nid = str(note.get("note_id") or note.get("noteId") or "")
            if nid not in known:
                new_in_page += 1
                if not filtered:
                    all_notes.append(note)
                elif nid in target_ids:
                    target_ids.discard(nid)
                    all_notes.append(note)

        known_in_page = len(notes) - new_in_page
        known_stop = bool(
            known
            and notes
            and (new_in_page == 0 or (page >= 4 and known_in_page >= math.ceil(len(notes) * 0.8)))
        )
        next_cursor = str(res.get("cursor") or "") if isinstance(res, dict) else ""
        has_more = bool(res.get("has_more")) if isinstance(res, dict) else False

        if (
            not has_more
            or not next_cursor
            or next_cursor == cursor
            or not notes
            or known_stop
            or (filtered and not target_ids)
        ):
            break
        elapsed_ms = (time.monotonic() - started_at) * 1000.0
        if max_duration_ms > 0 and elapsed_ms + delay_ms >= max_duration_ms:
            complete = False
            break
        cursor = next_cursor
        page += 1
        if delay_ms > 0:
            sleep_fn(delay_ms / 1000.0)

    if profile_thread is not None:
        profile_thread.join(timeout=2.5)
        if profile_box["err"] is not None:
            raise profile_box["err"]

    return {
        "notes": all_notes,
        "total": len(all_notes),
        "profile": profile_box["value"],
        "scanned": scanned,
        "complete": complete,
    }


# ---------------------------------------------------------------------------
# Cached in-process backend (drop-in replacement for _RedbookReadDaemon)
# ---------------------------------------------------------------------------

def _error_envelope(exc: BaseException) -> dict[str, Any]:
    return {
        "ok": False,
        "error": str(exc),
        "code": getattr(exc, "code", None),
        "status": getattr(exc, "status", None),
        "verify": isinstance(exc, NeedVerifyError),
    }


class NativeRedbookBackend:
    """In-process drop-in replacement for the Node.js ``read-daemon``."""

    def __init__(self, *, client_factory: Callable[..., XhsClient] = XhsClient) -> None:
        self._lock = threading.Lock()
        self._clients: dict[tuple[str, str], XhsClient] = {}
        self._client_factory = client_factory

    def close(self) -> None:
        self.clear_cache()

    def clear_cache(self) -> None:
        with self._lock:
            self._clients.clear()

    def _get_client(self, platform_raw: str, cookies: dict[str, str]) -> XhsClient:
        cfg = resolve_platform(platform_raw)
        cookie_fp = hashlib.sha256(
            json.dumps(sorted(cookies.items()), separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        key = (cfg["id"], cookie_fp)
        with self._lock:
            client = self._clients.get(key)
            if client is None:
                if len(self._clients) >= 16:
                    oldest = next(iter(self._clients))
                    self._clients.pop(oldest, None)
                client = self._client_factory(cookies, cfg)
                self._clients[key] = client
            return client

    def _resolve_cookies(self, payload: dict[str, Any]) -> dict[str, str]:
        raw = payload.get("cookies")
        if isinstance(raw, dict) and raw:
            return {str(k): str(v) for k, v in raw.items() if k and v is not None}
        cookie_file = payload.get("cookieFile")
        if cookie_file:
            return load_saved_cookie_file(cookie_file)
        raise XhsApiError("Missing or incomplete login cookies — no 'a1' cookie provided.", code=-101)

    def read_note(self, payload: dict[str, Any], *, timeout: float = 35.0) -> dict[str, Any]:
        try:
            cookies = self._resolve_cookies(payload)
            if not cookies.get("a1") or not cookies.get("web_session"):
                raise XhsApiError("Missing or incomplete login cookies — missing a1 or web_session.", code=-101)
            client = self._get_client(str(payload.get("platform") or "xhs"), cookies)
            note = read_note_with_client(client, str(payload.get("url") or ""), payload.get("api", True) is not False)
            return {"ok": True, "note": note}
        except Exception as exc:
            return _error_envelope(exc)

    def user_posts(self, payload: dict[str, Any], *, timeout: float = 55.0) -> dict[str, Any]:
        try:
            cookies = self._resolve_cookies(payload)
            if not cookies.get("a1") or not cookies.get("web_session"):
                raise XhsApiError("Missing or incomplete login cookies — missing a1 or web_session.", code=-101)
            client = self._get_client(str(payload.get("platform") or "xhs"), cookies)
            data = read_user_posts_with_client(
                client,
                str(payload.get("url") or ""),
                {
                    "cursor": payload.get("cursor") or "",
                    "maxDurationMs": payload.get("maxDurationMs") or payload.get("maxDuration") or 0,
                    "delayMs": payload.get("delayMs") if payload.get("delayMs") is not None else payload.get("delay", 250),
                    "withProfile": payload.get("withProfile", True) is not False,
                    "targetIds": payload.get("targetIds"),
                    "knownIds": payload.get("knownIds"),
                    "xsecToken": payload.get("xsecToken"),
                    "xsecSource": payload.get("xsecSource"),
                },
            )
            return {"ok": True, "data": data}
        except Exception as exc:
            return _error_envelope(exc)


_DEFAULT_BACKEND = NativeRedbookBackend()


def get_default_backend() -> NativeRedbookBackend:
    return _DEFAULT_BACKEND
