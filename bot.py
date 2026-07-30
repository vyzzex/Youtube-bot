import os
import re
import asyncio
import logging
import tempfile
from pathlib import Path

import yt_dlp
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, InputFile
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters
from telegram.constants import ParseMode, ChatAction

logging.basicConfig(format="%(asctime)s | %(levelname)s | %(message)s", level=logging.INFO)
logger = logging.getLogger(__name__)

TOKEN = os.getenv("BOT_TOKEN", "YOUR_BOT_TOKEN_HERE")
MAX_SIZE = 100 * 1024 * 1024
DOWNLOAD_DIR = Path(tempfile.gettempdir()) / "ytbot"
DOWNLOAD_DIR.mkdir(exist_ok=True)
PAGE_SIZE = 4

YT_REGEX = re.compile(
    r"(https?://)?(www\.)?(youtube\.com/(watch\?v=|shorts/|embed/|v/)|youtu\.be/)[\w\-]{11}(\S*)?",
    re.IGNORECASE,
)

sessions: dict[str, dict] = {}


def find_yt_url(text: str) -> str | None:
    m = YT_REGEX.search(text)
    if not m:
        return None
    url = m.group(0)
    return url if url.startswith("http") else "https://" + url


def fmt_size(b: int | None) -> str:
    if not b:
        return "~"
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if b < 1024:
            return f"{b:.1f} {unit}"
        b /= 1024
    return f"{b:.1f} ТБ"


def fmt_duration(sec: int | None) -> str:
    if not sec:
        return "—"
    h, r = divmod(int(sec), 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def pbar(pct: float) -> str:
    n = int(10 * pct / 100)
    return f"[{'█' * n}{'░' * (10 - n)}] {pct:.0f}%"


def fetch_info(url: str) -> dict | None:
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "noplaylist": True}) as ydl:
            return ydl.extract_info(url, download=False)
    except yt_dlp.utils.DownloadError as e:
        logger.error(e)
        return None


def extract_formats(info: dict) -> dict:
    videos: dict = {}
    audios: list = []

    for f in info.get("formats", []):
        vcodec = f.get("vcodec", "none")
        acodec = f.get("acodec", "none")
        height = f.get("height")
        size = f.get("filesize") or f.get("filesize_approx")
        ext = f.get("ext", "")

        if vcodec == "none" and acodec != "none":
            abr = f.get("abr") or 0
            if abr >= 64:
                audios.append({"id": f["format_id"], "abr": abr, "size": size})
            continue

        if vcodec != "none" and height:
            key = f"{height}p"
            has_audio = acodec != "none"
            score = (1000 if has_audio else 0) + (100 if ext == "mp4" else 0) + (size or 0) / 1e6
            if key not in videos or score > videos[key]["score"]:
                videos[key] = {"id": f["format_id"], "height": height, "size": size, "has_audio": has_audio, "score": score}

    sorted_videos = dict(sorted(videos.items(), key=lambda x: x[1]["height"], reverse=True))
    sorted_audios = sorted(audios, key=lambda x: x["abr"], reverse=True)[:3]
    return {"video": sorted_videos, "audio": sorted_audios}


def q_emoji(h: int) -> str:
    return "🔵" if h >= 1080 else "🟢" if h >= 720 else "🟡" if h >= 480 else "🟠"


def build_keyboard(formats: dict, key: str, page: int) -> InlineKeyboardMarkup:
    items = [{"kind": "video", "label": lbl, "fmt": f} for lbl, f in formats["video"].items()]
    items += [{"kind": "audio", "fmt": f} for f in formats["audio"]]

    total = max(1, (len(items) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, total - 1))
    chunk = items[page * PAGE_SIZE: page * PAGE_SIZE + PAGE_SIZE]

    rows = [[InlineKeyboardButton("📺 Лучшее качество (авто)", callback_data=f"dl:best:{key}")]]

    for item in chunk:
        f = item["fmt"]
        if item["kind"] == "video":
            label = f"{q_emoji(f['height'])} {item['label']}{' 🔇' if not f['has_audio'] else ''}  💾 {fmt_size(f['size'])}"
            cb = f"dl:video:{f['id']}:{key}"
        else:
            label = f"🎵 MP3 · {int(f['abr'])} kbps  💾 {fmt_size(f['size'])}"
            cb = f"dl:audio:{f['id']}:{key}"
        rows.append([InlineKeyboardButton(label, callback_data=cb)])

    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀️ Назад", callback_data=f"page:{key}:{page - 1}"))
    if page < total - 1:
        nav.append(InlineKeyboardButton("Далее ▶️", callback_data=f"page:{key}:{page + 1}"))
    if nav:
        rows.append(nav)
    if total > 1:
        rows.append([InlineKeyboardButton(f"{page + 1} / {total}", callback_data="noop")])

    rows.append([InlineKeyboardButton("🚫 Отмена", callback_data="cancel")])
    return InlineKeyboardMarkup(rows)


async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        f"👋 <b>Привет, {update.effective_user.first_name}!</b>\n\n"
        "🎬 Скачиваю видео с YouTube прямо в Telegram.\n\n"
        "Просто пришли ссылку — и выбери качество.",
        parse_mode=ParseMode.HTML,
    )


async def cmd_help(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    await ctx.bot.send_message(
        chat_id=update.effective_chat.id,
        text=(
            "ℹ️ <b>Справка</b>\n\n"
            f"Максимальный размер файла — <b>50 МБ</b> (лимит Telegram)\n\n"
            "🔵 1080p+  🟢 720p  🟡 480p  🟠 360p-\n"
            "🔇 — нет встроенного звука, будет добавлен автоматически\n\n"
            "Если файл не лезет — выбери качество пониже ⭐"
        ),
        parse_mode=ParseMode.HTML,
    )


async def handle_message(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    url = find_yt_url(update.message.text or "")
    if not url:
        await update.message.reply_text(
            "Пришли ссылку на YouTube-видео 🎬\n\n"
            "Пример: <code>https://youtu.be/dQw4w9WgXcQ</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    status = await update.message.reply_text("🔍 <b>Получаю информацию…</b>", parse_mode=ParseMode.HTML)
    await ctx.bot.send_chat_action(update.message.chat_id, ChatAction.TYPING)

    info = await asyncio.get_event_loop().run_in_executor(None, fetch_info, url)
    if not info:
        await status.edit_text("❌ Не удалось получить информацию о видео. Проверь ссылку.")
        return

    formats = extract_formats(info)
    session_key = f"{update.effective_user.id}:{update.message.message_id}"
    sessions[session_key] = {"url": url, "info": info, "formats": formats, "chat_id": update.message.chat_id}

    url_key = str(update.message.message_id)
    views = info.get("view_count")
    caption = (
        f"🎬 <b>{info.get('title', '—')}</b>\n\n"
        f"👤 {info.get('channel') or info.get('uploader', '—')}\n"
        f"⏱ {fmt_duration(info.get('duration'))}  "
        f"👁 {f'{views:,}'.replace(',', ' ') if views else '—'}\n\n"
        "⚙️ <b>Выбери формат:</b>"
    )
    keyboard = build_keyboard(formats, url_key, 0)
    await status.delete()

    if info.get("thumbnail"):
        try:
            await update.message.reply_photo(photo=info["thumbnail"], caption=caption, parse_mode=ParseMode.HTML, reply_markup=keyboard)
            return
        except Exception:
            pass

    await update.message.reply_text(caption, parse_mode=ParseMode.HTML, reply_markup=keyboard)


async def handle_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    data = query.data
    uid = query.from_user.id

    if data == "noop":
        return

    if data == "cancel":
        await query.message.edit_reply_markup(reply_markup=None)
        return

    if data == "help":
        await cmd_help(update, ctx)
        return

    if data.startswith("page:"):
        _, url_key, p = data.split(":", 2)
        s = sessions.get(f"{uid}:{url_key}")
        if not s:
            await query.message.reply_text("❌ Сессия истекла, пришли ссылку заново.")
            return
        await query.message.edit_reply_markup(reply_markup=build_keyboard(s["formats"], url_key, int(p)))
        return

    if not data.startswith("dl:"):
        return

    parts = data.split(":", 3)
    _, dl_type, *rest = parts

    if dl_type in ("video", "audio"):
        fmt_id, url_key = rest[0], rest[1]
    else:
        url_key, fmt_id = rest[0], None

    s = sessions.get(f"{uid}:{url_key}")
    if not s:
        await query.message.reply_text("❌ Сессия истекла, пришли ссылку заново.")
        return

    await query.message.edit_reply_markup(reply_markup=None)
    await download_and_send(ctx.bot, s["chat_id"], s["url"], s["info"], dl_type, fmt_id, query.message.message_id)


async def download_and_send(bot, chat_id: int, url: str, info: dict, dl_type: str, fmt_id: str | None, reply_to: int) -> None:
    title = info.get("title", "video")
    safe_title = re.sub(r'[<>:"/\\|?*]', "", title)[:50]
    out = DOWNLOAD_DIR / f"{chat_id}_{re.sub(r'[^\\w]', '', url[-12:])}"

    status = await bot.send_message(chat_id=chat_id, text=f"⏳ <b>Скачиваю…</b>\n\n{pbar(0)}", parse_mode=ParseMode.HTML, reply_to_message_id=reply_to)

    if dl_type == "audio":
        opts = {
            "format": fmt_id,
            "outtmpl": str(out) + ".%(ext)s",
            "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}],
        }
        send_as = "audio"
    elif dl_type == "best":
        opts = {
            "format": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
            "merge_output_format": "mp4",
            "outtmpl": str(out) + ".%(ext)s",
        }
        send_as = "video"
    else:
        opts = {
            "format": f"{fmt_id}+bestaudio[ext=m4a]/bestaudio/{fmt_id}+bestaudio/best",
            "merge_output_format": "mp4",
            "outtmpl": str(out) + ".%(ext)s",
        }
        send_as = "video"

    opts.update({"quiet": True, "no_warnings": True, "noplaylist": True})

    progress: dict = {"pct": 0.0, "text": ""}

    def on_progress(d: dict) -> None:
        if d["status"] != "downloading":
            return
        try:
            pct = float(d.get("_percent_str", "0%").replace("%", "").strip())
            if abs(pct - progress["pct"]) < 5 and pct < 99:
                return
            progress["pct"] = pct
            progress["text"] = f"⬇️ <b>Скачиваю…</b>\n\n{pbar(pct)}\n\n🚀 {d.get('_speed_str', '—')}  ⏱ {d.get('_eta_str', '—')}"
        except (ValueError, AttributeError):
            pass

    opts["progress_hooks"] = [on_progress]

    try:
        loop = asyncio.get_event_loop()
        task = asyncio.create_task(loop.run_in_executor(None, lambda: yt_dlp.YoutubeDL(opts).download([url])))

        while not task.done():
            await asyncio.sleep(2)
            if progress["text"]:
                try:
                    await status.edit_text(progress["text"], parse_mode=ParseMode.HTML)
                except Exception:
                    pass
        await task

    except Exception as e:
        logger.error(e)
        await status.edit_text(f"❌ Ошибка: <code>{str(e)[:200]}</code>", parse_mode=ParseMode.HTML)
        return

    dl_file = next((Path(str(out) + f".{ext}") for ext in ("mp4", "mkv", "webm", "mp3", "m4a") if Path(str(out) + f".{ext}").exists()), None)
    if not dl_file:
        dl_file = next((f for f in DOWNLOAD_DIR.iterdir() if f.name.startswith(out.name)), None)

    if not dl_file or not dl_file.exists():
        await status.edit_text("❌ Файл не найден после скачивания.")
        return

    size = dl_file.stat().st_size
    if size > MAX_SIZE:
        await status.edit_text(f"❌ Файл слишком большой ({size / 1024 / 1024:.1f} МБ). Выбери качество пониже ⭐", parse_mode=ParseMode.HTML)
        dl_file.unlink(missing_ok=True)
        return

    await status.edit_text(f"⏳ <b>Загружаю в Telegram…</b>  💾 {fmt_size(size)}", parse_mode=ParseMode.HTML)
    await bot.send_chat_action(chat_id, ChatAction.UPLOAD_VIDEO if send_as == "video" else ChatAction.UPLOAD_DOCUMENT)

    try:
        with open(dl_file, "rb") as fh:
            if send_as == "video":
                await bot.send_video(
                    chat_id=chat_id,
                    video=InputFile(fh, filename=f"{safe_title}.mp4"),
                    caption=f"✅ <b>{title[:100]}</b>",
                    parse_mode=ParseMode.HTML,
                    duration=info.get("duration"),
                    width=info.get("width"),
                    height=info.get("height"),
                    supports_streaming=True,
                    reply_to_message_id=reply_to,
                )
            else:
                await bot.send_audio(
                    chat_id=chat_id,
                    audio=InputFile(fh, filename=f"{safe_title}.mp3"),
                    caption=f"✅ <b>{title[:100]}</b>",
                    parse_mode=ParseMode.HTML,
                    title=title[:64],
                    performer=info.get("channel") or info.get("uploader", ""),
                    duration=info.get("duration"),
                    reply_to_message_id=reply_to,
                )
        await status.delete()
    except Exception as e:
        logger.error(e)
        await status.edit_text(f"❌ Не удалось отправить: <code>{str(e)[:150]}</code>", parse_mode=ParseMode.HTML)
    finally:
        dl_file.unlink(missing_ok=True)


def main() -> None:
    if TOKEN == "YOUR_BOT_TOKEN_HERE":
        print("Укажи BOT_TOKEN")
        return

    app = Application.builder().token(TOKEN).concurrent_updates(True).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CallbackQueryHandler(handle_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()

