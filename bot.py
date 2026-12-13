import math
import os
import re
import subprocess
import time
from PIL import Image, ImageDraw
import telebot
from telebot import types
import yt_dlp

TOKEN = "8286034659:AAEc3xeBsxUGY_yKgR5mRcV04_FG_5gweuY"
MAX_TG_FILE_SIZE = 50 * 1024 * 1024

bot = telebot.TeleBot(TOKEN, parse_mode="HTML")

# រក្សាស្ថានភាពអ្នកប្រើតាម chat_id
user_state = {}
user_data = {}


def main_menu() -> types.InlineKeyboardMarkup:
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(types.InlineKeyboardButton("📥 ១. ដោនវីដេអូ (គាំទ្រ >50MB)", callback_data="menu_dl"))
    kb.add(
        types.InlineKeyboardButton("✂️ ២. កាត់វីដេអូជា Part", callback_data="menu_split"),
        types.InlineKeyboardButton("🖼️ ៣. ធ្វើ Thumbnail", callback_data="menu_thumb"),
    )
    kb.add(types.InlineKeyboardButton("🏠 ម៉ឺនុយដើម", callback_data="menu_home"))
    return kb


def remove_file(path: str | None):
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


def download_video(url: str, out_file: str) -> str:
    remove_file(out_file)
    ydl_opts = {
        "format": "best[ext=mp4]/bestvideo[ext=mp4]+bestaudio[ext=m4a]/best",
        "outtmpl": out_file,
        "noplaylist": True,
        "quiet": True,
        "merge_output_format": "mp4",
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([url])

    if not os.path.exists(out_file) or os.path.getsize(out_file) == 0:
        raise FileNotFoundError("ទាញយកវីដេអូមិនបានទេ។")
    return out_file


def compress_under_50mb(src_file: str, dst_file: str) -> str:
    remove_file(dst_file)
    dur = get_duration(src_file)
    if dur <= 0:
        dur = 60.0

    target_bits = 45 * 8 * 1024 * 1024
    audio_bps = 128_000
    video_bps = max(250_000, int((target_bits / dur) - audio_bps))

    cmd = [
        "ffmpeg", "-y",
        "-i", src_file,
        "-vf", "scale=-2:720",
        "-c:v", "libx264",
        "-b:v", str(video_bps),
        "-preset", "fast",
        "-c:a", "aac",
        "-b:a", "128k",
        dst_file,
    ]
    subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
    return dst_file


def split_video(src_file: str, part_sec: int, prefix: str) -> list[str]:
    dur = get_duration(src_file)
    if dur <= 0:
        raise ValueError("មិនអាចអានប្រវែងវីដេអូបានទេ។")

    total_parts = math.ceil(dur / part_sec)
    out_files = []
    for i in range(total_parts):
        start_s = i * part_sec
        out_p = f"{prefix}_part_{i + 1:02d}.mp4"
        remove_file(out_p)
        cmd = [
            "ffmpeg", "-y",
            "-ss", str(start_s),
            "-t", str(part_sec),
            "-i", src_file,
            "-c", "copy",
            out_p,
        ]
        subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        if os.path.exists(out_p) and os.path.getsize(out_p) > 0:
            out_files.append(out_p)
    return out_files


def make_thumbnail(src_file: str, out_thumb: str) -> str:
    dur = get_duration(src_file)
    if dur <= 0:
        dur = 12.0

    ts_list = [max(0.5, dur * 0.2), max(1.0, dur * 0.5), max(1.5, dur * 0.8)]
    frames = []
    for idx, t in enumerate(ts_list, start=1):
        f_path = f"thumb_{os.path.basename(src_file)}_{idx}.jpg"
        remove_file(f_path)
        cmd = [
            "ffmpeg", "-y",
            "-ss", f"{t:.2f}",
            "-i", src_file,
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

    remove_file(out_thumb)
    canvas.save(out_thumb, quality=95)

    for fp in frames:
        remove_file(fp)

    return out_thumb


@bot.message_handler(commands=["start"])
def handle_start(message):
    cid = message.chat.id
    remove_file(user_data.get(cid, {}).get("split_video"))
    user_data[cid] = {}
    user_state[cid] = "MENU"
    bot.send_message(
        cid,
        "សួស្តី! 👋 <b>Thesal Downloader</b>\nសូមជ្រើសរើសមុខងារដែលអ្នកចង់ប្រើ៖",
        reply_markup=main_menu(),
    )


@bot.callback_query_handler(func=lambda call: True)
def handle_callback(call):
    cid = call.message.chat.id
    mid = call.message.message_id
    data = call.data

    try:
        bot.answer_callback_query(call.id)
    except Exception:
        pass

    if data == "menu_home":
        remove_file(user_data.get(cid, {}).get("split_video"))
        user_data[cid] = {}
        user_state[cid] = "MENU"
        bot.edit_message_text(
            "🏠 <b>ម៉ឺនុយដើម (Make by thesal)</b>\nជ្រើសរើសមុខងារខាងក្រោម៖",
            cid,
            mid,
            reply_markup=main_menu(),
        )
    elif data == "menu_dl":
        user_state[cid] = "WAIT_LINK"
        bot.edit_message_text(
            "📥 <b>១. ដោនវីដេអូ (គាំទ្រ &gt;50MB)</b>\nផ្ញើ Link វីដេអូមកទីនេះ។\n<i>(បើធំជាង 50MB លើ Bot API ធម្មតា Bot នឹងបង្រួមឱ្យចូល 50MB ស្វ័យប្រវត្តិ)</i>",
            cid,
            mid,
            reply_markup=main_menu(),
        )
    elif data == "menu_split":
        user_state[cid] = "WAIT_SPLIT_VIDEO"
        bot.edit_message_text(
            "✂️ <b>២. កាត់វីដេអូជា Part</b>\nផ្ញើ <b>File វីដេអូ</b> ចូលមកទីនេះជាមុនសិន។",
            cid,
            mid,
            reply_markup=main_menu(),
        )
    elif data == "menu_thumb":
        user_state[cid] = "WAIT_THUMB_VIDEO"
        bot.edit_message_text(
            "🖼️ <b>៣. ធ្វើ Thumbnail</b>\nផ្ញើ <b>File វីដេអូ</b> ចូលមកទីនេះ ខ្ញុំនឹងទាញរូបភាព ២–៣ សន្លឹកមកផ្គុំធ្វើជា Thumbnail។",
            cid,
            mid,
            reply_markup=main_menu(),
        )


@bot.message_handler(content_types=["video", "document"])
def handle_video_msg(message):
    cid = message.chat.id
    state = user_state.get(cid, "MENU")

    file_id = None
    if message.content_type == "video" and message.video:
        file_id = message.video.file_id
    elif message.content_type == "document" and message.document:
        mime = message.document.mime_type or ""
        fname = (message.document.file_name or "").lower()
        if mime.startswith("video/") or fname.endswith((".mp4", ".mkv", ".mov", ".webm")):
            file_id = message.document.file_id

    if not file_id:
        bot.send_message(cid, "❌ សូមផ្ញើជា File វីដេអូ។", reply_markup=main_menu())
        return

    if state == "WAIT_SPLIT_VIDEO":
        wait_msg = bot.send_message(cid, "⏳ កំពុងទទួលវីដេអូ...")
        src_path = f"split_{cid}_{int(time.time())}.mp4"
        try:
            file_info = bot.get_file(file_id)
            downloaded = bot.download_file(file_info.file_path)
            with open(src_path, "wb") as f:
                f.write(downloaded)

            dur = get_duration(src_path)
            mins, secs = divmod(int(dur), 60)
            user_data.setdefault(cid, {})["split_video"] = src_path
            user_state[cid] = "WAIT_SPLIT_SEC"

            bot.edit_message_text(
                f"✅ ទទួលបានវីដេអូ (ប្រវែង <b>{mins:02d}:{secs:02d}</b>)\n\n"
                "វាយប្រវែង <b>១ Part</b> ដែលចង់កាត់ ឧទាហរណ៍៖\n"
                "• <code>30s</code> ឬ <code>30</code> (៣០ វិនាទី/Part)\n"
                "• <code>1m</code> ឬ <code>1:00</code> (១ នាទី/Part)",
                cid,
                wait_msg.message_id,
            )
        except Exception as e:
            remove_file(src_path)
            bot.edit_message_text(f"❌ បញ្ហាទទួលវីដេអូ៖ {str(e)[:120]}", cid, wait_msg.message_id)
        return

    if state == "WAIT_THUMB_VIDEO":
        wait_msg = bot.send_message(cid, "🖼️ កំពុងទាញរូបភាព ២–៣ សន្លឹក និងបង្កើត Thumbnail...")
        src_path = f"thumb_src_{cid}_{int(time.time())}.mp4"
        out_thumb = f"thumb_out_{cid}_{int(time.time())}.jpg"
        try:
            file_info = bot.get_file(file_id)
            downloaded = bot.download_file(file_info.file_path)
            with open(src_path, "wb") as f:
                f.write(downloaded)

            make_thumbnail(src_path, out_thumb)
            with open(out_thumb, "rb") as img_f:
                bot.send_photo(cid, img_f, caption="🖼️ Thumbnail រួចរាល់! ✅\nMake by thesal")
            bot.delete_message(cid, wait_msg.message_id)
        except Exception as e:
            bot.edit_message_text(f"❌ បញ្ហាធ្វើ Thumbnail៖ {str(e)[:120]}", cid, wait_msg.message_id)
        finally:
            remove_file(out_thumb)
            remove_file(src_path)
            user_state[cid] = "MENU"

        bot.send_message(cid, "ជ្រើសរើសមុខងារបន្ត៖", reply_markup=main_menu())
        return

    bot.send_message(
        cid,
        "សូមចុចប៊ូតុង <b>✂️ ២. កាត់វីដេអូជា Part</b> ឬ <b>🖼️ ៣. ធ្វើ Thumbnail</b> ជាមុនសិន៖",
        reply_markup=main_menu(),
    )


@bot.message_handler(func=lambda m: True)
def handle_text_msg(message):
    cid = message.chat.id
    state = user_state.get(cid, "MENU")
    text = (message.text or "").strip()

    if state == "WAIT_LINK":
        m = re.search(r"(https?://[^\s]+)", text)
        if not m:
            bot.send_message(cid, "❌ សូមផ្ញើ Link វីដេអូដែលត្រឹមត្រូវ។", reply_markup=main_menu())
            return

        url = m.group(0)
        wait_msg = bot.send_message(cid, "⏳ កំពុងទាញយកវីដេអូ (គាំទ្រទំហំធំ &gt;50MB)...")
        raw_file = f"dl_raw_{cid}_{int(time.time())}.mp4"
        comp_file = f"dl_comp_{cid}_{int(time.time())}.mp4"

        try:
            download_video(url, raw_file)
            size_bytes = os.path.getsize(raw_file)
            send_path = raw_file

            if size_bytes > MAX_TG_FILE_SIZE:
                size_mb = size_bytes / (1024 * 1024)
                bot.edit_message_text(
                    f"📦 វីដេអូធំ {size_mb:.1f}MB (&gt;50MB)។ កំពុងបង្រួមឱ្យផ្ញើបានលើ Telegram...",
                    cid,
                    wait_msg.message_id,
                )
                send_path = compress_under_50mb(raw_file, comp_file)

            bot.edit_message_text("📤 កំពុងផ្ញើវីដេអូ...", cid, wait_msg.message_id)
            with open(send_path, "rb") as vf:
                bot.send_video(cid, vf, caption="ទាញយកបានជោគជ័យ! ✅\nMake by thesal")
            bot.delete_message(cid, wait_msg.message_id)
        except Exception as e:
            bot.edit_message_text(f"❌ បរាជ័យ៖ {str(e)[:140]}", cid, wait_msg.message_id)
        finally:
            remove_file(comp_file)
            remove_file(raw_file)

        bot.send_message(cid, "ជ្រើសរើសមុខងារបន្ត៖", reply_markup=main_menu())
        return

    if state == "WAIT_SPLIT_SEC":
        part_sec = parse_part_sec(text)
        if not part_sec:
            bot.send_message(cid, "❌ ទម្រង់ខុស! វាយឧទាហរណ៍៖ <code>30s</code> ឬ <code>1m</code>")
            return

        src_path = user_data.get(cid, {}).get("split_video")
        if not src_path or not os.path.exists(src_path):
            bot.send_message(cid, "❌ រក File វីដេអូមិនឃើញ។ ចុចប៊ូតុងកាត់វីដេអូជា Part ម្តងទៀត។", reply_markup=main_menu())
            user_state[cid] = "MENU"
            return

        wait_msg = bot.send_message(cid, "✂️ កំពុងកាត់វីដេអូជា Part ៗ...")
        parts = []
        try:
            parts = split_video(src_path, part_sec, f"s_{cid}_{int(time.time())}")
            if not parts:
                raise ValueError("មិនមាន Part ត្រូវបានបង្កើតទេ។")

            total = len(parts)
            for idx, p in enumerate(parts, start=1):
                with open(p, "rb") as pf:
                    bot.send_video(cid, pf, caption=f"✂️ Part {idx}/{total} ({part_sec}s)\nMake by thesal")

            bot.edit_message_text(f"✅ កាត់បាន {total} Part រួចរាល់!", cid, wait_msg.message_id)
        except Exception as e:
            bot.edit_message_text(f"❌ បញ្ហាកាត់វីដេអូ៖ {str(e)[:140]}", cid, wait_msg.message_id)
        finally:
            for p in parts:
                remove_file(p)
            remove_file(src_path)
            user_data.get(cid, {}).pop("split_video", None)
            user_state[cid] = "MENU"

        bot.send_message(cid, "ជ្រើសរើសមុខងារបន្ត៖", reply_markup=main_menu())
        return

    bot.send_message(cid, "សូមចុចប៊ូតុងជ្រើសរើសមុខងារខាងក្រោម៖", reply_markup=main_menu())


if __name__ == "__main__":
    print("Thesal Bot (telebot) is running...")
    bot.infinity_polling(skip_pending=True, timeout=20, long_polling_timeout=20)
