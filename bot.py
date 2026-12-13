import asyncio
import math
import os
import re
import subprocess
from PIL import Image, ImageDraw
import yt_dlp
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# Token របស់ Bot
TOKEN = "8286034659:AAEc3xeBsxUGY_yKgR5mRcV04_FG_5gweuY"

# ប្រសិនបើមាន Local Bot API Server (សម្រាប់ផ្ញើវីដេអូធំជាង 50MB ដល់ 2GB) អាចដាក់ URL នៅទីនេះ ឧទាហរណ៍: "http://localhost:8081/bot"
LOCAL_BOT_API_URL = os.environ.get("LOCAL_BOT_API_URL", "").strip()

MAX_TG_FILE_SIZE = 50 * 1024 * 1024  # 50MB សម្រាប់ Bot API ធម្មតា


def menu_buttons() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📥 ដោនវីដេអូ (គាំទ្រ >50MB)", callback_data="act_dl")],
        [
            InlineKeyboardButton("✂️ កាត់វីដេអូជា Part", callback_data="act_split"),
            InlineKeyboardButton("🖼️ ធ្វើ Thumbnail", callback_data="act_thumb"),
        ],
        [InlineKeyboardButton("🔄 ត្រឡប់ទៅម៉ឺនុយដើម", callback_data="act_home")],
    ])


def clean_file(path: str | None):
    if path and os.path.exists(path):
        try:
            os.remove(path)
        except Exception:
            pass


def get_duration(path: str) -> float:
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        path,
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        return max(0.0, float(res.stdout.strip()))
    except ValueError:
        return 0.0


def parse_part_sec(text: str) -> int | None:
    s = text.strip().lower()
    if re.fullmatch(r"\d+", s):
        v = int(s)
        return v if v > 0 else None
    m1 = re.fullmatch(r"(\d+)\s*s", s)
    if m1:
        v = int(m1.group(1))
        return v if v > 0 else None
    m2 = re.fullmatch(r"(\d+)\s*m\s*(\d+)?\s*s?", s)
    if m2:
        tot = int(m2.group(1)) * 60 + int(m2.group(2) or 0)
        return tot if tot > 0 else None
    m3 = re.fullmatch(r"(\d+):(\d{1,2})", s)
    if m3:
        tot = int(m3.group(1)) * 60 + int(m3.group(2))
        return tot if tot > 0 else None
    return None


def download_video_any_size(url: str, out_path: str = "dl_big_video.mp4") -> str:
    clean_file(out_path)
    # មិនដាក់ max_filesize ដើម្បីអាចទាញវីដេអូធំជាង 50MB បាន
    ydl_opts = {
        "format": "best[ext=mp4]/bestvideo[ext=mp4]+bestaudio[ext=m4a]/best",
        "outtmpl": out_path,
        "noplaylist": True,
        "quiet": True,
        "merge_output_format": "mp4",
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([url])

    if not os.path.exists(out_path) or os.path.getsize(out_path) == 0:
        raise FileNotFoundError("ទាញយកវីដេអូមិនបានសម្រេចទេ។")
    return out_path


def compress_to_under_50mb(src_path: str, dst_path: str = "compressed_48mb.mp4") -> str:
    """បង្រួមវីដេអូឱ្យក្រោម 50MB ដើម្បីផ្ញើតាម Telegram Bot API ធម្មតាបាន"""
    clean_file(dst_path)
    dur = get_duration(src_path)
    if dur <= 0:
        dur = 60.0

    # គណនា target bitrate (bits per second) ឱ្យបានប្រមាណ 45MB
    target_total_bits = 45 * 8 * 1024 * 1024
    audio_bitrate = 128_000
    video_bitrate = max(250_000, int((target_total_bits / dur) - audio_bitrate))

    cmd = [
        "ffmpeg", "-y",
        "-i", src_path,
        "-vf", "scale=-2:720",
        "-c:v", "libx264",
        "-b:v", str(video_bitrate),
        "-preset", "fast",
        "-c:a", "aac",
        "-b:a", "128k",
        dst_path,
    ]
    subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
    return dst_path


def split_video_parts(src_path: str, part_sec: int) -> list[str]:
    dur = get_duration(src_path)
    if dur <= 0:
        raise ValueError("មិនអាចអានប្រវែងវីដេអូបានទេ។")

    total_parts = math.ceil(dur / part_sec)
    files = []
    for i in range(total_parts):
        start_s = i * part_sec
        out_p = f"part_{i + 1:02d}.mp4"
        clean_file(out_p)
        cmd = [
            "ffmpeg", "-y",
            "-ss", str(start_s),
            "-t", str(part_sec),
            "-i", src_path,
            "-c", "copy",
            out_p,
        ]
        subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        if os.path.exists(out_p) and os.path.getsize(out_p) > 0:
            files.append(out_p)
    return files


def make_thumbnail_2_to_3(src_path: str, out_thumb: str = "thumb_result.jpg") -> str:
    dur = get_duration(src_path)
    if dur <= 0:
        dur = 12.0

    ts_list = [max(0.5, dur * 0.2), max(1.0, dur * 0.5), max(1.5, dur * 0.8)]
    frames = []
    for idx, t in enumerate(ts_list, start=1):
        f_path = f"thumb_frame_{idx}.jpg"
        clean_file(f_path)
        cmd = [
            "ffmpeg", "-y",
            "-ss", f"{t:.2f}",
            "-i", src_path,
            "-frames:v", "1",
            "-q:v", "2",
            f_path,
        ]
        subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        if os.path.exists(f_path):
            frames.append(f_path)

    if len(frames) < 2:
        raise ValueError("ទាញរូបភាពពីវីដេអូបានតិចជាង ២ សន្លឹក។")

    w, h = 1280, 720
    canvas = Image.new("RGB", (w, h), (15, 23, 42))
    draw = ImageDraw.Draw(canvas)

    if len(frames) >= 3:
        im1 = Image.open(frames[0]).convert("RGB").resize((840, 720), Image.Resampling.LANCZOS)
        im2 = Image.open(frames[1]).convert("RGB").resize((430, 355), Image.Resampling.LANCZOS)
        im3 = Image.open(frames[2]).convert("RGB").resize((430, 355), Image.Resampling.LANCZOS)
        canvas.paste(im1, (0, 0))
        canvas.paste(im2, (850, 0))
        canvas.paste(im3, (850, 365))
        draw.rectangle([840, 0, 850, 720], fill=(255, 255, 255))
        draw.rectangle([850, 355, 1280, 365], fill=(255, 255, 255))
    else:
        half = w // 2
        im1 = Image.open(frames[0]).convert("RGB").resize((half - 5, h), Image.Resampling.LANCZOS)
        im2 = Image.open(frames[1]).convert("RGB").resize((half - 5, h), Image.Resampling.LANCZOS)
        canvas.paste(im1, (0, 0))
        canvas.paste(im2, (half + 5, 0))
        draw.rectangle([half - 5, 0, half + 5, h], fill=(255, 255, 255))

    draw.rectangle([1040, 670, 1265, 708], fill=(0, 0, 0))
    draw.text((1060, 680), "Make by thesal", fill=(255, 255, 255))

    clean_file(out_thumb)
    canvas.save(out_thumb, quality=95)

    for fp in frames:
        clean_file(fp)

    return out_thumb


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    clean_file(context.user_data.pop("work_video", None))
    context.user_data["step"] = "MENU"
    await update.message.reply_text(
        "សួស្តី! 👋 ជ្រើសរើសមុខងារ (Make by thesal)៖",
        reply_markup=menu_buttons(),
    )


async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data

    if data == "act_home":
        clean_file(context.user_data.pop("work_video", None))
        context.user_data["step"] = "MENU"
        await query.edit_message_text(
            "🏠 **ម៉ឺនុយដើម (Make by thesal)**\nជ្រើសរើសមុខងារខាងក្រោម៖",
            reply_markup=menu_buttons(),
            parse_mode="Markdown",
        )
        return

    if data == "act_dl":
        context.user_data["step"] = "WAIT_LINK"
        await query.edit_message_text(
            "📥 **ដោនវីដេអូ (គាំទ្រ >50MB)**\nផ្ញើ Link វីដេអូមកទីនេះ។\n*(បើធំជាង 50MB លើ Bot API ធម្មតា Bot នឹងបង្រួមឱ្យចូល 50MB ស្វ័យប្រវត្តិ)*",
            reply_markup=menu_buttons(),
            parse_mode="Markdown",
        )
        return

    if data == "act_split":
        context.user_data["step"] = "WAIT_SPLIT_VIDEO"
        await query.edit_message_text(
            "✂️ **កាត់វីដេអូជា Part**\nផ្ញើ **File វីដេអូ** ចូលមកទីនេះជាមុនសិន។",
            reply_markup=menu_buttons(),
            parse_mode="Markdown",
        )
        return

    if data == "act_thumb":
        context.user_data["step"] = "WAIT_THUMB_VIDEO"
        await query.edit_message_text(
            "🖼️ **ធ្វើ Thumbnail**\nផ្ញើ **File វីដេអូ** ចូលមកទីនេះ ខ្ញុំនឹងទាញរូបភាព ២–៣ សន្លឹកមកផ្គុំធ្វើជា Thumbnail។",
            reply_markup=menu_buttons(),
            parse_mode="Markdown",
        )
        return


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    step = context.user_data.get("step", "MENU")
    text = (update.message.text or "").strip()

    if step == "WAIT_LINK":
        m = re.search(r"(https?://[^\s]+)", text)
        if not m:
            await update.message.reply_text("❌ សូមផ្ញើ Link វីដេអូត្រឹមត្រូវ។", reply_markup=menu_buttons())
            return

        url = m.group(0)
        msg = await update.message.reply_text("⏳ កំពុងទាញយកវីដេអូ (គាំទ្រទំហំធំ >50MB)...")
        raw_file = "dl_big_video.mp4"
        comp_file = "compressed_48mb.mp4"

        try:
            download_video_any_size(url, raw_file)
            file_size = os.path.getsize(raw_file)
            send_path = raw_file

            if file_size > MAX_TG_FILE_SIZE and not LOCAL_BOT_API_URL:
                size_mb = file_size / (1024 * 1024)
                await msg.edit_text(f"📦 វីដេអូធំ {size_mb:.1f}MB (>50MB)។ កំពុងបង្រួមឱ្យផ្ញើបានលើ Telegram...")
                send_path = compress_to_under_50mb(raw_file, comp_file)

            await msg.edit_text("📤 កំពុងផ្ញើវីដេអូជូនអ្នក...")
            with open(send_path, "rb") as vf:
                await update.message.reply_video(
                    video=vf,
                    caption="ទាញយកបានជោគជ័យ! ✅\nMake by thesal",
                )
            await msg.delete()

        except Exception as e:
            await msg.edit_text(f"❌ មានបញ្ហា៖ {str(e)[:140]}")
        finally:
            clean_file(comp_file)
            clean_file(raw_file)

        await update.message.reply_text("ជ្រើសរើសមុខងារបន្ត៖", reply_markup=menu_buttons())
        return

    if step == "WAIT_SPLIT_SEC":
        part_sec = parse_part_sec(text)
        if not part_sec:
            await update.message.reply_text("❌ ទម្រង់ខុស! វាយឧទាហរណ៍៖ `30s`, `1m`, ឬ `1:30`", parse_mode="Markdown")
            return

        src_path = context.user_data.get("work_video")
        if not src_path or not os.path.exists(src_path):
            await update.message.reply_text("❌ រក File វីដេអូមិនឃើញទេ។ សូមចុចប៊ូតុង កាត់វីដេអូជា Part ម្តងទៀត។", reply_markup=menu_buttons())
            context.user_data["step"] = "MENU"
            return

        msg = await update.message.reply_text("✂️ កំពុងកាត់វីដេអូជា Part ៗ...")
        parts = []
        try:
            parts = split_video_parts(src_path, part_sec)
            if not parts:
                raise ValueError("មិនមាន Part ត្រូវបានបង្កើតទេ។")

            total = len(parts)
            for idx, p in enumerate(parts, start=1):
                with open(p, "rb") as pf:
                    await update.message.reply_video(
                        video=pf,
                        caption=f"✂️ Part {idx}/{total} ({part_sec}s)\nMake by thesal",
                    )
            await msg.edit_text(f"✅ កាត់បាន {total} Part រួចរាល់!")
        except Exception as e:
            await msg.edit_text(f"❌ បញ្ហាកាត់វីដេអូ៖ {str(e)[:140]}")
        finally:
            for p in parts:
                clean_file(p)
            clean_file(src_path)
            context.user_data.pop("work_video", None)
            context.user_data["step"] = "MENU"

        await update.message.reply_text("ជ្រើសរើសមុខងារបន្ត៖", reply_markup=menu_buttons())
        return

    await update.message.reply_text("សូមចុចប៊ូតុងជ្រើសរើសមុខងារជាមុនសិន៖", reply_markup=menu_buttons())


async def on_video(update: Update, context: ContextTypes.DEFAULT_TYPE):
    step = context.user_data.get("step", "MENU")
    media = update.message.video or update.message.document
    if not media:
        return

    if step == "WAIT_SPLIT_VIDEO":
        msg = await update.message.reply_text("⏳ កំពុងទទួលវីដេអូសម្រាប់កាត់ជា Part...")
        src_path = "split_work_video.mp4"
        clean_file(src_path)
        tg_file = await media.get_file()
        await tg_file.download_to_drive(src_path)

        dur = get_duration(src_path)
        context.user_data["work_video"] = src_path
        context.user_data["step"] = "WAIT_SPLIT_SEC"
        mins, secs = divmod(int(dur), 60)

        await msg.edit_text(
            f"✅ ទទួលបានវីដេអូ (ប្រវែង **{mins:02d}:{secs:02d}**)\n\n"
            "សូមវាយប្រវែង **១ Part** ដែលចង់កាត់ ឧទាហរណ៍៖\n"
            "• `30s` ឬ `30` (៣០ វិនាទី/Part)\n"
            "• `1m` ឬ `1:00` (១ នាទី/Part)",
            parse_mode="Markdown",
        )
        return

    if step == "WAIT_THUMB_VIDEO":
        msg = await update.message.reply_text("🖼️ កំពុងទាញរូបភាព ២–៣ សន្លឹក និងធ្វើ Thumbnail...")
        src_path = "thumb_work_video.mp4"
        out_thumb = "thumb_result.jpg"
        clean_file(src_path)
        clean_file(out_thumb)

        try:
            tg_file = await media.get_file()
            await tg_file.download_to_drive(src_path)

            make_thumbnail_2_to_3(src_path, out_thumb)
            with open(out_thumb, "rb") as img_f:
                await update.message.reply_photo(
                    photo=img_f,
                    caption="🖼️ Thumbnail រួចរាល់! ✅\nMake by thesal",
                )
            await msg.delete()
        except Exception as e:
            await msg.edit_text(f"❌ បញ្ហាធ្វើ Thumbnail៖ {str(e)[:140]}")
        finally:
            clean_file(out_thumb)
            clean_file(src_path)
            context.user_data["step"] = "MENU"

        await update.message.reply_text("ជ្រើសរើសមុខងារបន្ត៖", reply_markup=menu_buttons())
        return

    await update.message.reply_text("សូមចុចប៊ូតុង **✂️ កាត់វីដេអូជា Part** ឬ **🖼️ ធ្វើ Thumbnail** ជាមុនសិន៖", reply_markup=menu_buttons(), parse_mode="Markdown")


def main():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    builder = Application.builder().token(TOKEN)
    if LOCAL_BOT_API_URL:
        builder = builder.base_url(LOCAL_BOT_API_URL)

    app = builder.build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_handler(MessageHandler(filters.VIDEO | filters.Document.VIDEO, on_video))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))

    print("Thesal Bot (Menu + >50MB + Split + Thumbnail) is running...")
    app.run_polling()


if __name__ == "__main__":
    main()
