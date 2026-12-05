# Python - bot.py - Free Fire like Telegram bot (upload token file at /start)
import asyncio
import html
import json
import logging
import os
import sys

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

import ff_like

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("ff-like-bot")
logging.getLogger("httpx").setLevel(logging.WARNING)

WATERMARK = os.environ.get("BOT_WATERMARK", "@CUTEXORA")
UPLOAD, UID = range(2)

# user_id -> {"server": "IND", "tokens": [{"token": "..."}]}
USER_TOKENS = {}


# ---------------- helpers ----------------

def detect_server(file_name):
    n = (file_name or "").lower()
    for code in ("sac", "ind", "br", "bd", "us", "na"):
        if f"_{code}" in n or f"-{code}" in n or n.startswith(code) or f"{code}." in n:
            return code.upper()
    return "IND"


def normalize_tokens(data):
    out = []

    def add(item):
        if isinstance(item, str):
            if item.strip():
                out.append({"token": item.strip()})
        elif isinstance(item, dict):
            token = item.get("token") or item.get("access_token") or item.get("accessToken")
            if isinstance(token, str) and token.strip():
                out.append({"token": token.strip()})

    if isinstance(data, list):
        for item in data:
            add(item)
    elif isinstance(data, dict):
        handled = False
        for key in ("tokens", "token_list", "data"):
            if isinstance(data.get(key), list):
                for item in data[key]:
                    add(item)
                handled = True
                break
        if not handled:
            add(data)

    seen = set()
    unique = []
    for t in out:
        if t["token"] not in seen:
            seen.add(t["token"])
            unique.append(t)
    return unique


def progress_text(server, uid, pct):
    filled = max(0, min(10, pct // 10))
    bar = "█" * filled + "░" * (10 - filled)
    return (
        "⚡ <b>𝗣𝗥𝗢𝗖𝗘𝗦𝗦𝗜𝗡𝗚 𝗟𝗜𝗞𝗘𝗦...</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"🌍 <b>Region:</b> {server}\n"
        f"🆔 <b>UID:</b> {uid}\n\n"
        f"<code>[{bar}]</code>  <b>{pct}%</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"💧 {WATERMARK}"
    )


def build_result(header, name, server, uid, base, added, after):
    return (
        f"{header}\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 <b>ɴᴀᴍᴇ:</b> {name}\n"
        f"🌍 <b>ʀᴇɢɪᴏɴ:</b> {server}\n"
        f"🆔 <b>ᴜɪᴅ:</b> {uid}\n\n"
        f"📊 <b>ʟɪᴋᴇꜱ ʙᴇꜰᴏʀᴇ:</b> {base}\n"
        f"➕ <b>ʟɪᴋᴇꜱ ᴀᴅᴅᴇᴅ:</b> {added}\n"
        f"📊 <b>ʟɪᴋᴇꜱ ᴀꜰᴛᴇʀ:</b> {after}\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"💧 {WATERMARK}"
    )


def build_error(detail):
    return (
        "❌ <b>ʀᴇQᴜᴇꜱᴛ ꜰᴀɪʟᴇᴅ</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"{detail}\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"💧 {WATERMARK}"
    )


# ---------------- conversation ----------------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    user = update.effective_user
    USER_TOKENS.pop(user.id if user else 0, None)
    name = html.escape(user.first_name or "Player") if user else "Player"
    await update.effective_message.reply_text(
        f"👋 <b>Welcome, {name}!</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "🔥 <b>FREE FIRE LIKE BOT</b>\n"
        "✅ 100% FREE • Fast • Private & Group\n\n"
        "📄 <b>Apna token file bhejo</b> (document)\n"
        "<i>jaise: token_ind.json, token_br.json</i>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"💧 {WATERMARK}",
        parse_mode="HTML",
    )
    return UPLOAD


async def receive_token_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    doc = message.document

    if doc is None:
        await message.reply_text("❌ JSON token file (document) bhejo, text nahi.")
        return UPLOAD

    if doc.file_size and doc.file_size > 20 * 1024 * 1024:
        await message.reply_text("❌ File bahut badi hai (max 20MB).")
        return UPLOAD

    try:
        tg_file = await doc.get_file()
        raw = await tg_file.download_as_bytearray()
        parsed = json.loads(bytes(raw).decode("utf-8"))
    except Exception as exc:
        logger.warning("token file parse failed: %s", exc)
        await message.reply_text("❌ File padhi nahi gayi / invalid JSON. Dobara bhejo.")
        return UPLOAD

    tokens = normalize_tokens(parsed)
    if not tokens:
        await message.reply_text("❌ File me koi valid token nahi mila. Dobara check karo.")
        return UPLOAD

    server = detect_server(doc.file_name)
    context.user_data["server"] = server
    context.user_data["tokens"] = tokens
    USER_TOKENS[update.effective_user.id] = {"server": server, "tokens": tokens}

    await message.reply_text(
        f"✅ <b>{len(tokens)} tokens loaded</b> ({server})\n\n"
        "🆔 <b>Ab Game UID bhejo</b>\n"
        "<i>Sirf numbers (e.g. 3560222916)</i>",
        parse_mode="HTML",
    )
    return UID


async def remind_upload(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "📄 JSON token file (document) bhejo — text nahi.\n/cancel se ruk sakte ho."
    )
    return UPLOAD


async def receive_uid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    uid = (message.text or "").strip()

    if not uid.isdigit() or not (5 <= len(uid) <= 15):
        await message.reply_text("❌ Invalid UID! Sirf 5-15 digit numbers bhejo.")
        return UID

    tokens = context.user_data.get("tokens")
    server = context.user_data.get("server")
    if not tokens or not server:
        await message.reply_text("🔄 Session expire ho gaya. /start karo dobara.")
        return ConversationHandler.END

    await process_like(message, server, uid, tokens)
    return ConversationHandler.END


async def process_like(message, server, uid, tokens):
    status_msg = await message.reply_text(
        progress_text(server, uid, 0), parse_mode="HTML"
    )

    api_task = asyncio.create_task(ff_like.give_likes(uid, server, tokens))

    for pct in range(10, 101, 10):
        await asyncio.sleep(0.62)
        try:
            await status_msg.edit_text(
                progress_text(server, uid, pct), parse_mode="HTML"
            )
        except Exception:
            pass

    try:
        data = await api_task
    except Exception as exc:
        logger.exception("like processing failed")
        await status_msg.edit_text(
            build_error("❌ Like failed: " + html.escape(str(exc))), parse_mode="HTML"
        )
        return

    player_name = html.escape(str(data.get("PlayerNickname") or f"UID-{uid}"))
    base = int(data.get("LikesbeforeCommand", 0) or 0)
    added = int(data.get("LikesGivenByAPI", 0) or 0)
    after = int(data.get("LikesafterCommand", base + added) or 0)

    header = (
        "✅ 𝗟𝗜𝗞𝗘 𝗦𝗘𝗡𝗗 𝗦𝗨𝗖𝗖𝗘𝗦𝗦𝗙𝗨𝗟!"
        if str(data.get("status")) == "1"
        else "⚠️ 𝗔𝗟𝗥𝗘𝗔𝗗𝗬 𝗟𝗜𝗞𝗘 𝗦𝗘𝗡𝗧!"
    )

    await status_msg.edit_text(
        build_result(header, player_name, server, uid, base, added, after)
        + "\n\n🔄 <i>Dobara like ke liye /start bhejo.</i>",
        parse_mode="HTML",
    )


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.effective_message.reply_text(
        "❌ Cancelled. /start bhejo dobara shuru karne ke liye."
    )
    return ConversationHandler.END


# ---------------- misc commands ----------------

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "🔥 <b>How to use</b>\n"
        "1️⃣ /start\n"
        "2️⃣ token json file bhejo (token_ind.json)\n"
        "3️⃣ Game UID bhejo\n"
        "4️⃣ likes aa jayenge 🎉\n\n"
        "/cancel - cancel\n"
        f"💧 {WATERMARK}",
        parse_mode="HTML",
    )


async def id_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id if update.effective_user else "?"
    chat_id = update.effective_chat.id if update.effective_chat else "?"
    await update.effective_message.reply_text(f"User ID: {user_id}\nChat ID: {chat_id}")


async def ping_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text("Pong! 🏓 Bot alive.")


async def fallback_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text("👉 /start bhejo shuru karne ke liye.")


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

    app = Application.builder().token(token).post_init(post_init).build()

    conversation = ConversationHandler(
        entry_points=[CommandHandler("start", start), CommandHandler("like", start)],
        states={
            UPLOAD: [
                MessageHandler(filters.Document.ALL, receive_token_file),
                MessageHandler(filters.TEXT & ~filters.COMMAND, remind_upload),
            ],
            UID: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_uid),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel), CommandHandler("start", start)],
        allow_reentry=True,
    )

    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("id", id_cmd))
    app.add_handler(CommandHandler("ping", ping_cmd))
    app.add_handler(conversation)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, fallback_text))
    app.add_error_handler(on_error)

    logger.info("Starting FF like bot (long polling)...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
