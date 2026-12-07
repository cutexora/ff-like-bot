# Python - token.py - Token parsing, guest conversion, and per-server token storage engine.
from __future__ import annotations

import base64
import csv
import io
import json
import os
import random
import re
import time
import uuid
from pathlib import Path
from typing import Any

import requests
import urllib3
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

BASE_DIR = Path(__file__).resolve().parent.parent

VALID_SERVERS = ("IND", "BR", "US", "SAC", "NA", "BD")

SERVER_INFO = {
    "IND": {"name": "India", "flag": "🇮🇳", "host": "client.ind.freefiremobile.com"},
    "BR": {"name": "Brazil", "flag": "🇧🇷", "host": "client.us.freefiremobile.com"},
    "US": {"name": "United States", "flag": "🇺🇸", "host": "client.us.freefiremobile.com"},
    "SAC": {"name": "South America", "flag": "🌎", "host": "client.us.freefiremobile.com"},
    "NA": {"name": "North America", "flag": "🌎", "host": "client.us.freefiremobile.com"},
    "BD": {"name": "Bangladesh", "flag": "🇧🇩", "host": "clientbp.ppmainecoonghj.com"},
}

SERVER_COMMANDS = {code: f"/{code}" for code in VALID_SERVERS}

GUEST_TOKEN_URL = "https://100067.connect.garena.com/api/v2/oauth/guest/token:grant"
GUEST_TOKEN_URL_V1 = "https://100067.connect.garena.com/oauth/guest/token/grant"
MAJOR_LOGIN_URL = "https://loginbp.ppmainecoonghj.com/MajorLogin"
CLIENT_SECRET = "2ee44819e9b4598845141067b281621874d0d5d7af9d8f7e00c1e54715b7d1e3"
AES_KEY = b"Yg&tc%DEuh6%Zc^8"
AES_IV = b"6oyZDr22E3ychjM%"
MSDK_UA = "GarenaMSDK/4.0.42(NX809J ;Android 9;en;US;app 1.134.14 2024010012;)"
RELEASE_VERSION = "OB55"
CLIENT_VERSION = "2.133.21"


class TokenError(Exception):
    pass


def normalize_server(value: Any) -> str:
    raw = str(value or "").strip().upper()
    aliases = {
        "IN": "IND",
        "INDIA": "IND",
        "BRA": "BR",
        "BRAZIL": "BR",
        "USA": "US",
        "UNITED STATES": "US",
        "SOUTH AMERICA": "SAC",
        "NORTH AMERICA": "NA",
        "BANGLADESH": "BD",
    }
    raw = aliases.get(raw, raw)
    if raw not in VALID_SERVERS:
        raise TokenError(f"Unknown server: {value}")
    return raw


def detect_server_from_name(file_name: str | None) -> str | None:
    name = (file_name or "").lower()
    for code in ("sac", "ind", "br", "bd", "us", "na"):
        if (
            f"_{code}" in name
            or f"-{code}" in name
            or name.startswith(code)
            or f"{code}." in name
        ):
            return code.upper()
    return None


def server_display(code: str) -> str:
    code = normalize_server(code)
    info = SERVER_INFO[code]
    return f"{info['flag']} {code} - {info['name']}"


def _as_text(raw: Any) -> str:
    if isinstance(raw, (bytes, bytearray)):
        return bytes(raw).decode("utf-8-sig", errors="replace")
    return str(raw)


def _token_value(item: Any) -> str:
    if isinstance(item, str):
        return item.strip()
    if isinstance(item, dict):
        for key in ("token", "access_token", "accessToken", "jwt"):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def normalize_tokens(data: Any) -> list[dict[str, str]]:
    found: list[str] = []

    def add(item: Any) -> None:
        value = _token_value(item)
        if value:
            found.append(value)

    if isinstance(data, list):
        for item in data:
            add(item)
    elif isinstance(data, dict):
        handled = False
        for key in ("tokens", "token_list", "data"):
            value = data.get(key)
            if isinstance(value, list):
                for item in value:
                    add(item)
                handled = True
                break
        if not handled:
            add(data)
    else:
        add(data)

    unique: list[str] = []
    seen: set[str] = set()
    for value in found:
        if value not in seen:
            seen.add(value)
            unique.append(value)
    return [{"token": value} for value in unique]


def _guest_from_json(data: Any) -> tuple[str, str] | None:
    if isinstance(data, list):
        for item in data:
            guest = _guest_from_json(item)
            if guest:
                return guest
        return None
    if not isinstance(data, dict):
        return None

    nested = data.get("guest_account_info")
    if isinstance(nested, dict):
        data = nested

    uid_keys = (
        "guest_uid",
        "uid",
        "com.garena.msdk.guest_uid",
        "garena_uid",
    )
    pass_keys = (
        "guest_password",
        "password",
        "com.garena.msdk.guest_password",
        "garena_password",
    )
    uid = ""
    password = ""
    for key in uid_keys:
        value = data.get(key)
        if value is not None and str(value).strip():
            uid = str(value).strip()
            break
    for key in pass_keys:
        value = data.get(key)
        if value is not None and str(value).strip():
            password = str(value).strip()
            break
    if uid and password:
        return _validate_guest(uid, password)
    return None


def _split_guest_text_row(row: str) -> list[str]:
    text = row.strip().strip("{}").strip()
    if not text:
        return []
    return [part.strip().strip('"').strip("'") for part in re.split(r"[,;\s]+", text) if part.strip()]


def _guest_from_text(text: str) -> tuple[str, str] | None:
    rows: list[list[str]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("{") and line.endswith("}"):
            parts = _split_guest_text_row(line)
            if parts:
                rows.append(parts)
            continue
        try:
            parsed = next(csv.reader(io.StringIO(line), skipinitialspace=True))
        except Exception:
            parsed = _split_guest_text_row(line)
        parts = [part.strip() for part in parsed if part.strip()]
        if parts:
            rows.append(parts)

    for parts in rows:
        lowered = [part.lower() for part in parts]
        if any("guest_uid" in part or part in ("uid", "guest") for part in lowered):
            continue
        if any("guest_password" in part or part in ("password", "pass") for part in lowered):
            continue
        if len(parts) >= 2:
            guest = _validate_guest(parts[0], parts[1])
            if guest:
                return guest
    return None


def _validate_guest(uid: Any, password: Any) -> tuple[str, str] | None:
    uid_text = str(uid or "").strip()
    password_text = str(password or "").strip()
    if not uid_text.isdigit():
        return None
    if not password_text:
        return None
    return uid_text, password_text


def parse_guest_credentials(raw: Any) -> tuple[str, str] | None:
    text = _as_text(raw)
    try:
        data = json.loads(text)
    except Exception:
        data = None
    if data is not None:
        guest = _guest_from_json(data)
        if guest:
            return guest
    return _guest_from_text(text)


def parse_upload(raw: Any, file_name: str | None = None) -> dict[str, Any]:
    text = _as_text(raw)
    data: Any = None
    try:
        data = json.loads(text)
    except Exception:
        data = None

    if data is not None:
        tokens = normalize_tokens(data)
        if tokens:
            return {
                "kind": "tokens",
                "tokens": tokens,
                "server": detect_server_from_name(file_name),
            }
        guest = _guest_from_json(data)
        if guest:
            return {
                "kind": "guest",
                "uid": guest[0],
                "password": guest[1],
                "server": detect_server_from_name(file_name),
            }

    guest = parse_guest_credentials(text)
    if guest:
        return {
            "kind": "guest",
            "uid": guest[0],
            "password": guest[1],
            "server": detect_server_from_name(file_name),
        }

    raise TokenError("No valid token or guest UID/password found in the file.")


def parse_manual_guest(raw: Any) -> tuple[str, str]:
    guest = parse_guest_credentials(raw)
    if not guest:
        raise TokenError("Invalid guest UID/password format. Example: 8529908641,PASSWORD")
    return guest


def token_file_path(server: str, base_dir: Path | str = BASE_DIR) -> Path:
    code = normalize_server(server)
    return Path(base_dir) / f"token_{code.lower()}.json"


def less8_file_path(server: str, base_dir: Path | str = BASE_DIR) -> Path:
    code = normalize_server(server)
    return Path(base_dir) / "token" / "Less8Lv" / f"acc_{code}.json"


def _write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def save_server_tokens(
    server: str,
    tokens: list[dict[str, str]],
    base_dir: Path | str = BASE_DIR,
) -> Path:
    code = normalize_server(server)
    normalized = normalize_tokens(tokens)
    if not normalized:
        raise TokenError("No tokens to save.")

    path = token_file_path(code, base_dir)
    existing: list[dict[str, str]] = []
    if path.exists():
        try:
            existing = normalize_tokens(json.loads(path.read_text(encoding="utf-8")))
        except Exception:
            existing = []
    merged = normalize_tokens(existing + normalized)

    _write_json_atomic(path, merged)
    return path


def save_account(
    server: str,
    guest_uid: str,
    guest_password: str,
    game_uid: str,
    name: str,
    level: Any,
    jwt: str,
    base_dir: Path | str = BASE_DIR,
) -> Path:
    code = normalize_server(server)
    try:
        level_value = int(level or 0)
    except Exception:
        level_value = 0
    jwt_text = str(jwt or "").strip()
    if jwt_text.lower().startswith("bearer "):
        jwt_text = jwt_text[7:].strip()
    if not jwt_text:
        raise TokenError("JWT is required.")
    if level_value >= 8:
        return save_server_tokens(code, [{"token": jwt_text}], base_dir)

    path = less8_file_path(code, base_dir)
    existing: list[dict[str, Any]] = []
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                existing = [item for item in loaded if isinstance(item, dict)]
        except Exception:
            existing = []
    game_uid_text = str(game_uid or "").strip()
    if game_uid_text:
        existing = [
            item for item in existing
            if str(item.get("Gameuid") or "").strip() != game_uid_text
        ]
    existing.append(
        {
            "GuestUid": str(guest_uid or "").strip(),
            "Pass": str(guest_password or "").strip(),
            "Gameuid": game_uid_text,
            "Name": str(name or "").strip(),
            "lv": level_value,
            "jwt": jwt_text,
        }
    )
    _write_json_atomic(path, existing)
    return path


def decode_jwt_payload(jwt: str) -> dict[str, Any]:
    jwt_text = str(jwt or "").strip()
    if jwt_text.lower().startswith("bearer "):
        jwt_text = jwt_text[7:].strip()
    parts = jwt_text.split(".")
    if len(parts) != 3:
        raise TokenError("Invalid JWT.")
    payload = parts[1]
    payload += "=" * (-len(payload) % 4)
    try:
        raw = base64.urlsafe_b64decode(payload.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise TokenError("Could not decode JWT payload.") from exc
    if not isinstance(data, dict):
        raise TokenError("Invalid JWT payload.")
    return data


def game_uid_from_jwt(jwt: str) -> str:
    data = decode_jwt_payload(jwt)
    keys = (
        "account_id", "accountId", "uid", "game_uid", "gameUid",
        "player_id", "playerId", "user_id", "userId", "sub",
    )

    def walk(value: Any) -> str | None:
        if isinstance(value, dict):
            for key in keys:
                candidate = value.get(key)
                if candidate is not None and str(candidate).strip().isdigit():
                    return str(candidate).strip()
            for nested in value.values():
                found = walk(nested)
                if found:
                    return found
        elif isinstance(value, list):
            for nested in value:
                found = walk(nested)
                if found:
                    return found
        return None

    found = walk(data)
    if found:
        return found
    raise TokenError("Could not read game UID from JWT.")


def load_server_tokens(base_dir: Path | str = BASE_DIR) -> dict[str, list[dict[str, str]]]:
    loaded: dict[str, list[dict[str, str]]] = {}
    root = Path(base_dir)
    for path in sorted(root.glob("token_*.json")):
        code = path.stem.split("_", 1)[-1].upper()
        if code not in VALID_SERVERS:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            tokens = normalize_tokens(data)
        except Exception:
            continue
        if tokens:
            loaded[code] = tokens
    return loaded


def _varint(value: int) -> bytes:
    value = int(value)
    if value < 0:
        raise ValueError("negative protobuf value")
    out = bytearray()
    while value > 127:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def _serialize_fields(fields: dict[int, Any]) -> bytes:
    out = bytearray()
    for number, value in fields.items():
        if isinstance(value, bool):
            value = 1 if value else 0
        if isinstance(value, int):
            out.extend(_varint((int(number) << 3) | 0))
            out.extend(_varint(value))
        elif isinstance(value, (str, bytes)):
            body = value.encode("utf-8") if isinstance(value, str) else bytes(value)
            out.extend(_varint((int(number) << 3) | 2))
            out.extend(_varint(len(body)))
            out.extend(body)
        else:
            raise TypeError(f"unsupported protobuf value for field {number}")
    return bytes(out)


def _rand_ip(server: str) -> str:
    if server == "IND":
        a, b = random.choice([(27, 56), (27, 61), (49, 36), (106, 200), (157, 48), (223, 178)])
    else:
        a, b = random.choice([(59, 152), (103, 108), (118, 179), (27, 147)])
    return f"{a}.{b}.{random.randint(1, 254)}.{random.randint(2, 253)}"


def _ind_fields(open_id: str, access_token: str) -> dict[int, Any]:
    return {
        3: time.strftime("%Y-%m-%d %H:%M:%S"),
        4: "free fire",
        5: 1,
        7: CLIENT_VERSION,
        8: "Android OS 15 / API-35 (V2UUIS35.39-21-7-5-1-5/319a58-a9271)",
        9: "Handheld",
        10: "airtel",
        11: "WIFI",
        12: 2400,
        13: 1080,
        14: "400",
        15: "ARM64 FP ASIMD AES | 4800 | 8",
        16: 7461,
        17: "Adreno (TM) 710",
        18: "OpenGL ES 3.2 V@0615.98 (GIT@0c393b63cf, I94e2bd5684, 1746191168) (Date:05/02/25)",
        19: f"Google|{uuid.uuid4()}",
        20: _rand_ip("IND"),
        21: "en",
        22: open_id,
        23: "4",
        24: "Handheld",
        25: "motorola moto g96 5G",
        26: "IND",
        29: access_token,
        30: 1,
        41: "airtel",
        42: "WIFI",
        57: "1ac4b80ecf0478a44203bf8fac6120f5",
        60: 111316,
        61: 71883,
        62: 690,
        64: 72011,
        65: 111316,
        66: 72011,
        67: 111316,
        73: 3,
        74: "/data/app/~~xI7rymUmXZFbQjaBVyScAw==/com.dts.freefiremax-lX62T7VsUJ9zo5dV1_axug==/lib/arm64",
        76: 2,
        77: "38f4751a330688ab124c2c804cec90a5|/data/app/~~xI7rymUmXZFbQjaBVyScAw==/com.dts.freefiremax-lX62T7VsUJ9zo5dV1_axug==/base.apk",
        78: 2,
        79: 2,
        81: "64",
        83: "2019118527",
        85: 3,
        86: "OpenGLES3",
        87: 4095,
        88: 4,
        92: 8547,
        93: "android_max",
        94: "KqsHTyXD7ugMY7jtv5LX8HvgwlbyeBNDRn1i5gBCkH5Ki7VAs1GQg29x2Voi5Kmo1aQzHcWH/k1nCYf07IMw0ML2tH8+TAnW5tS6cRnMLCAVkS5O",
        95: 111207,
        96: '{"cur_rate":[60,90,120,144],"support_etc2":true}',
        97: 1,
        99: "4",
        100: "4",
        102: "",
        104: 54845,
        105: 1,
        106: "https://dl-tata.freefireind.in/live/ABHotUpdates/|https://core-tata.freefireind.in/live/ABHotUpdates/|ac2c27398b1d5d95a4b6b6e04fa94066",
        107: "1.1686d744a88f55b9",
    }


def _generic_fields(open_id: str, access_token: str, server: str) -> dict[int, Any]:
    return {
        3: time.strftime("%Y-%m-%d %H:%M:%S"),
        4: "free fire",
        5: 1,
        7: CLIENT_VERSION,
        8: "Android OS 14 / API-34 (UP1A.231005.007/V816.0.15.0.UNQMIXM)",
        9: "Handheld",
        10: "Carrier",
        11: "CarrierDataNetwork",
        12: 1666,
        13: 750,
        14: "352",
        15: "ARM64 FP ASIMD AES | 2400 | 8",
        16: 5563,
        17: "Mali-G57 MC2",
        18: "OpenGL ES 3.2 v1.r32p1-01eac0.0a0b917d9265b4c01be9925306306139",
        19: f"Google|{uuid.uuid4()}",
        20: _rand_ip(server),
        21: "en",
        22: open_id,
        23: "8",
        24: "Handheld",
        25: "Xiaomi 2312DRAABI",
        26: server,
        29: access_token,
        30: 1,
        41: "Carrier",
        42: "Cellular",
        57: "7428b253defc164018c604a1ebbfebdf",
        60: 109685,
        61: 58294,
        62: 797,
        63: 18000,
        64: 58818,
        65: 109685,
        66: 58818,
        67: 109685,
        73: 2,
        74: "/data/app/~~cqQgpdMykLQEM3odipXatw==/com.dts.freefireth-G6e5yOt1dtuXG5Ambhj18g==/lib/arm64",
        76: 1,
        77: "b8e0cd5e295eee42f5860d3c86e483dd|/data/app/~~cqQgpdMykLQEM3odipXatw==/com.dts.freefireth-G6e5yOt1dtuXG5Ambhj18g==/base.apk",
        78: 3,
        79: 2,
        81: "64",
        83: "2019118527",
        85: 3,
        86: "OpenGLES2",
        87: 4095,
        88: 8,
        92: 8043,
        93: "android",
        94: "KqsHT4XbSZhqerDNUhjbS3DxG/4+I62zQU2tZFJN91kBUICAlZ5yujshLKvjlk/KiShfKfis8EeB1PMhFHIodWPncZC4fCHYF3TcTwNj95aWY/S3",
        95: 111207,
        96: '{"cur_rate":[60,90,120],"support_etc2":false}',
        97: 1,
        98: 1,
        99: "4",
        100: "4",
        102: "GQ]        e",
        103: 1,
        104: 45174,
        105: 1,
        106: "https://dl-bs.ggpolarbear.com/live/ABHotUpdates/|https://core-bs.ggpolarbear.com/live/ABHotUpdates/|a4332cb1c1a84e51dd77441e4856ed5a",
        107: "1.9393e7b8e53e8aeb",
    }


def _guest_access_token(uid: str, password: str) -> dict[str, str]:
    headers = {
        "User-Agent": MSDK_UA,
        "Accept": "application/json",
        "Content-Type": "application/json; charset=utf-8",
        "Host": "100067.connect.garena.com",
        "Connection": "Keep-Alive",
    }
    body = json.dumps(
        {
            "client_id": 100067,
            "client_secret": CLIENT_SECRET,
            "client_type": 2,
            "password": password,
            "response_type": "token",
            "uid": int(uid),
        },
        separators=(",", ":"),
    )
    try:
        response = requests.post(
            GUEST_TOKEN_URL,
            headers=headers,
            data=body,
            timeout=15,
            verify=False,
        )
        if response.status_code == 200:
            payload = response.json().get("data") or {}
            access_token = payload.get("access_token")
            open_id = payload.get("open_id")
            if access_token and open_id:
                return {"access_token": str(access_token), "open_id": str(open_id)}
    except Exception:
        pass

    try:
        response = requests.post(
            GUEST_TOKEN_URL_V1,
            headers={
                "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 12; SM-G998B)",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            data={
                "uid": str(uid),
                "password": password,
                "response_type": "token",
                "client_type": "2",
                "client_secret": CLIENT_SECRET,
                "client_id": "100067",
            },
            timeout=15,
            verify=False,
        )
        if response.status_code == 200:
            payload = response.json()
            access_token = payload.get("access_token")
            open_id = payload.get("open_id")
            if access_token and open_id:
                return {"access_token": str(access_token), "open_id": str(open_id)}
    except Exception:
        pass

    raise TokenError("Guest login failed. Check the UID/password.")


def _major_login_payload(access_token: str, open_id: str, server: str) -> bytes:
    if server == "IND":
        fields = _ind_fields(open_id, access_token)
    else:
        fields = _generic_fields(open_id, access_token, server)
    plain = _serialize_fields(fields)
    return AES.new(AES_KEY, AES.MODE_CBC, AES_IV).encrypt(pad(plain, 16))


def _major_login(payload: bytes, server: str) -> bytes:
    headers = {
        "User-Agent": "UnityPlayer/2018.4.12f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
        "Accept": "*/*",
        "Accept-Encoding": "deflate, gzip",
        "X-GA-SV": "1795314641" if server == "IND" else str(int(time.time())),
        "Authorization": "Bearer ",
        "X-GA": "v1 1",
        "ReleaseVersion": RELEASE_VERSION,
        "Content-Type": "application/x-www-form-urlencoded",
        "X-Unity-Version": "2018.4.12f1",
    }
    try:
        response = requests.post(
            MAJOR_LOGIN_URL,
            headers=headers,
            data=payload,
            timeout=15,
            verify=False,
        )
    except Exception as exc:
        raise TokenError(f"MajorLogin request failed: {exc}") from exc
    if response.status_code not in (200, 201) or len(response.content or b"") < 20:
        raise TokenError(f"MajorLogin failed (HTTP {response.status_code}).")
    return response.content


def _extract_jwt(response: bytes) -> str:
    if not response or len(response) <= 64:
        raise TokenError("MajorLogin response empty.")
    body = response[64:] if response[0] != 0x0A else response
    fields: dict[int, list[Any]] = {}
    pos = 0
    while pos < len(body):
        try:
            key = 0
            shift = 0
            while True:
                byte = body[pos]
                pos += 1
                key |= (byte & 0x7F) << shift
                if not (byte & 0x80):
                    break
                shift += 7
        except Exception:
            break
        number = key >> 3
        wire = key & 0x07
        try:
            if wire == 0:
                value = 0
                shift = 0
                while True:
                    byte = body[pos]
                    pos += 1
                    value |= (byte & 0x7F) << shift
                    if not (byte & 0x80):
                        break
                    shift += 7
            elif wire == 2:
                length = 0
                shift = 0
                while True:
                    byte = body[pos]
                    pos += 1
                    length |= (byte & 0x7F) << shift
                    if not (byte & 0x80):
                        break
                    shift += 7
                value = body[pos:pos + length]
                pos += length
            elif wire == 5:
                value = body[pos:pos + 4]
                pos += 4
            elif wire == 1:
                value = body[pos:pos + 8]
                pos += 8
            else:
                break
        except Exception:
            break
        fields.setdefault(number, []).append(value)

    jwt_value = (fields.get(8) or [None])[0]
    if not isinstance(jwt_value, (bytes, bytearray)):
        raise TokenError("No JWT found in MajorLogin response.")
    jwt = bytes(jwt_value).decode("utf-8", errors="ignore").strip()
    if jwt.count(".") != 2:
        raise TokenError("Invalid JWT in MajorLogin response.")
    return jwt


def guest_to_tokens(uid: str, password: str, server: str) -> list[dict[str, str]]:
    code = normalize_server(server)
    uid_text, password_text = parse_manual_guest(f"{uid},{password}")
    login = _guest_access_token(uid_text, password_text)
    payload = _major_login_payload(login["access_token"], login["open_id"], code)
    response = _major_login(payload, code)
    jwt = _extract_jwt(response)
    return [{"token": jwt}]


def build_from_upload(
    parsed: dict[str, Any],
    server: str,
    base_dir: Path | str = BASE_DIR,
) -> Path:
    code = normalize_server(server)
    kind = parsed.get("kind")
    if kind == "tokens":
        tokens = parsed.get("tokens") or []
    elif kind == "guest":
        tokens = guest_to_tokens(parsed["uid"], parsed["password"], code)
    else:
        raise TokenError("Unsupported input.")
    return save_server_tokens(code, tokens, base_dir)
