# Python - bot.py - Centralized Free Fire like Telegram bot with admin-only token management.
import asyncio
import html
import json
import logging
import os
import re
import sys
import time
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

import ff_like
from jwt import token as token_engine

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("ff-like-bot")
logging.getLogger("httpx").setLevel(logging.WARNING)

WATERMARK = os.environ.get("BOT_WATERMARK", "@CUTEXORA")
VALID_SERVERS = token_engine.VALID_SERVERS
LIKE_SERVER, GAME_UID, ADMIN_INPUT, TOKEN_SERVER = range(4)
ADD_SERVER = 4
USER_COOLDOWN_SECONDS = 24 * 60 * 60

BASE_DIR = Path(__file__).resolve().parent
USERS_FILE = BASE_DIR / "users.json"
TOKENS = token_engine.load_server_tokens()


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _esc(value) -> str:
    return html.escape(str(value or ""))


def load_users() -> dict:
    try:
        data = json.loads(USERS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_users() -> None:
    try:
        tmp = USERS_FILE.with_name(USERS_FILE.name + ".tmp")
        tmp.write_text(
            json.dumps(USERS, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, USERS_FILE)
        try:
            os.chmod(USERS_FILE, 0o600)
        except OSError:
            pass
    except Exception as exc:
        logger.warning("users save failed: %s", exc)


USERS = load_users()


def admin_ids() -> set[int]:
    raw = os.environ.get("ADMIN_ID", "")
    ids = set()
    for part in re.split(r"[,\s]+", raw):
        part = part.strip()
        if part.lstrip("-").isdigit():
            ids.add(int(part))
    return ids


def is_admin(update: Update) -> bool:
    user = update.effective_user
    return bool(user and user.id in admin_ids())


def refresh_tokens() -> dict:
    global TOKENS
    TOKENS = token_engine.load_server_tokens()
    return TOKENS


def remember_user(
    update: Update,
    server: str | None = None,
    uid: str | None = None,
    likes: int | None = None,
    count_use: bool = False,
) -> None:
    user = update.effective_user
    if not user:
        return
    key = str(user.id)
    now = _now()
    record = USERS.get(key) or {
        "id": user.id,
        "first_name": user.first_name or "",
        "last_name": user.last_name or "",
        "username": user.username or "",
        "first_seen": now,
        "uses": 0,
        "likes_sent": 0,
    }
    record["first_name"] = user.first_name or record.get("first_name", "")
    record["last_name"] = user.last_name or record.get("last_name", "")
    record["username"] = user.username or record.get("username", "")
    record["last_seen"] = now
    if server:
        record["last_server"] = server
    if uid:
        record["last_uid"] = uid
    if likes is not None:
        record["last_likes"] = int(likes)
    if count_use:
        record["uses"] = int(record.get("uses", 0)) + 1
        record["likes_sent"] = int(record.get("likes_sent", 0)) + int(likes or 0)
    USERS[key] = record
    save_users()


def _user_record(update: Update) -> dict | None:
    user = update.effective_user
    if not user:
        return None
    return USERS.get(str(user.id))


def cooldown_remaining(update: Update) -> int:
    record = _user_record(update)
    if not record:
        return 0
    try:
        last_like = float(record.get("last_like_at") or 0)
    except Exception:
        last_like = 0
    elapsed = time.time() - last_like
    return max(0, int(USER_COOLDOWN_SECONDS - elapsed))


def set_like_cooldown(update: Update, server: str, uid: str) -> None:
    record = _user_record(update)
    if not record:
        return
    record["last_like_at"] = time.time()
    record["last_like_server"] = server
    record["last_like_uid"] = uid
    save_users()


def format_remaining(seconds: int) -> str:
    seconds = max(0, int(seconds))
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}h {minutes:02d}m {secs:02d}s"


def server_keyboard(admin: bool = False, prefix: str = "like") -> InlineKeyboardMarkup:
    rows = []
    for code in VALID_SERVERS:
        label = token_engine.server_display(code)
        if admin:
            label += f"  ({len(TOKENS.get(code, []))})"
        rows.append([InlineKeyboardButton(label, callback_data=f"{prefix}:{code}")])
    return InlineKeyboardMarkup(rows)


def server_lines() -> str:
    lines = ["🌍 <b>Available Server</b>"]
    for code in VALID_SERVERS:
        info = token_engine.SERVER_INFO[code]
        accounts = len(TOKENS.get(code, []))
        if accounts:
            lines.append(f"{info['flag']} <b>{info['name']}</b>")
        else:
            lines.append(f"{info['flag']} <b>{info['name']}</b> — <i>Under Maintenance</i>")
    return "\n".join(lines)


def welcome_text(name: str) -> str:
    return (
        f"👋 <b>Welcome, {_esc(name)}!</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "🔥 <b>FREE FIRE LIKE BOT</b>\n"
        "✅ 100% FREE • Fast • Private & Group\n\n"
        + server_lines()
        + "\n\n⚡ Like: <code>/like IND 123456789</code>\n"
        "➕ Add account: send a <code>.dat</code> file or <code>/jwt JWT</code>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"💧 {WATERMARK}"
    )


def ask_uid_text(server: str) -> str:
    info = token_engine.SERVER_INFO[server]
    return (
        "🆔 <b>Send the Game UID now</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"🌍 <b>Server:</b> {info['flag']} {info['name']}\n"
        "<i>Numbers only. This is the Game UID, not the account UID.</i>"
    )


def busy_text(admin: bool = False) -> str:
    if admin:
        return (
            "⚠️ <b>No token is available for this server.</b>\n"
            "Add one by sending a <code>.dat</code> file or <code>/jwt JWT</code>."
        )
    return (
        "⚠️ <b>This server is under maintenance.</b>\n"
        "Please try again later or choose another server."
    )


def progress_text(server: str, uid: str, pct: int) -> str:
    filled = max(0, min(10, pct // 10))
    bar = "█" * filled + "░" * (10 - filled)
    return (
        "⚡ <b>𝗣𝗥𝗢𝗖𝗘𝗦𝗦𝗜𝗡𝗚 𝗟𝗜𝗞𝗘𝗦...</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"🌍 <b>Region:</b> {server}\n"
        f"🆔 <b>UID:</b> {_esc(uid)}\n\n"
        f"<code>[{bar}]</code>  <b>{pct}%</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"💧 {WATERMARK}"
    )


def build_result(header: str, name: str, server: str, uid: str, base: int, added: int, after: int) -> str:
    return (
        f"{header}\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 <b>ɴᴀᴍᴇ:</b> {_esc(name)}\n"
        f"🌍 <b>ʀᴇɢɪᴏɴ:</b> {server}\n"
        f"🆔 <b>ᴜɪᴅ:</b> {_esc(uid)}\n\n"
        f"📊 <b>ʟɪᴋᴇꜱ ʙᴇꜰᴏʀᴇ:</b> {base}\n"
        f"➕ <b>ʟɪᴋᴇꜱ ᴀᴅᴅᴇᴅ:</b> {added}\n"
        f"📊 <b>ʟɪᴋᴇꜱ ᴀꜰᴛᴇʀ:</b> {after}\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"💧 {WATERMARK}"
    )


def build_error(detail: str) -> str:
    return (
        "❌ <b>ʀᴇQᴜᴇꜱᴛ ꜰᴀɪʟᴇᴅ</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"{_esc(detail)}\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"💧 {WATERMARK}"
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    remember_user(update)
    refresh_tokens()
    name = update.effective_user.first_name if update.effective_user else "Player"
    await update.effective_message.reply_text(
        welcome_text(name),
        parse_mode="HTML",
    )
    return ConversationHandler.END


async def like_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    args = context.args or []
    if len(args) != 2:
        await update.effective_message.reply_text(
            "❌ Usage: <code>/like SERVER UID</code>\n"
            "Example: <code>/like IND 123456789</code>",
            parse_mode="HTML",
        )
        return ConversationHandler.END

    server_raw, uid = args[0], args[1].strip()
    try:
        server = token_engine.normalize_server(server_raw)
    except token_engine.TokenError:
        await update.effective_message.reply_text(
            "❌ Invalid server. Example: <code>/like IND 123456789</code>",
            parse_mode="HTML",
        )
        return ConversationHandler.END
    if not uid.isdigit() or not (5 <= len(uid) <= 15):
        await update.effective_message.reply_text(
            "❌ Invalid UID. Send 5-15 digits only.\n"
            "Example: <code>/like IND 123456789</code>",
            parse_mode="HTML",
        )
        return ConversationHandler.END

    refresh_tokens()
    tokens = TOKENS.get(server) or []
    if not tokens:
        await update.effective_message.reply_text(busy_text(is_admin(update)), parse_mode="HTML")
        return ConversationHandler.END

    admin_user = is_admin(update)
    remember_user(update)
    if not admin_user:
        remaining = cooldown_remaining(update)
        if remaining > 0:
            await update.effective_message.reply_text(
                "⏳ <b>24-hour limit reached.</b>\n"
                f"Try again in <b>{format_remaining(remaining)}</b>.",
                parse_mode="HTML",
            )
            return ConversationHandler.END

    status = await process_like(update, server, uid, tokens)
    if not admin_user and status in ("1", "2"):
        set_like_cooldown(update, server, uid)
    return ConversationHandler.END


async def server_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (update.effective_message.text or "").strip()
    server = text.split()[0].lstrip("/").upper()
    return await select_like_server(update, context, server)


async def select_like_server(update: Update, context: ContextTypes.DEFAULT_TYPE, server: str, callback: bool = False):
    try:
        server = token_engine.normalize_server(server)
    except token_engine.TokenError:
        if callback:
            await update.callback_query.edit_message_text("❌ Invalid server.")
        else:
            await update.effective_message.reply_text("❌ Invalid server.")
        return ConversationHandler.END

    refresh_tokens()
    tokens = TOKENS.get(server) or []
    if not tokens:
        msg = busy_text(is_admin(update))
        if callback:
            await update.callback_query.edit_message_text(msg, parse_mode="HTML")
        else:
            await update.effective_message.reply_text(msg, parse_mode="HTML")
        return ConversationHandler.END

    context.user_data["server"] = server
    context.user_data["tokens"] = tokens
    remember_user(update, server=server)
    msg = ask_uid_text(server)
    if callback:
        await update.callback_query.edit_message_text(msg, parse_mode="HTML")
    else:
        await update.effective_message.reply_text(msg, parse_mode="HTML")
    return GAME_UID


async def cb_like_server(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    server = (query.data or "").split(":", 1)[-1].upper()
    return await select_like_server(update, context, server, callback=True)


async def receive_uid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    uid = (message.text or "").strip()
    if not uid.isdigit() or not (5 <= len(uid) <= 15):
        await message.reply_text("❌ Invalid UID. Send 5-15 digits only.")
        return GAME_UID

    refresh_tokens()
    server = context.user_data.get("server")
    tokens = TOKENS.get(server) if server else None
    if not server or not tokens:
        await message.reply_text(busy_text(is_admin(update)), parse_mode="HTML")
        return ConversationHandler.END

    await process_like(update, server, uid, tokens)
    return ConversationHandler.END


async def process_like(update: Update, server: str, uid: str, tokens: list[dict[str, str]]):
    message = update.effective_message
    status_msg = await message.reply_text(progress_text(server, uid, 0), parse_mode="HTML")
    api_task = asyncio.create_task(ff_like.give_likes(uid, server, tokens))

    for pct in range(10, 101, 10):
        await asyncio.sleep(0.62)
        try:
            await status_msg.edit_text(progress_text(server, uid, pct), parse_mode="HTML")
        except Exception:
            pass

    try:
        data = await api_task
    except Exception as exc:
        logger.exception("like processing failed")
        await status_msg.edit_text(build_error(str(exc)), parse_mode="HTML")
        return

    player_name = str(data.get("PlayerNickname") or f"UID-{uid}")
    base = int(data.get("LikesbeforeCommand", 0) or 0)
    added = int(data.get("LikesGivenByAPI", 0) or 0)
    after = int(data.get("LikesafterCommand", base + added) or 0)
    status = str(data.get("status"))
    if status == "1":
        header = "✅ 𝗟𝗜𝗞𝗘𝗦 𝗦𝗘𝗡𝗧 𝗦𝗨𝗖𝗖𝗘𝗦𝗦𝗙𝗨𝗟𝗟𝗬!"
    elif status == "4":
        header = "❌ 𝗣𝗥𝗢𝗙𝗜𝗟𝗘 𝗖𝗛𝗘𝗖𝗞 𝗙𝗔𝗜𝗟𝗘𝗗!"
    else:
        header = "⚠️ 𝗟𝗜𝗞𝗘 𝗙𝗔𝗜𝗟𝗘𝗗!"

    diagnostics = (
        "\n\n🔧 <b>Debug:</b> "
        f"tokens={int(data.get('tokens_used', 0) or 0)} "
        f"api_ok={int(data.get('api_ok', 0) or 0)} "
        f"unauth={int(data.get('api_unauth', 0) or 0)} "
        f"rate={int(data.get('api_rate', 0) or 0)} "
        f"bad={int(data.get('api_bad', 0) or 0)} "
        f"timeout={int(data.get('api_timeout', 0) or 0)} "
        f"error={int(data.get('api_error', 0) or 0)}"
    )
    if status == "4":
        diagnostics += "\n<i>The UID or server may be wrong, or the token has expired.</i>"
    elif status == "2" and int(data.get("api_ok", 0) or 0) == 0:
        diagnostics += "\n<i>The like request failed; check the token and region.</i>"
    elif status == "2":
        diagnostics += "\n<i>This account already liked this UID today.</i>"

    remember_user(update, server=server, uid=uid, likes=added, count_use=True)
    await status_msg.edit_text(
        build_result(header, player_name, server, uid, base, added, after)
        + diagnostics
        + "\n\n🔄 <i>Try a new UID or send /like IND UID.</i>",
        parse_mode="HTML",
    )
    return status


async def jwt_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    text = (message.text or "").strip()
    parts = text.split(None, 1)
    token = parts[1].strip() if len(parts) > 1 else ""
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    if not token:
        await message.reply_text(
            "❌ Usage: <code>/jwt JWT_TOKEN</code>",
            parse_mode="HTML",
        )
        return ConversationHandler.END
    try:
        token_engine.decode_jwt_payload(token)
    except token_engine.TokenError:
        await message.reply_text(
            "❌ Invalid JWT token.",
            parse_mode="HTML",
        )
        return ConversationHandler.END

    context.user_data["pending_add"] = {"kind": "token", "jwt": token}
    await message.reply_text(
        "🌍 <b>Choose the account server</b>\n"
        "The JWT will be checked automatically.",
        parse_mode="HTML",
        reply_markup=server_keyboard(prefix="add"),
    )
    return ADD_SERVER


async def receive_add_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    document = message.document
    if not document:
        await message.reply_text("❌ Send a <code>.dat</code> file.", parse_mode="HTML")
        return ADD_SERVER
    if document.file_size and document.file_size > 20 * 1024 * 1024:
        await message.reply_text("❌ File is too large. Maximum size is 20 MB.")
        return ADD_SERVER

    try:
        file = await document.get_file()
        raw = bytes(await file.download_as_bytearray())
        parsed = token_engine.parse_upload(raw, document.file_name)
    except token_engine.TokenError as exc:
        await message.reply_text(f"❌ {_esc(exc)}", parse_mode="HTML")
        return ADD_SERVER
    except Exception as exc:
        logger.warning("file download failed: %s", exc)
        await message.reply_text("❌ Could not read the file.")
        return ADD_SERVER

    kind = parsed.get("kind")
    if kind == "guest":
        context.user_data["pending_add"] = {
            "kind": "guest",
            "uid": parsed.get("uid"),
            "password": parsed.get("password"),
        }
        label = "Guest account"
    elif kind == "tokens":
        tokens = parsed.get("tokens") or []
        if not tokens:
            await message.reply_text("❌ No token found in the file.")
            return ADD_SERVER
        context.user_data["pending_add"] = {
            "kind": "token",
            "jwt": tokens[0]["token"],
        }
        label = "JWT token"
    else:
        await message.reply_text("❌ Unsupported file.")
        return ADD_SERVER

    await message.reply_text(
        f"✅ <b>{label} detected.</b>\n"
        "🌍 Choose the account server.",
        parse_mode="HTML",
        reply_markup=server_keyboard(prefix="add"),
    )
    return ADD_SERVER


async def cb_add_server(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data or ""
    try:
        server = token_engine.normalize_server(data.split(":", 1)[1])
    except Exception:
        await query.edit_message_text("❌ Invalid server.")
        context.user_data.pop("pending_add", None)
        return ConversationHandler.END

    pending = context.user_data.get("pending_add")
    if not isinstance(pending, dict):
        await query.edit_message_text(
            "⌛ Session expired. Send the <code>.dat</code> file or <code>/jwt JWT</code> again.",
            parse_mode="HTML",
        )
        return ConversationHandler.END

    info = token_engine.SERVER_INFO[server]
    await query.edit_message_text(
        f"⏳ <b>Adding account...</b>\n🌍 {info['flag']} {info['name']}",
        parse_mode="HTML",
    )

    try:
        if pending.get("kind") == "guest":
            guest_uid = str(pending.get("uid") or "").strip()
            guest_pass = str(pending.get("password") or "").strip()
            tokens = await asyncio.to_thread(
                token_engine.guest_to_tokens, guest_uid, guest_pass, server
            )
            if not tokens:
                raise RuntimeError("Guest login did not return a JWT.")
            jwt = tokens[0]["token"]
        else:
            guest_uid = ""
            guest_pass = ""
            jwt = str(pending.get("jwt") or "").strip()

        game_uid = await asyncio.to_thread(token_engine.game_uid_from_jwt, jwt)
        profile = await asyncio.to_thread(
            ff_like.fetch_player_profile, game_uid, server, jwt
        )
        if not profile:
            raise RuntimeError("Could not fetch the player profile.")
        level = profile.get("level")
        if level is None:
            raise RuntimeError("Could not read the player level.")
        level = int(level)
        name = str(profile.get("nickname") or f"UID-{game_uid}")
        game_uid = str(profile.get("account_id") or game_uid)

        path = await asyncio.to_thread(
            token_engine.save_account,
            server, guest_uid, guest_pass, game_uid, name, level, jwt,
        )
        if level >= 8:
            note = "✅ Eligible for likes. Token added."
        else:
            note = "📦 Below level 8. Account saved in Less8Lv."
        await query.edit_message_text(
            "✅ <b>Account added</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━\n"
            f"🌍 <b>Server:</b> {info['flag']} {info['name']}\n"
            f"👤 <b>Name:</b> {_esc(name)}\n"
            f"🎮 <b>Game UID:</b> <code>{_esc(game_uid)}</code>\n"
            f"📈 <b>Level:</b> {level}\n"
            f"📁 <b>Saved:</b> <code>{_esc(path.name)}</code>\n\n"
            f"{note}",
            parse_mode="HTML",
        )
    except Exception as exc:
        logger.exception("account add failed")
        await query.edit_message_text(
            "❌ <b>Account add failed.</b>\n"
            f"<code>{_esc(exc)}</code>",
            parse_mode="HTML",
        )
    finally:
        context.user_data.pop("pending_add", None)
    return ConversationHandler.END


async def token_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.effective_message.reply_text("❌ This command is for admins only.")
        return ConversationHandler.END
    context.user_data.clear()
    context.user_data["admin_mode"] = "token"
    await update.effective_message.reply_text(
        "📄 <b>Add Token</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "1️⃣ Send a token JSON file\n"
        "2️⃣ Or send guest UID/password:\n"
        "<code>8529908641,CUTEXORA-WQSAHYBK73C6VGO62S6C7X</code>\n"
        "3️⃣ <code>.dat</code> / <code>guest.json</code> files also work\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "After that, choose the server.",
        parse_mode="HTML",
    )
    return ADMIN_INPUT


async def uid_pass_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.effective_message.reply_text("❌ This command is for admins only.")
        return ConversationHandler.END
    context.user_data.clear()
    context.user_data["admin_mode"] = "uidpass"
    await update.effective_message.reply_text(
        "🔑 <b>Send Guest UID + Password</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "Format:\n"
        "<code>guest_uid,guest_password</code>\n\n"
        "Example:\n"
        "<code>8529908641,CUTEXORA-WQSAHYBK73C6VGO62S6C7X</code>\n\n"
        "<i>This is the Guest UID, not the Game/Account UID.</i>\n"
        "Or send a <code>.dat</code> / <code>guest.json</code> file.",
        parse_mode="HTML",
    )
    return ADMIN_INPUT


async def receive_admin_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.effective_message.reply_text("❌ This command is for admins only.")
        return ConversationHandler.END

    message = update.effective_message
    doc = message.document
    if doc is None:
        await message.reply_text("❌ Send the file as a document.")
        return ADMIN_INPUT
    if doc.file_size and doc.file_size > 20 * 1024 * 1024:
        await message.reply_text("❌ File is too large (max 20MB).")
        return ADMIN_INPUT

    try:
        tg_file = await doc.get_file()
        raw = await tg_file.download_as_bytearray()
        parsed = token_engine.parse_upload(bytes(raw), doc.file_name)
    except token_engine.TokenError as exc:
        await message.reply_text(f"❌ {_esc(exc)}", parse_mode="HTML")
        return ADMIN_INPUT
    except Exception as exc:
        logger.warning("admin file parse failed: %s", exc)
        await message.reply_text("❌ Could not read the file. Send it again.")
        return ADMIN_INPUT

    mode = context.user_data.get("admin_mode", "token")
    if mode == "uidpass" and parsed.get("kind") != "guest":
        await message.reply_text("❌ A Guest UID/password file is required, not a token file.")
        return ADMIN_INPUT

    context.user_data["pending_upload"] = parsed
    context.user_data["admin_mode"] = mode
    await message.reply_text(
        "🌍 <b>Which server is this data for?</b>\nChoose a server:",
        parse_mode="HTML",
        reply_markup=server_keyboard(admin=True, prefix="tserver"),
    )
    return TOKEN_SERVER


async def receive_admin_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.effective_message.reply_text("❌ This command is for admins only.")
        return ConversationHandler.END

    text = (update.effective_message.text or "").strip()
    mode = context.user_data.get("admin_mode", "token")
    try:
        if mode == "uidpass":
            uid, password = token_engine.parse_manual_guest(text)
            parsed = {"kind": "guest", "uid": uid, "password": password}
        else:
            parsed = token_engine.parse_upload(text)
    except token_engine.TokenError as exc:
        await update.effective_message.reply_text(f"❌ {_esc(exc)}", parse_mode="HTML")
        return ADMIN_INPUT

    context.user_data["pending_upload"] = parsed
    await update.effective_message.reply_text(
        "🌍 <b>Which server is this data for?</b>\nChoose a server:",
        parse_mode="HTML",
        reply_markup=server_keyboard(admin=True, prefix="tserver"),
    )
    return TOKEN_SERVER


async def cb_token_server(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not is_admin(update):
        await query.edit_message_text("❌ This command is for admins only.")
        return ConversationHandler.END

    server = (query.data or "").split(":", 1)[-1].upper()
    try:
        server = token_engine.normalize_server(server)
    except token_engine.TokenError:
        await query.edit_message_text("❌ Invalid server.")
        return ConversationHandler.END

    parsed = context.user_data.get("pending_upload")
    if not parsed:
        await query.edit_message_text("❌ Session expired. Send /token again.")
        return ConversationHandler.END

    if parsed.get("kind") == "guest":
        await query.edit_message_text(
            f"⏳ <b>Creating token from guest account...</b>\n🌍 {server}",
            parse_mode="HTML",
        )
        try:
            tokens = await asyncio.to_thread(
                token_engine.guest_to_tokens,
                parsed["uid"],
                parsed["password"],
                server,
            )
        except Exception as exc:
            logger.warning("guest conversion failed: %s", exc)
            context.user_data.clear()
            context.user_data["admin_mode"] = "token"
            await query.edit_message_text(
                "❌ <b>Token was not generated.</b>\n"
                "Check the UID/password or send /token again.\n"
                f"<i>{_esc(str(exc))}</i>",
                parse_mode="HTML",
            )
            return ConversationHandler.END
    else:
        tokens = parsed.get("tokens") or []
        await query.edit_message_text(
            f"💾 <b>Saving token...</b>\n🌍 {server}",
            parse_mode="HTML",
        )

    try:
        path = token_engine.save_server_tokens(server, tokens)
    except Exception as exc:
        logger.warning("token save failed: %s", exc)
        await query.edit_message_text("❌ Token could not be saved. Try again.", parse_mode="HTML")
        return ConversationHandler.END

    refresh_tokens()
    context.user_data.pop("pending_upload", None)
    context.user_data.pop("admin_mode", None)
    await query.edit_message_text(
        f"✅ <b>{len(tokens)} token saved</b>\n"
        f"🌍 Server: <b>{server}</b>\n"
        f"📄 File: <code>{path.name}</code>\n"
        "Users can now send likes from this server.",
        parse_mode="HTML",
    )
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.effective_message.reply_text("❌ Canceled. Send /start to begin again.")
    return ConversationHandler.END


def build_account_summary() -> str:
    refresh_tokens()
    lines = ["👥 <b>Server Accounts</b>", "━━━━━━━━━━━━━━━━━━━━━"]
    for code in VALID_SERVERS:
        info = token_engine.SERVER_INFO[code]
        accounts = len(TOKENS.get(code, []))
        lines.append(f"{info['flag']} <b>{code} - {info['name']}:</b> {accounts}")
    lines.append(f"💧 {WATERMARK}")
    return "\n".join(lines)

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    remember_user(update)
    refresh_tokens()
    user_help = (
        "👤 <b>User Commands</b>\n"
        "/start - Start the bot\n"
        "/help - Show this help\n"
        "/like IND 123456789 - Send likes to a Game UID\n"
        "/jwt JWT - Add an account with a JWT token\n"
        "📄 Send any <code>.dat</code> file to auto-add an account\n"
        "⏳ Normal users can like one UID every 24 hours."
    )
    admin_help = (
        "👑 <b>Admin Commands</b>\n"
        "/acc - Account counts by server\n"
        "/users - List bot users\n"
        "/like IND 123456789 - Admin can like different UIDs\n"
        "/jwt JWT - Add an account with a JWT token\n"
        "📄 Send any <code>.dat</code> file to auto-add an account"
    )
    if is_admin(update):
        text = (
            "📖 <b>Help</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━\n"
            f"{user_help}\n\n{admin_help}\n\n"
            + server_lines()
            + f"\n\n💧 {WATERMARK}"
        )
    else:
        text = (
            "📖 <b>Help</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━\n"
            f"{user_help}\n\n"
            + server_lines()
            + f"\n\n💧 {WATERMARK}"
        )
    await update.effective_message.reply_text(text, parse_mode="HTML")


async def acc_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.effective_message.reply_text("❌ This command is for admins only.")
        return ConversationHandler.END
    await update.effective_message.reply_text(build_account_summary(), parse_mode="HTML")
    return ConversationHandler.END


async def users_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.effective_message.reply_text("❌ This command is for admins only.")
        return ConversationHandler.END

    fresh = load_users()
    USERS.clear()
    USERS.update(fresh)
    if not USERS:
        await update.effective_message.reply_text("👥 No users yet.")
        return ConversationHandler.END

    lines = [f"👥 <b>Total Users:</b> {len(USERS)}", "━━━━━━━━━━━━━━━━━━━━━"]
    for index, record in enumerate(USERS.values(), 1):
        name = " ".join(
            part for part in (record.get("first_name", ""), record.get("last_name", "")) if part
        ).strip() or "Unknown"
        username = f"@{record['username']}" if record.get("username") else "—"
        lines.append(
            f"<b>{index}. {_esc(name)}</b> ({_esc(username)})\n"
            f"   🆔 ID: <code>{_esc(record.get('id', '?'))}</code>\n"
            f"   📊 Uses: {int(record.get('uses', 0))} • Likes: {int(record.get('likes_sent', 0))}\n"
            f"   🌍 Last: {_esc(record.get('last_server', '—'))} • UID: {_esc(record.get('last_uid', '—'))}\n"
            f"   🕒 Last seen: {_esc(record.get('last_seen', '—'))}"
        )

    chunk = ""
    for line in lines:
        if len(chunk) + len(line) + 2 > 3800:
            await update.effective_message.reply_text(chunk, parse_mode="HTML")
            chunk = ""
        chunk += line + "\n"
    if chunk:
        await update.effective_message.reply_text(chunk, parse_mode="HTML")
    return ConversationHandler.END


async def id_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id if update.effective_user else "?"
    chat_id = update.effective_chat.id if update.effective_chat else "?"
    await update.effective_message.reply_text(f"User ID: {user_id}\nChat ID: {chat_id}")


async def ping_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text("Pong! 🏓 Bot alive.")


async def fallback_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "👉 Like: /like IND 123456789\n"
        "📄 Add account: send a .dat file or /jwt JWT\n"
        "ℹ️ /help"
    )


async def on_error(update, context: ContextTypes.DEFAULT_TYPE):
    logger.error("Bot error: %s", context.error)


async def post_init(app: Application) -> None:
    run_ms = int(os.environ.get("RUN_MS", "0") or "0")
    if run_ms <= 0:
        return

    async def stopper():
        await asyncio.sleep(run_ms / 1000)
        logger.info("RUN_MS reached, stopping bot gracefully...")
        await app.stop()

    app.create_task(stopper())


def main():
    token = os.environ.get("BOT_TOKEN", "").strip()
    if not token:
        logger.error("Missing BOT_TOKEN environment variable.")
        sys.exit(1)
    if not admin_ids():
        logger.warning("ADMIN_ID not set. Admin commands will be disabled.")

    app = Application.builder().token(token).post_init(post_init).build()

    add_conversation = ConversationHandler(
        entry_points=[
            CommandHandler("jwt", jwt_cmd),
            MessageHandler(filters.Document.ALL, receive_add_file),
        ],
        states={
            ADD_SERVER: [
                CallbackQueryHandler(cb_add_server, pattern=r"^add:[A-Z]+$"),
                MessageHandler(filters.Document.ALL, receive_add_file),
                CommandHandler("jwt", jwt_cmd),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel), CommandHandler("start", start)],
        allow_reentry=True,
    )

    app.add_handler(add_conversation)
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("like", like_cmd))
    app.add_handler(CommandHandler("acc", acc_cmd))
    app.add_handler(CommandHandler("users", users_cmd))
    app.add_handler(CommandHandler("id", id_cmd))
    app.add_handler(CommandHandler("ping", ping_cmd))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, fallback_text))
    app.add_error_handler(on_error)

    logger.info("Starting centralized FF like bot (long polling)...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
