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


def fetch_profile_info(encrypted_profile_payload, server_name, tokens, attempts=3):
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
    if before_info is not None and hasattr(before_info, "AccountInfo"):
        before = int(before_info.AccountInfo.Likes)

    like_url = f"https://{server_host(server_name)}/LikeProfile"
    if tokens_batch:
        await send_likes_with_token_batch(uid, server_name, like_url, tokens_batch)

    after_info = await asyncio.to_thread(
        fetch_profile_info, enc, server_name, all_tokens
    )
    after = before
    actual_uid = int(uid)
    nickname = "N/A"
    if after_info is not None and hasattr(after_info, "AccountInfo"):
        after = int(after_info.AccountInfo.Likes)
        actual_uid = int(after_info.AccountInfo.UID)
        if after_info.AccountInfo.PlayerNickname:
            nickname = str(after_info.AccountInfo.PlayerNickname)

    increment = after - before
    status = 1 if increment > 0 else (2 if increment == 0 else 3)

    return {
        "LikesGivenByAPI": increment,
        "LikesafterCommand": after,
        "LikesbeforeCommand": before,
        "PlayerNickname": nickname,
        "UID": actual_uid,
        "status": status,
        "tokens_used": len(tokens_batch),
    }
