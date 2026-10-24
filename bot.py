import os
import re
import html
import asyncio
import tempfile
from pathlib import Path
import yt_dlp
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters
from telegram.constants import ParseMode, ChatAction

token = os.getenv("BOT_TOKEN", "")
max_size = 50 * 1024 * 1024
dl_dir = Path(tempfile.gettempdir()) / "ytbot"
dl_dir.mkdir(exist_ok=True)
per_page = 4

yt_re = re.compile(
    r"(https?://)?(www\.)?(m\.)?(youtube\.com/(watch\?v=|shorts/|embed/|v/)|youtu\.be/)[\w\-]{11}(\S*)?",
    re.IGNORECASE,
)
ansi_re = re.compile(r"\x1b\[[0-9;]*m")

cache = {}


def get_yt_url(text):
    m = yt_re.search(text)
    if not m:
        return None
    u = m.group(0)
    return u if u.startswith("http") else "https://" + u


def human_size(b):
    if not b:
        return "~"
    for u in ("Б", "КБ", "МБ", "ГБ"):
        if b < 1024:
            return f"{b:.1f} {u}"
        b /= 1024
    return f"{b:.1f} ТБ"


def human_time(sec):
    if not sec:
        return "—"
    h, r = divmod(int(sec), 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def make_bar(pct):
    n = max(0, min(10, int(10 * pct / 100)))
    return f"[{'█' * n}{'░' * (10 - n)}] {pct:.0f}%"


def get_info(url):
    opts = {"quiet": True, "no_warnings": True, "noplaylist": True}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.extract_info(url, download=False)
    except Exception as e:
        print(f"yt-dlp err: {e}")
        return None


def parse_fmts(info):
    vids = {}
    auds = []

    for f in info.get("formats", []):
        vc = f.get("vcodec", "none")
        ac = f.get("acodec", "none")
        h = f.get("height")
        sz = f.get("filesize") or f.get("filesize_approx")
        ext = f.get("ext", "")

        if vc == "none" and ac != "none":
            abr = f.get("abr") or 0
            if abr >= 64:
                auds.append({"id": f["format_id"], "abr": abr, "size": sz})
            continue

        if vc != "none" and h:
            k = f"{h}p"
            has_aud = ac != "none"
            score = (1000 if has_aud else 0) + (100 if ext == "mp4" else 0) + (sz or 0) / 1e6
            if k not in vids or score > vids[k]["score"]:
                vids[k] = {"id": f["format_id"], "h": h, "size": sz, "aud": has_aud, "score": score}

    sv = dict(sorted(vids.items(), key=lambda x: x[1]["h"], reverse=True))
    sa = sorted(auds, key=lambda x: x["abr"], reverse=True)[:3]
    return {"video": sv, "audio": sa}


def q_icon(h):
    return "🔵" if h >= 1080 else "🟢" if h >= 720 else "🟡" if h >= 480 else "🟠"


def get_kb(fmts, key, page):
    items = [{"t": "v", "lbl": k, "f": v} for k, v in fmts["video"].items()]
    items += [{"t": "a", "f": a} for a in fmts["audio"]]

    total = max(1, (len(items) + per_page - 1) // per_page)
    page = max(0, min(page, total - 1))
    chunk = items[page * per_page : (page + 1) * per_page]

    rows = [[InlineKeyboardButton("📺 Лучшее качество (авто)", callback_data=f"dl:best:{key}")]]

    for it in chunk:
        f = it["f"]
        if it["t"] == "v":
            mute = " 🔇" if not f["aud"] else ""
            txt = f"{q_icon(f['h'])} {it['lbl']}{mute}  💾 {human_size(f['size'])}"
            cb = f"dl:video:{f['id']}:{key}"
        else:
            txt = f"🎵 MP3 · {int(f['abr'])} kbps  💾 {human_size(f['size'])}"
            cb = f"dl:audio:{f['id']}:{key}"
        rows.append([InlineKeyboardButton(txt, callback_data=cb)])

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


async def start_cmd(upd: Update, ctx: ContextTypes.DEFAULT_TYPE):
    name = html.escape(upd.effective_user.first_name or "друг")
    await upd.message.reply_text(
        f"👋 <b>Привет, {name}!</b>\n\n"
        "🎬 Я бот,для установки видео из ютуба через ссылку\n"
        "Кидай ссылку и выбирай нужное качество.",
        parse_mode=ParseMode.HTML,
    )


async def help_cmd(upd: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await ctx.bot.send_message(
        chat_id=upd.effective_chat.id,
        text=(
            "ℹ️ <b>Справка</b>\n\n"
            "Лимит телеги на отправку через бота — <b>50 МБ</b>\n\n"
            "🔵 1080p+  🟢 720p  🟡 480p  🟠 360p-\n"
            "🔇 — дорожка без звука, но бот сам склеит ее с аудио\n\n"
            "Если видос большой и не пролезает — бери качество пониже."
        ),
        parse_mode=ParseMode.HTML,
    )


async def on_msg(upd: Update, ctx: ContextTypes.DEFAULT_TYPE):
    url = get_yt_url(upd.message.text or "")
    if not url:
        await upd.message.reply_text(
            "Скинь нормальную ссылку на YouTube 🎬\n"
            "Например: <code>https://youtu.be/dQw4w9WgXcQ</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    msg = await upd.message.reply_text("🔍 <b>Чекаю ссылку…</b>", parse_mode=ParseMode.HTML)
    await ctx.bot.send_chat_action(upd.message.chat_id, ChatAction.TYPING)

    loop = asyncio.get_running_loop()
    info = await loop.run_in_executor(None, get_info, url)
    if not info:
        await msg.edit_text("❌ Не вышло достать инфу о видео. Проверь ссылку.")
        return

    fmts = parse_fmts(info)
    mid = str(upd.message.message_id)
    cache[f"{upd.effective_user.id}:{mid}"] = {
        "url": url,
        "info": info,
        "fmts": fmts,
        "cid": upd.message.chat_id,
    }

    views = info.get("view_count")
    v_str = f"{views:,}".replace(",", " ") if views else "—"
    title = html.escape(info.get("title", "Без названия"))
    author = html.escape(info.get("channel") or info.get("uploader", "—"))

    cap = (
        f"🎬 <b>{title}</b>\n\n"
        f"👤 {author}\n"
        f"⏱ {human_time(info.get('duration'))}  👁 {v_str}\n\n"
        "⚙️ <b>Выбери качество:</b>"
    )
    kb = get_kb(fmts, mid, 0)
    await msg.delete()

    thumb = info.get("thumbnail")
    if thumb:
        try:
            await upd.message.reply_photo(photo=thumb, caption=cap, parse_mode=ParseMode.HTML, reply_markup=kb)
            return
        except Exception:
            pass

    await upd.message.reply_text(cap, parse_mode=ParseMode.HTML, reply_markup=kb)


async def on_cb(upd: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = upd.callback_query
    await q.answer()

    d = q.data
    uid = q.from_user.id

    if d == "noop":
        return

    if d == "cancel":
        await q.message.edit_reply_markup(reply_markup=None)
        return

    if d == "help":
        await help_cmd(upd, ctx)
        return

    if d.startswith("page:"):
        _, key, p = d.split(":", 2)
        s = cache.get(f"{uid}:{key}")
        if not s:
            await q.message.reply_text("❌ Кэш устарел, закинь ссылку еще раз.")
            return
        await q.message.edit_reply_markup(reply_markup=get_kb(s["fmts"], key, int(p)))
        return

    if not d.startswith("dl:"):
        return

    parts = d.split(":", 3)
    mode = parts[1]

    if mode in ("video", "audio"):
        fid, key = parts[2], parts[3]
    else:
        key, fid = parts[2], None

    s = cache.get(f"{uid}:{key}")
    if not s:
        await q.message.reply_text("❌ Кэш устарел, закинь ссылку еще раз.")
        return

    await q.message.edit_reply_markup(reply_markup=None)
    await process_dl(ctx.bot, s["cid"], s["url"], s["info"], mode, fid, int(key))


async def process_dl(bot, cid, url, info, mode, fid, reply_id):
    raw_title = info.get("title", "video")
    clean_name = re.sub(r'[<>:"/\\|?*]', "", raw_title).strip()[:50] or "video"
    tag = f"{cid}_{reply_id}_{re.sub(r'[^\w]', '', url[-11:])}"
    out_path = dl_dir / tag

    status = await bot.send_message(
        chat_id=cid,
        text=f"⏳ <b>Начинаю загрузку…</b>\n\n{make_bar(0)}",
        parse_mode=ParseMode.HTML,
        reply_to_message_id=reply_id,
    )

    if mode == "audio":
        opts = {
            "format": fid,
            "outtmpl": str(out_path) + ".%(ext)s",
            "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}],
        }
        kind = "audio"
    elif mode == "best":
        opts = {
            "format": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
            "merge_output_format": "mp4",
            "outtmpl": str(out_path) + ".%(ext)s",
        }
        kind = "video"
    else:
        opts = {
            "format": f"{fid}+bestaudio[ext=m4a]/bestaudio/{fid}+bestaudio/{fid}/best",
            "merge_output_format": "mp4",
            "outtmpl": str(out_path) + ".%(ext)s",
        }
        kind = "video"

    opts.update({"quiet": True, "no_warnings": True, "noplaylist": True})

    prog = {"pct": 0.0, "txt": ""}

    def hook(d):
        if d.get("status") != "downloading":
            return
        try:
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            done = d.get("downloaded_bytes", 0)
            if total:
                pct = (done / total) * 100
            else:
                raw_p = ansi_re.sub("", d.get("_percent_str", "0")).replace("%", "").strip()
                pct = float(raw_p)

            if abs(pct - prog["pct"]) < 5 and pct < 99:
                return

            spd = ansi_re.sub("", d.get("_speed_str", "—")).strip()
            eta = ansi_re.sub("", d.get("_eta_str", "—")).strip()
            prog["pct"] = pct
            prog["txt"] = f"⬇️ <b>Качаю…</b>\n\n{make_bar(pct)}\n\n🚀 {spd}  ⏱ {eta}"
        except Exception:
            pass

    opts["progress_hooks"] = [hook]
    target_file = None

    try:
        loop = asyncio.get_running_loop()
        task = loop.run_in_executor(None, lambda: yt_dlp.YoutubeDL(opts).download([url]))

        last_txt = ""
        while not task.done():
            await asyncio.sleep(2)
            if prog["txt"] and prog["txt"] != last_txt:
                last_txt = prog["txt"]
                try:
                    await status.edit_text(last_txt, parse_mode=ParseMode.HTML)
                except Exception:
                    pass
        await task

        for ext in ("mp4", "mp3", "mkv", "webm", "m4a"):
            p = Path(f"{out_path}.{ext}")
            if p.exists():
                target_file = p
                break

        if not target_file:
            target_file = next((f for f in dl_dir.iterdir() if f.name.startswith(tag)), None)

        if not target_file or not target_file.exists():
            await status.edit_text("❌ Файл куда-то пропал после скачивания.")
            return

        sz = target_file.stat().st_size
        if sz > max_size:
            await status.edit_text(
                f"❌ Файл весит {sz / 1024 / 1024:.1f} МБ (лимит бота 50 МБ). Выбери качество пониже.",
                parse_mode=ParseMode.HTML,
            )
            return

        await status.edit_text(f"⏳ <b>Отправляю в чат…</b>  💾 {human_size(sz)}", parse_mode=ParseMode.HTML)
        act = ChatAction.UPLOAD_VIDEO if kind == "video" else ChatAction.UPLOAD_VOICE
        await bot.send_chat_action(cid, act)

        cap_title = html.escape(raw_title[:100])
        with open(target_file, "rb") as f:
            if kind == "video":
                await bot.send_video(
                    chat_id=cid,
                    video=f,
                    filename=f"{clean_name}.mp4",
                    caption=f"✅ <b>{cap_title}</b>",
                    parse_mode=ParseMode.HTML,
                    duration=info.get("duration"),
                    width=info.get("width"),
                    height=info.get("height"),
                    supports_streaming=True,
                    reply_to_message_id=reply_id,
                    read_timeout=120,
                    write_timeout=120,
                )
            else:
                await bot.send_audio(
                    chat_id=cid,
                    audio=f,
                    filename=f"{clean_name}.mp3",
                    caption=f"✅ <b>{cap_title}</b>",
                    parse_mode=ParseMode.HTML,
                    title=raw_title[:64],
                    performer=info.get("channel") or info.get("uploader", ""),
                    duration=info.get("duration"),
                    reply_to_message_id=reply_id,
                    read_timeout=120,
                    write_timeout=120,
                )
        await status.delete()

    except Exception as e:
        print(f"dl error: {e}")
        err_msg = html.escape(str(e)[:150])
        try:
            await status.edit_text(f"❌ Ошибка: <code>{err_msg}</code>", parse_mode=ParseMode.HTML)
        except Exception:
            pass
    finally:
        for f in dl_dir.iterdir():
            if f.name.startswith(tag):
                f.unlink(missing_ok=True)


def run():
    if token == "YOUR_BOT_TOKEN_HERE":
        print("Задай BOT_TOKEN в переменных окружения или в коде")
        return

    app = Application.builder().token(token).concurrent_updates(True).build()
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CallbackQueryHandler(on_cb))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_msg))
    print("Бот запущен...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    run()

