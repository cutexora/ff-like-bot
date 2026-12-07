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
        lines.append(f"{info['flag']} <b>/{code}</b> - {info['name']}")
    return "\n".join(lines)


def welcome_text(name: str) -> str:
    return (
        f"👋 <b>Welcome, {_esc(name)}!</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "🔥 <b>FREE FIRE LIKE BOT</b>\n"
        "✅ 100% FREE • Fast • Private & Group\n\n"
        + server_lines()
        + "\n\n👇 Server button dabao ya command bhejo.\n"
        "🆔 Uske baad Game UID (numbers only) bhejo.\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"💧 {WATERMARK}"
    )


def ask_uid_text(server: str) -> str:
    info = token_engine.SERVER_INFO[server]
    return (
        "🆔 <b>Ab Game UID bhejo</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"🌍 <b>Server:</b> {info['flag']} {server} - {info['name']}\n"
        "<i>Sirf numbers bhejo. Game UID, account UID nahi.</i>"
    )


def busy_text(admin: bool = False) -> str:
    if admin:
        return (
            "⚠️ <b>Is server ke liye token nahi hai.</b>\n"
            "Admin /token ya /uid_pass se token add karo."
        )
    return (
        "⚠️ <b>Ye server abhi available nahi hai.</b>\n"
        "Thodi der baad try karo ya dusra server chuno."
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
    name = update.effective_user.first_name if update.effective_user else "Player"
    await update.effective_message.reply_text(
        welcome_text(name),
        parse_mode="HTML",
        reply_markup=server_keyboard(),
    )
    return LIKE_SERVER


async def like_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    args = context.args or []
    if len(args) >= 2:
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
                "❌ Invalid UID. Sirf 5-15 digit numbers bhejo.\n"
                "Example: <code>/like IND 123456789</code>",
                parse_mode="HTML",
            )
            return ConversationHandler.END
        refresh_tokens()
        tokens = TOKENS.get(server) or []
        if not tokens:
            await update.effective_message.reply_text(busy_text(is_admin(update)), parse_mode="HTML")
            return ConversationHandler.END
        context.user_data.clear()
        remember_user(update, server=server)
        await process_like(update, server, uid, tokens)
        return ConversationHandler.END

    if len(args) == 1:
        try:
            server = token_engine.normalize_server(args[0])
        except token_engine.TokenError:
            await update.effective_message.reply_text(
                "❌ Usage: <code>/like IND 123456789</code>",
                parse_mode="HTML",
            )
            return ConversationHandler.END
        context.user_data.clear()
        remember_user(update)
        return await select_like_server(update, context, server)

    if not is_admin(update):
        remember_user(update)
        await update.effective_message.reply_text(
            "⚡ <b>Quick Like:</b> <code>/like IND 123456789</code>\n"
            "🌍 Ya server command bhejo, jaise /IND ya /BR.\n"
            "Phir Game UID bhejo.",
            parse_mode="HTML",
            reply_markup=server_keyboard(),
        )
        return LIKE_SERVER
    context.user_data.clear()
    remember_user(update)
    await update.effective_message.reply_text(
        "👑 <b>Admin Like</b>\n"
        "⚡ Quick: <code>/like IND 123456789</code>\n"
        "🌍 Ya server chuno, phir Game UID bhejo.",
        parse_mode="HTML",
        reply_markup=server_keyboard(admin=True),
    )
    return LIKE_SERVER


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
        await message.reply_text("❌ Invalid UID. Sirf 5-15 digit numbers bhejo.")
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
        header = "✅ 𝗟𝗜𝗞𝗘 𝗦𝗘𝗡𝗗 𝗦𝗨𝗖𝗖𝗘𝗦𝗦𝗙𝗨𝗟!"
    elif status == "4":
        header = "❌ 𝗣𝗥𝗢𝗙𝗜𝗟𝗘 𝗖𝗛𝗘𝗖𝗞 𝗙𝗔𝗜𝗟𝗘𝗗!"
    else:
        header = "⚠️ 𝗟𝗜𝗞𝗘 𝗡𝗔𝗛𝗜 𝗟𝗔𝗚𝗔!"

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
        diagnostics += "\n<i>UID/server galat ho sakta hai, ya token expired hai.</i>"
    elif status == "2" and int(data.get("api_ok", 0) or 0) == 0:
        diagnostics += "\n<i>Like request fail hui; token/region check karo.</i>"
    elif status == "2":
        diagnostics += "\n<i>Is account ne is UID ko aaj pehle hi like diya hai.</i>"

    remember_user(update, server=server, uid=uid, likes=added, count_use=True)
    await status_msg.edit_text(
        build_result(header, player_name, server, uid, base, added, after)
        + diagnostics
        + "\n\n🔄 <i>Naya UID try karo ya /like IND UID bhejo.</i>",
        parse_mode="HTML",
    )


async def token_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.effective_message.reply_text("❌ Ye command sirf admin ke liye hai.")
        return ConversationHandler.END
    context.user_data.clear()
    context.user_data["admin_mode"] = "token"
    await update.effective_message.reply_text(
        "📄 <b>Token add karo</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "1️⃣ Token JSON file document bhejo\n"
        "2️⃣ Ya guest UID/password bhejo:\n"
        "<code>8529908641,CUTEXORA-WQSAHYBK73C6VGO62S6C7X</code>\n"
        "3️⃣ <code>.dat</code> / <code>guest.json</code> file bhi chalegi\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "Uske baad bot server choose karne ko bolega.",
        parse_mode="HTML",
    )
    return ADMIN_INPUT


async def uid_pass_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.effective_message.reply_text("❌ Ye command sirf admin ke liye hai.")
        return ConversationHandler.END
    context.user_data.clear()
    context.user_data["admin_mode"] = "uidpass"
    await update.effective_message.reply_text(
        "🔑 <b>Guest UID + Password bhejo</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "Format:\n"
        "<code>guest_uid,guest_password</code>\n\n"
        "Example:\n"
        "<code>8529908641,CUTEXORA-WQSAHYBK73C6VGO62S6C7X</code>\n\n"
        "<i>Ye Game/Account UID nahi hai. Guest UID hai.</i>\n"
        "Ya <code>.dat</code> / <code>guest.json</code> file bhejo.",
        parse_mode="HTML",
    )
    return ADMIN_INPUT


async def receive_admin_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.effective_message.reply_text("❌ Ye sirf admin ke liye hai.")
        return ConversationHandler.END

    message = update.effective_message
    doc = message.document
    if doc is None:
        await message.reply_text("❌ File document ke roop me bhejo.")
        return ADMIN_INPUT
    if doc.file_size and doc.file_size > 20 * 1024 * 1024:
        await message.reply_text("❌ File bahut badi hai (max 20MB).")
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
        await message.reply_text("❌ File padhi nahi gayi. Dobara bhejo.")
        return ADMIN_INPUT

    mode = context.user_data.get("admin_mode", "token")
    if mode == "uidpass" and parsed.get("kind") != "guest":
        await message.reply_text("❌ Guest UID/password file chahiye, token file nahi.")
        return ADMIN_INPUT

    context.user_data["pending_upload"] = parsed
    context.user_data["admin_mode"] = mode
    await message.reply_text(
        "🌍 <b>Ye data kis server ka hai?</b>\nServer choose karo:",
        parse_mode="HTML",
        reply_markup=server_keyboard(admin=True, prefix="tserver"),
    )
    return TOKEN_SERVER


async def receive_admin_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.effective_message.reply_text("❌ Ye sirf admin ke liye hai.")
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
        "🌍 <b>Ye data kis server ka hai?</b>\nServer choose karo:",
        parse_mode="HTML",
        reply_markup=server_keyboard(admin=True, prefix="tserver"),
    )
    return TOKEN_SERVER


async def cb_token_server(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not is_admin(update):
        await query.edit_message_text("❌ Ye sirf admin ke liye hai.")
        return ConversationHandler.END

    server = (query.data or "").split(":", 1)[-1].upper()
    try:
        server = token_engine.normalize_server(server)
    except token_engine.TokenError:
        await query.edit_message_text("❌ Invalid server.")
        return ConversationHandler.END

    parsed = context.user_data.get("pending_upload")
    if not parsed:
        await query.edit_message_text("❌ Session expire. /token dobara bhejo.")
        return ConversationHandler.END

    if parsed.get("kind") == "guest":
        await query.edit_message_text(
            f"⏳ <b>Guest se token bana raha hoon...</b>\n🌍 {server}",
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
                "❌ <b>Token generate nahi hua.</b>\n"
                "UID/password check karo ya /token dobara bhejo.\n"
                f"<i>{_esc(str(exc))}</i>",
                parse_mode="HTML",
            )
            return ConversationHandler.END
    else:
        tokens = parsed.get("tokens") or []
        await query.edit_message_text(
            f"💾 <b>Token save kar raha hoon...</b>\n🌍 {server}",
            parse_mode="HTML",
        )

    try:
        path = token_engine.save_server_tokens(server, tokens)
    except Exception as exc:
        logger.warning("token save failed: %s", exc)
        await query.edit_message_text("❌ Token save nahi hua. Dobara try karo.", parse_mode="HTML")
        return ConversationHandler.END

    refresh_tokens()
    context.user_data.pop("pending_upload", None)
    context.user_data.pop("admin_mode", None)
    await query.edit_message_text(
        f"✅ <b>{len(tokens)} token saved</b>\n"
        f"🌍 Server: <b>{server}</b>\n"
        f"📄 File: <code>{path.name}</code>\n"
        "Ab users is server se like bhej sakte hain.",
        parse_mode="HTML",
    )
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.effective_message.reply_text("❌ Cancelled. /start bhejo dobara shuru karne ke liye.")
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
    if is_admin(update):
        text = (
            "👑 <b>Admin Help</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━\n"
            "/token - token file ya guest UID/pass add karo\n"
            "/uid_pass - guest UID + password se token banao\n"
            "/users - bot use karne wale sab users\n"
            "/acc - server wise accounts count\n"
            "/like - server choose karke like bhejo\n"
            "⚡ Quick: /like IND 123456789\n\n"
            + server_lines()
            + "\n\n🆔 /IND bhejo, phir Game UID bhejo.\n"
            "/cancel - cancel\n"
            f"💧 {WATERMARK}"
        )
    else:
        text = (
            "🔥 <b>How to use</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━\n"
            + server_lines()
            + "\n\n1️⃣ Server command bhejo, jaise /IND\n"
            "2️⃣ Game UID (numbers only) bhejo\n"
            "3️⃣ Likes aa jayenge\n\n"
            "/cancel - cancel\n"
            f"💧 {WATERMARK}"
        )
    await update.effective_message.reply_text(text, parse_mode="HTML")


async def acc_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.effective_message.reply_text("❌ Ye command sirf admin ke liye hai.")
        return ConversationHandler.END
    await update.effective_message.reply_text(build_account_summary(), parse_mode="HTML")
    return ConversationHandler.END


async def users_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.effective_message.reply_text("❌ Ye command sirf admin ke liye hai.")
        return ConversationHandler.END

    fresh = load_users()
    USERS.clear()
    USERS.update(fresh)
    if not USERS:
        await update.effective_message.reply_text("👥 Abhi tak koi user nahi aaya.")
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
        "👉 Server command bhejo, jaise /IND. /help se madad lo."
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
    server_handlers = [CommandHandler(code.lower(), server_command) for code in VALID_SERVERS]

    conversation = ConversationHandler(
        entry_points=[
            CommandHandler("start", start),
            CommandHandler("like", like_cmd),
            CommandHandler("token", token_cmd),
            CommandHandler("uid_pass", uid_pass_cmd),
            *server_handlers,
            CallbackQueryHandler(cb_like_server, pattern=r"^like:[A-Z]+$"),
            CallbackQueryHandler(cb_token_server, pattern=r"^tserver:[A-Z]+$"),
        ],
        states={
            LIKE_SERVER: [
                CallbackQueryHandler(cb_like_server, pattern=r"^like:[A-Z]+$"),
                *server_handlers,
            ],
            GAME_UID: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_uid),
                *server_handlers,
            ],
            ADMIN_INPUT: [
                MessageHandler(filters.Document.ALL, receive_admin_file),
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_admin_text),
            ],
            TOKEN_SERVER: [
                CallbackQueryHandler(cb_token_server, pattern=r"^tserver:[A-Z]+$"),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel), CommandHandler("start", start)],
        allow_reentry=True,
    )

    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("acc", acc_cmd))
    app.add_handler(CommandHandler("users", users_cmd))
    app.add_handler(CommandHandler("id", id_cmd))
    app.add_handler(CommandHandler("ping", ping_cmd))
    app.add_handler(conversation)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, fallback_text))
    app.add_error_handler(on_error)

    logger.info("Starting centralized FF like bot (long polling)...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
