# Python - ff_like.py - Free Fire like engine (extracted from the Flask app)
import asyncio
import binascii
import threading

import aiohttp
import requests
import urllib3
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad

import like_count_pb2
import like_pb2
import uid_generator_pb2

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

TOKEN_BATCH_SIZE = 225

SERVER_HOSTS = {
    "IND": "client.ind.freefiremobile.com",
    "BR": "client.us.freefiremobile.com",
    "US": "client.us.freefiremobile.com",
    "SAC": "client.us.freefiremobile.com",
    "NA": "client.us.freefiremobile.com",
    "BD": "clientbp.ppmainecoonghj.com",
}
VALID_SERVERS = tuple(SERVER_HOSTS.keys())

_current_indices = {}
_indices_lock = threading.Lock()


def server_host(server_name):
    return SERVER_HOSTS.get(server_name, SERVER_HOSTS["IND"])


def get_next_batch_tokens(server_name, all_tokens):
    if not all_tokens:
        return []
    total = len(all_tokens)
    if total <= TOKEN_BATCH_SIZE:
        return list(all_tokens)
    with _indices_lock:
        start = _current_indices.get(server_name, 0)
        end = start + TOKEN_BATCH_SIZE
        if end > total:
            remaining = end - total
            batch = all_tokens[start:total] + all_tokens[0:remaining]
        else:
            batch = all_tokens[start:end]
        _current_indices[server_name] = (start + TOKEN_BATCH_SIZE) % total
        return batch


def encrypt_message(plaintext):
    key = b"Yg&tc%DEuh6%Zc^8"
    iv = b"6oyZDr22E3ychjM%"
    cipher = AES.new(key, AES.MODE_CBC, iv)
    padded = pad(plaintext, AES.block_size)
    return binascii.hexlify(cipher.encrypt(padded)).decode("utf-8")


def create_protobuf_message(user_id, region):
    message = like_pb2.like()
    message.uid = int(user_id)
    message.region = region
    return message.SerializeToString()


def create_protobuf_for_profile_check(uid):
    message = uid_generator_pb2.uid_generator()
    message.krishna_ = int(uid)
    message.teamXdarks = 1
    return message.SerializeToString()


def enc_profile_check_payload(uid):
    return encrypt_message(create_protobuf_for_profile_check(uid))


def _request_headers(token_value):
    return {
        "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 9; ASUS_Z01QD Build/PI)",
        "Connection": "Keep-Alive",
        "Accept-Encoding": "gzip",
        "Authorization": f"Bearer {token_value}",
        "Content-Type": "application/x-www-form-urlencoded",
        "Expect": "100-continue",
        "X-Unity-Version": "2018.4.11f1",
        "X-GA": "v1 1",
        "ReleaseVersion": "OB55",
    }


async def send_single_like_request(encrypted_like_payload, token_dict, url, session):
    token_value = token_dict.get("token", "") if isinstance(token_dict, dict) else ""
    if not token_value:
        return 999
    edata = bytes.fromhex(encrypted_like_payload)
    try:
        async with session.post(
            url,
            data=edata,
            headers=_request_headers(token_value),
            timeout=aiohttp.ClientTimeout(total=10),
        ) as response:
            return response.status
    except asyncio.TimeoutError:
        return 998
    except Exception:
        return 997


async def send_likes_with_token_batch(uid, server_region, like_api_url, token_batch):
    if not token_batch:
        return []
    payload = create_protobuf_message(uid, server_region)
    encrypted = encrypt_message(payload)
    async with aiohttp.ClientSession() as session:
        tasks = [
            send_single_like_request(encrypted, token_dict, like_api_url, session)
            for token_dict in token_batch
        ]
        return await asyncio.gather(*tasks, return_exceptions=True)


def make_profile_check_request(encrypted_profile_payload, server_name, token_dict):
    token_value = token_dict.get("token", "") if isinstance(token_dict, dict) else ""
    if not token_value:
        return None
    url = f"https://{server_host(server_name)}/GetPlayerPersonalShow"
    edata = bytes.fromhex(encrypted_profile_payload)
    try:
        response = requests.post(
            url,
            data=edata,
            headers=_request_headers(token_value),
            verify=False,
            timeout=10,
        )
        response.raise_for_status()
        return decode_protobuf_profile_info(response.content)
    except Exception:
        return None


def decode_protobuf_profile_info(binary_data):
    try:
        info = like_count_pb2.Info()
        info.ParseFromString(binary_data)
        return info
    except Exception:
        return None


def _read_varint(data, pos):
    value = 0
    shift = 0
    while pos < len(data):
        byte = data[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return value, pos
        shift += 7
    raise ValueError("truncated varint")


def _parse_wire_message(data):
    fields = {}
    pos = 0
    while pos < len(data):
        key, pos = _read_varint(data, pos)
        number = key >> 3
        wire = key & 0x07
        if number <= 0:
            break
        if wire == 0:
            value, pos = _read_varint(data, pos)
        elif wire == 1:
            value = data[pos:pos + 8]
            pos += 8
        elif wire == 2:
            length, pos = _read_varint(data, pos)
            value = data[pos:pos + length]
            pos += length
        elif wire == 5:
            value = data[pos:pos + 4]
            pos += 4
        else:
            break
        fields.setdefault(number, []).append(value)
    return fields


def decode_player_profile(binary_data):
    try:
        outer = _parse_wire_message(bytes(binary_data))
        chunks = outer.get(1) or []
        for chunk in chunks:
            if not isinstance(chunk, (bytes, bytearray)):
                continue
            info = _parse_wire_message(bytes(chunk))
            if 1 not in info:
                continue

            def number(field):
                try:
                    return int(info[field][0])
                except Exception:
                    return None

            def text(field):
                try:
                    raw = info[field][0]
                    return bytes(raw).decode("utf-8", errors="replace").strip() or None
                except Exception:
                    return None

            return {
                "account_id": number(1),
                "nickname": text(3),
                "region": text(5),
                "level": number(6),
                "xp": number(7),
                "likes": number(21),
            }
    except Exception:
        return None
    return None


def fetch_player_profile(uid, server_name, token_value):
    token_text = str(token_value or "").strip()
    if not token_text:
        return None
    url = f"https://{server_host(server_name)}/GetPlayerPersonalShow"
    encrypted = enc_profile_check_payload(uid)
    try:
        response = requests.post(
            url,
            data=bytes.fromhex(encrypted),
            headers=_request_headers(token_text),
            verify=False,
            timeout=10,
        )
        response.raise_for_status()
        return decode_player_profile(response.content)
    except Exception:
        return None


def fetch_profile_info(encrypted_profile_payload, server_name, tokens, attempts=5):
    for token_dict in tokens[:attempts]:
        info = make_profile_check_request(encrypted_profile_payload, server_name, token_dict)
        if info is not None and hasattr(info, "AccountInfo"):
            return info
    return None


async def give_likes(uid, server_name, all_tokens):
    """Async entry point used by the Telegram bot. Returns a result dict."""
    if not all_tokens:
        raise ValueError("No tokens loaded. Upload a token json file first.")
    if server_name not in VALID_SERVERS:
        raise ValueError(f"Invalid server: {server_name}")

    tokens_batch = get_next_batch_tokens(server_name, all_tokens)
    enc = enc_profile_check_payload(uid)

    before_info = await asyncio.to_thread(
        fetch_profile_info, enc, server_name, all_tokens
    )
    before = 0
    profile_ok = False
    actual_uid = int(uid)
    nickname = "N/A"
    if before_info is not None and hasattr(before_info, "AccountInfo"):
        before = int(before_info.AccountInfo.Likes)
        actual_uid = int(before_info.AccountInfo.UID or uid)
        if before_info.AccountInfo.PlayerNickname:
            nickname = str(before_info.AccountInfo.PlayerNickname)
        profile_ok = True

    like_url = f"https://{server_host(server_name)}/LikeProfile"
    results = []
    if tokens_batch:
        results = await send_likes_with_token_batch(uid, server_name, like_url, tokens_batch)

    api_counts = {"ok": 0, "unauth": 0, "rate": 0, "bad": 0, "timeout": 0, "error": 0, "other": 0}
    for result in results:
        if isinstance(result, Exception):
            api_counts["error"] += 1
            continue
        status_code = int(result)
        if status_code == 200:
            api_counts["ok"] += 1
        elif status_code in (401, 403):
            api_counts["unauth"] += 1
        elif status_code == 429:
            api_counts["rate"] += 1
        elif status_code in (400, 404):
            api_counts["bad"] += 1
        elif status_code in (997, 998, 999):
            api_counts["timeout"] += 1
        else:
            api_counts["other"] += 1

    after_info = await asyncio.to_thread(
        fetch_profile_info, enc, server_name, all_tokens
    )
    after = before
    after_ok = False
    if after_info is not None and hasattr(after_info, "AccountInfo"):
        after = int(after_info.AccountInfo.Likes)
        actual_uid = int(after_info.AccountInfo.UID or actual_uid)
        if after_info.AccountInfo.PlayerNickname:
            nickname = str(after_info.AccountInfo.PlayerNickname)
        after_ok = True

    increment = after - before
    if not profile_ok and not after_ok:
        status = 4
    elif increment > 0:
        status = 1
    elif increment == 0:
        status = 2
    else:
        status = 3

    return {
        "LikesGivenByAPI": increment,
        "LikesafterCommand": after,
        "LikesbeforeCommand": before,
        "PlayerNickname": nickname,
        "UID": actual_uid,
        "status": status,
        "tokens_used": len(tokens_batch),
        "api_ok": api_counts["ok"],
        "api_unauth": api_counts["unauth"],
        "api_rate": api_counts["rate"],
        "api_bad": api_counts["bad"],
        "api_timeout": api_counts["timeout"],
        "api_error": api_counts["error"] + api_counts["other"],
        "profile_ok": profile_ok or after_ok,
    }
