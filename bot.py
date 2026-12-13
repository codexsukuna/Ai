import os
import re
import io
import json
import time
import uuid
import shutil
import sqlite3
import zipfile
import asyncio
import logging
from pathlib import Path
from urllib.parse import urlparse

import aiohttp
from dotenv import load_dotenv
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    InputFile
)
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, ContextTypes, filters
)

load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER_IDS = {int(x.strip()) for x in os.getenv("OWNER_IDS", "").split(",") if x.strip().isdigit()}
DATA_DIR = Path(os.getenv("DATA_DIR", "./data")).resolve()
MAX_DOWNLOAD_MB = int(os.getenv("MAX_DOWNLOAD_MB", "15"))
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "18"))
DB_PATH = DATA_DIR / "ink_ai.sqlite3"
MEDIA_DIR = DATA_DIR / "media"
EXPORT_DIR = DATA_DIR / "exports"
LOG_DIR = DATA_DIR / "logs"
for p in (MEDIA_DIR, EXPORT_DIR, LOG_DIR):
    p.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    handlers=[logging.StreamHandler(), logging.FileHandler(LOG_DIR / "bot.log")]
)
log = logging.getLogger("ink-ai")

def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS samples(
            id TEXT PRIMARY KEY, file_path TEXT NOT NULL, original_name TEXT,
            caption TEXT NOT NULL, source TEXT NOT NULL, media_type TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP, status TEXT DEFAULT 'queued'
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS events(
            id INTEGER PRIMARY KEY AUTOINCREMENT, event TEXT, details TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS settings(
            key TEXT PRIMARY KEY, value TEXT
        )""")

def log_event(event, details=""):
    with db() as con:
        con.execute("INSERT INTO events(event,details) VALUES(?,?)", (event, details[:1000]))

def is_owner(update: Update) -> bool:
    uid = update.effective_user.id if update.effective_user else 0
    return uid in OWNER_IDS

def menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ Add image", callback_data="add_help"),
         InlineKeyboardButton("🔗 Add image URL", callback_data="url_help")],
        [InlineKeyboardButton("📚 Dataset", callback_data="dataset"),
         InlineKeyboardButton("📊 Statistics", callback_data="stats")],
        [InlineKeyboardButton("🧠 Model info", callback_data="modelinfo"),
         InlineKeyboardButton("🗜️ Export ZIP", callback_data="export")],
        [InlineKeyboardButton("ℹ️ Help", callback_data="help")]
    ])

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update):
        await update.message.reply_text("This INK AI bot is private. Ask its owner for access.")
        return
    await update.message.reply_text(
        "Welcome to INK AI\\n\\nSend me an image and then describe what it shows. "
        "I will store the image and your description in your private dataset.\\n\\n"
        "Use the buttons below to manage your dataset.",
        reply_markup=menu()
    )

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update):
        return
    await update.message.reply_text(
        "/start — main menu\\n"
        "/url — import an image from a direct URL\\n"
        "/stats — dataset statistics\\n"
        "/modelinfo — model/training status\\n"
        "/export — create and download a ZIP backup\\n\\n"
        "To add an image: send a photo or image document, then reply with a description. "
        "Example: 'A red bicycle parked beside a tree.'"
    )

async def button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if q.from_user.id not in OWNER_IDS:
        await q.edit_message_text("Private bot.")
        return
    key = q.data
    if key == "add_help":
        context.user_data["awaiting"] = "image"
        await q.edit_message_text("Send an image as a photo or image file. Then send its description.")
    elif key == "url_help":
        context.user_data["awaiting"] = "url"
        await q.edit_message_text("Send a direct image URL (https://...). I will download it and ask for a description.")
    elif key == "dataset":
        await show_dataset(q)
    elif key == "stats":
        await q.edit_message_text(stats_text(), reply_markup=menu())
    elif key == "modelinfo":
        await q.edit_message_text(model_text(), reply_markup=menu())
    elif key == "export":
        await q.edit_message_text("Creating your backup ZIP. Large datasets may take a little time...")
        await export_and_send(q.message.chat_id, q.from_user.id, context)
    else:
        await q.edit_message_text(
            "INK AI stores images and descriptions as a growing dataset. "
            "This starter package does not contain a trained image-understanding or image-generation model yet.",
            reply_markup=menu()
        )

async def show_dataset(q):
    with db() as con:
        rows = con.execute("SELECT id, original_name, caption, created_at FROM samples ORDER BY created_at DESC LIMIT 8").fetchall()
        count = con.execute("SELECT COUNT(*) FROM samples").fetchone()[0]
    if not rows:
        await q.edit_message_text("Your dataset is empty. Send an image to begin.", reply_markup=menu())
        return
    lines = [f"Dataset: {count} samples", ""]
    for r in rows:
        lines.append(f"• {r['id'][:8]} — {(r['caption'] or '')[:90]}")
    await q.edit_message_text("\\n".join(lines), reply_markup=menu())

def stats_text():
    with db() as con:
        total = con.execute("SELECT COUNT(*) FROM samples").fetchone()[0]
        queued = con.execute("SELECT COUNT(*) FROM samples WHERE status='queued'").fetchone()[0]
        size = sum(p.stat().st_size for p in MEDIA_DIR.rglob("*") if p.is_file())
    return (f"📊 INK AI Dataset\\n\\nImages stored: {total}\\n"
            f"Awaiting future training: {queued}\\n"
            f"Media storage used: {size / (1024*1024):.2f} MB\\n"
            f"Training status: Not configured yet")

def model_text():
    return (
        "🧠 INK AI Model Information\\n\\n"
        "Model architecture: Not installed yet\\n"
        "Parameters: Not available yet\\n"
        "Checkpoint: None\\n"
        "Training: Not started\\n\\n"
        "Important: saving images and captions builds the dataset; it does not itself train a model. "
        "A real model architecture and training pipeline must be added and tested separately. "
        "This VPS (4 GB RAM, CPU-only) is suitable for data collection and tiny experiments, "
        "not a high-quality modern text-to-image model."
    )

async def save_media(update, context, file_id, original_name, media_type):
    tg_file = await context.bot.get_file(file_id)
    ext = Path(original_name or "").suffix.lower()
    if ext not in {".jpg", ".jpeg", ".png", ".webp", ".bmp"}:
        ext = ".jpg" if media_type == "photo" else ".png"
    sample_id = uuid.uuid4().hex
    dest = MEDIA_DIR / f"{sample_id}{ext}"
    await tg_file.download_to_drive(custom_path=str(dest))
    context.user_data["pending_sample"] = {
        "id": sample_id, "path": str(dest), "name": original_name or dest.name,
        "source": "telegram", "media_type": media_type
    }
    await update.message.reply_text(
        "Image received and stored temporarily. Now send a short description of what it shows.\\n"
        "Example: 'A small brown dog sitting on green grass.'"
    )

async def photo_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update):
        return
    photo = update.message.photo[-1]
    await save_media(update, context, photo.file_id, "telegram_photo.jpg", "photo")

async def document_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update):
        return
    doc = update.message.document
    mime = (doc.mime_type or "").lower()
    if not mime.startswith("image/"):
        await update.message.reply_text("Please send an image file (JPG, PNG or WEBP), not another file type.")
        return
    if doc.file_size and doc.file_size > MAX_UPLOAD_MB * 1024 * 1024:
        await update.message.reply_text(f"File is too large. Current limit: {MAX_UPLOAD_MB} MB.")
        return
    await save_media(update, context, doc.file_id, doc.file_name or "image", "document")

async def text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update):
        return
    text = (update.message.text or "").strip()
    pending = context.user_data.get("pending_sample")
    if pending:
        if len(text) < 3:
            await update.message.reply_text("Please provide a little more detail about the image.")
            return
        with db() as con:
            con.execute(
                "INSERT INTO samples(id,file_path,original_name,caption,source,media_type) VALUES(?,?,?,?,?,?)",
                (pending["id"], pending["path"], pending["name"], text, pending["source"], pending["media_type"])
            )
        context.user_data.pop("pending_sample", None)
        log_event("sample_added", pending["id"])
        await update.message.reply_text("✅ Image and description saved to your INK AI dataset.", reply_markup=menu())
        return
    mode = context.user_data.get("awaiting")
    if mode == "url":
        context.user_data["awaiting"] = None
        await import_url(update, context, text)
        return
    await update.message.reply_text("Use the menu, or send an image with a description.", reply_markup=menu())

async def import_url(update, context, url):
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        await update.message.reply_text("Please use a valid HTTPS direct image URL.")
        return
    max_bytes = MAX_DOWNLOAD_MB * 1024 * 1024
    timeout = aiohttp.ClientTimeout(total=35)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, allow_redirects=True) as resp:
                if resp.status != 200:
                    raise ValueError(f"HTTP status {resp.status}")
                ctype = resp.headers.get("Content-Type", "").lower()
                if not ctype.startswith("image/"):
                    raise ValueError("The URL did not return an image.")
                length = int(resp.headers.get("Content-Length", "0") or 0)
                if length and length > max_bytes:
                    raise ValueError("Image exceeds configured URL download limit.")
                sample_id = uuid.uuid4().hex
                suffix = ".jpg"
                if "png" in ctype: suffix = ".png"
                elif "webp" in ctype: suffix = ".webp"
                elif "gif" in ctype: suffix = ".gif"
                dest = MEDIA_DIR / f"{sample_id}{suffix}"
                written = 0
                with open(dest, "wb") as f:
                    async for chunk in resp.content.iter_chunked(65536):
                        written += len(chunk)
                        if written > max_bytes:
                            f.close()
                            dest.unlink(missing_ok=True)
                            raise ValueError("Image exceeds configured URL download limit.")
                        f.write(chunk)
        context.user_data["pending_sample"] = {
            "id": sample_id, "path": str(dest), "name": Path(parsed.path).name or "url_image",
            "source": "url", "media_type": "image"
        }
        await update.message.reply_text("Image downloaded. Now send a description of what it shows.")
    except Exception as e:
        await update.message.reply_text(f"Could not import image: {str(e)[:250]}")

async def export_and_send(chat_id, user_id, context):
    stamp = time.strftime("%Y%m%d-%H%M%S")
    archive = EXPORT_DIR / f"INK_AI_backup_{stamp}.zip"
    # Export data, source files, DB, and media. Exclude secrets and existing exports.
    project_root = Path(__file__).resolve().parent
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as z:
        for folder in ("core", "training", "generation", "evaluation"):
            p = project_root / folder
            if p.exists():
                for f in p.rglob("*"):
                    if f.is_file(): z.write(f, f"project/{folder}/{f.relative_to(p)}")
        for name in ("bot.py", "requirements.txt", "README.md", ".env.example", "ink-ai.service"):
            p = project_root / name
            if p.exists(): z.write(p, f"project/{name}")
        for f in DATA_DIR.rglob("*"):
            if f.is_file() and EXPORT_DIR not in f.parents and f != archive:
                z.write(f, f"data/{f.relative_to(DATA_DIR)}")
        manifest = {
            "product": "INK AI starter dataset manager",
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "note": "This archive contains the dataset and starter application. It is not a trained AI model.",
            "sample_count": int(db_count())
        }
        z.writestr("BACKUP_MANIFEST.json", json.dumps(manifest, indent=2))
    size = archive.stat().st_size
    if size <= 48 * 1024 * 1024:
        with open(archive, "rb") as f:
            await context.bot.send_document(chat_id=chat_id, document=InputFile(f, filename=archive.name),
                                            caption=f"INK AI backup ready ({size/1024/1024:.1f} MB).")
    else:
        await context.bot.send_message(chat_id, f"Backup created on VPS: {archive.name} ({size/1024/1024:.1f} MB). "
                                                  "It is too large for a single Telegram document. "
                                                  "Use the VPS backup download instructions in README.")
    log_event("backup_created", archive.name)

def db_count():
    with db() as con:
        return con.execute("SELECT COUNT(*) FROM samples").fetchone()[0]

async def export_cmd(update, context):
    if not is_owner(update): return
    await update.message.reply_text("Creating backup...")
    await export_and_send(update.effective_chat.id, update.effective_user.id, context)

async def stats_cmd(update, context):
    if is_owner(update):
        await update.message.reply_text(stats_text(), reply_markup=menu())

async def modelinfo_cmd(update, context):
    if is_owner(update):
        await update.message.reply_text(model_text(), reply_markup=menu())

async def error_handler(update, context):
    log.exception("Unhandled bot error", exc_info=context.error)

def main():
    if not BOT_TOKEN:
        raise SystemExit("BOT_TOKEN is missing. Copy .env.example to .env and configure it.")
    if not OWNER_IDS:
        raise SystemExit("OWNER_IDS is missing. Put your numeric Telegram user ID in .env.")
    init_db()
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("url", lambda u, c: url_command(u, c)))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_handler(CommandHandler("modelinfo", modelinfo_cmd))
    app.add_handler(CommandHandler("export", export_cmd))
    app.add_handler(CallbackQueryHandler(button))
    app.add_handler(MessageHandler(filters.PHOTO, photo_handler))
    app.add_handler(MessageHandler(filters.Document.IMAGE, document_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_handler))
    app.add_error_handler(error_handler)
    log.info("INK AI bot starting")
    app.run_polling(drop_pending_updates=True)

async def url_command(update, context):
    if not is_owner(update): return
    context.user_data["awaiting"] = "url"
    await update.message.reply_text("Send a direct HTTPS image URL.")

if __name__ == "__main__":
    main()
