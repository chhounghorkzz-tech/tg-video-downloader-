import io
import os
import re
import subprocess
import time
from google import genai
from google.genai import types as genai_types
from PIL import Image, ImageDraw
import telebot
from telebot import types
import yt_dlp

# Telegram Bot Token
TOKEN = "8286034659:AAEc3xeBsxUGY_yKgR5mRcV04_FG_5gweuY"

# ដាក់ Gemini API Key (ណែនាំដាក់ក្នុង Environment Variable ឈ្មោះ GEMINI_API_KEY លើ Render)
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()

bot = telebot.TeleBot(TOKEN, parse_mode="HTML")

# រក្សាស្ថានភាពតាម chat_id: "DL" ឬ "AI_THUMB"
user_mode = {}


def two_buttons_menu() -> types.InlineKeyboardMarkup:
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(types.InlineKeyboardButton("📥 ១. ដោនឡូតវីដេអូ", callback_data="mode_dl"))
    kb.add(types.InlineKeyboardButton("🤖 ២. បង្កើត ថាមនែល by AI", callback_data="mode_ai_thumb"))
    return kb


def remove_file(path: str | None):
    if path and os.path.exists(path):
        try:
            os.remove(path)
        except Exception:
            pass


def get_duration(path: str) -> float:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        path,
    ]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        return max(0.0, float(proc.stdout.strip()))
    except ValueError:
        return 0.0


def download_video_from_link(url: str, out_path: str) -> tuple[str, str]:
    remove_file(out_path)
    ydl_opts = {
        "format": "best[ext=mp4]/bestvideo[ext=mp4]+bestaudio[ext=m4a]/best",
        "outtmpl": out_path,
        "noplaylist": True,
        "quiet": True,
        "merge_output_format": "mp4",
    }
    title = "Video"
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        if isinstance(info, dict) and info.get("title"):
            title = str(info["title"])

    if not os.path.exists(out_path) or os.path.getsize(out_path) == 0:
        raise FileNotFoundError("មិនអាចទាញយកវីដេអូពី Link នេះបានទេ។")

    return out_path, title


def extract_candidate_frames(video_path: str, prefix: str) -> list[str]:
    """ទាញរូបភាព ៣ សន្លឹកពីវីដេអូ (ដើម ២៥%, កណ្តាល ៥០%, ចុង ៧៥%)"""
    dur = get_duration(video_path)
    if dur <= 0:
        dur = 12.0

    points = [
        max(0.5, dur * 0.25),
        max(1.0, dur * 0.50),
        max(1.5, dur * 0.75),
    ]

    frames = []
    for idx, sec in enumerate(points, start=1):
        f_path = f"{prefix}_frame_{idx}.jpg"
        remove_file(f_path)
        cmd = [
            "ffmpeg",
            "-y",
            "-ss",
            f"{sec:.2f}",
            "-i",
            video_path,
            "-frames:v",
            "1",
            "-q:v",
            "2",
            f_path,
        ]
        subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        if os.path.exists(f_path) and os.path.getsize(f_path) > 0:
            frames.append(f_path)

    return frames


def analyze_frames_with_ai(frame_paths: list[str], video_title: str) -> tuple[int, str]:
    """
    ប្រើ Gemini AI វិភាគរក Frame ដែលទាក់ទាញបំផុត (1..N) និងសរសេរ Hook ខ្លីសម្រាប់ Thumbnail
    """
    if not GEMINI_API_KEY:
        return 1, "មើលឥឡូវនេះ!"

    client = genai.Client(api_key=GEMINI_API_KEY)
    contents = [
        f"ចំណងជើងវីដេអូ៖ {video_title}\n"
        f"ខ្ញុំមានរូបភាព {len(frame_paths)} សន្លឹកពីក្នុងវីដេអូ។\n"
        "សូមជ្រើសរើសលេខរូបភាពដែលទាក់ទាញចំណាប់អារម្មណ៍បំផុតសម្រាប់ធ្វើ Thumbnail YouTube (1 ដល់ "
        f"{len(frame_paths)}) និងសរសេរឃ្លា Hook ខ្លីៗ (១-៤ ពាក្យ ភាសាខ្មែរ) ឱ្យចាប់អារម្មណ៍។\n"
        "ឆ្លើយតាមទម្រង់បន្ទាត់ពីរយ៉ាងពិតប្រាកដ៖\n"
        "BEST: <លេខ>\n"
        "HOOK: <ឃ្លាខ្លី>"
    ]

    for fp in frame_paths:
        with open(fp, "rb") as f:
            contents.append(
                genai_types.Part.from_bytes(
                    data=f.read(),
                    mime_type="image/jpeg",
                )
            )

    try:
        resp = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=contents,
        )
        raw_out = (resp.text or "").strip()

        best_idx = 1
        m_best = re.search(r"BEST:\s*(\d+)", raw_out, re.IGNORECASE)
        if m_best:
            cand = int(m_best.group(1))
            if 1 <= cand <= len(frame_paths):
                best_idx = cand

        hook_text = "មើលឱ្យចប់!"
        m_hook = re.search(r"HOOK:\s*(.+)", raw_out, re.IGNORECASE)
        if m_hook:
            cleaned = m_hook.group(1).strip().strip('"').strip("*")
            if cleaned:
                hook_text = cleaned[:30]

        return best_idx, hook_text
    except Exception:
        return 1, "មើលឥឡូវនេះ!"


def build_ai_thumbnail(video_path: str, video_title: str, out_thumb: str, prefix: str) -> tuple[str, str]:
    frames = extract_candidate_frames(video_path, prefix)
    if len(frames) < 2:
        raise ValueError("ទាញរូបភាពពីវីដេអូបានតិចជាង ២ សន្លឹក។")

    best_idx, hook_text = analyze_frames_with_ai(frames, video_title)

    # ដាក់រូបដែល AI ជ្រើសជាចម្បងនៅខាងឆ្វេងធំ ហើយរូបផ្សេងទៀតនៅខាងស្តាំ
    ordered = [frames[best_idx - 1]] + [f for i, f in enumerate(frames) if (i + 1) != best_idx]

    width, height = 1280, 720
    canvas = Image.new("RGB", (width, height), (15, 23, 42))
    draw = ImageDraw.Draw(canvas)

    try:
        if len(ordered) >= 3:
            img_hero = Image.open(ordered[0]).convert("RGB").resize((840, 720), Image.Resampling.LANCZOS)
            img_s1 = Image.open(ordered[1]).convert("RGB").resize((430, 355), Image.Resampling.LANCZOS)
            img_s2 = Image.open(ordered[2]).convert("RGB").resize((430, 355), Image.Resampling.LANCZOS)

            canvas.paste(img_hero, (0, 0))
            canvas.paste(img_s1, (850, 0))
            canvas.paste(img_s2, (850, 365))

            draw.rectangle([840, 0, 850, 720], fill=(255, 255, 255))
            draw.rectangle([850, 355, 1280, 365], fill=(255, 255, 255))
        else:
            half_w = width // 2
            img_l = Image.open(ordered[0]).convert("RGB").resize((half_w - 5, height), Image.Resampling.LANCZOS)
            img_r = Image.open(ordered[1]).convert("RGB").resize((half_w - 5, height), Image.Resampling.LANCZOS)
            canvas.paste(img_l, (0, 0))
            canvas.paste(img_r, (half_w + 5, 0))
            draw.rectangle([half_w - 5, 0, half_w + 5, height], fill=(255, 255, 255))

        # ផ្លាក Hook Highlight នៅជ្រុងក្រោមឆ្វេង
        draw.rectangle([25, 650, 520, 698], fill=(220, 38, 38))
        draw.text((40, 666), f"AI PICK: {hook_text}", fill=(255, 255, 255))

        # ផ្លាក Make by thesal នៅជ្រុងក្រោមស្តាំ
        draw.rectangle([1035, 668, 1265, 708], fill=(0, 0, 0))
        draw.text((1055, 679), "Make by thesal", fill=(255, 255, 255))

        remove_file(out_thumb)
        canvas.save(out_thumb, format="JPEG", quality=95)
    finally:
        for fp in frames:
            remove_file(fp)

    if not os.path.exists(out_thumb):
        raise FileNotFoundError("មិនអាចបង្កើត File Thumbnail បានទេ។")

    return out_thumb, hook_text


@bot.message_handler(commands=["start"])
def cmd_start(message):
    cid = message.chat.id
    user_mode[cid] = None
    bot.send_message(
        cid,
        "សួស្តី! 👋 <b>Thesal Downloader & AI Thumbnail</b>\nសូមជ្រើសរើសមុខងារ ២ ខាងក្រោម៖",
        reply_markup=two_buttons_menu(),
    )


@bot.callback_query_handler(func=lambda call: call.data in ("mode_dl", "mode_ai_thumb"))
def on_two_buttons_click(call):
    cid = call.message.chat.id
    try:
        bot.answer_callback_query(call.id)
    except Exception:
        pass

    if call.data == "mode_dl":
        user_mode[cid] = "DL"
        bot.send_message(
            cid,
            "📥 <b>ដោនឡូតវីដេអូ</b>\nសូមផ្ញើ <b>Link វីដេអូ</b> ចូលមកទីនេះ៖",
        )
    elif call.data == "mode_ai_thumb":
        user_mode[cid] = "AI_THUMB"
        bot.send_message(
            cid,
            "🤖 <b>បង្កើត ថាមនែល by AI</b>\nសូមផ្ញើ <b>Link វីដេអូ</b> ចូលមកទីនេះ ខ្ញុំនឹងទាញវីដេអូ រកចំណុចទាក់ទាញក្នុងវីដេអូ និងបង្កើតជា <b>ថាមនែល</b> ជូន!",
        )


@bot.message_handler(func=lambda m: True)
def on_link_message(message):
    cid = message.chat.id
    mode = user_mode.get(cid)
    text = (message.text or "").strip()

    if mode not in ("DL", "AI_THUMB"):
        bot.send_message(
            cid,
            "សូមចុច <b>/start</b> ឬជ្រើសរើសប៊ូតុង ២ ខាងក្រោមជាមុនសិន៖",
            reply_markup=two_buttons_menu(),
        )
        return

    url_match = re.search(r"(https?://[^\s]+)", text)
    if not url_match:
        bot.send_message(cid, "❌ សូមផ្ញើជា <b>Link វីដេអូ</b> ដែលត្រឹមត្រូវ។")
        return

    url = url_match.group(0)
    stamp = f"{cid}_{int(time.time())}"
    video_path = f"vid_{stamp}.mp4"
    thumb_path = f"ai_thumb_{stamp}.jpg"

    if mode == "DL":
        wait_msg = bot.send_message(cid, "📥 កំពុងទាញយកវីដេអូពី Link... ⏳")
        try:
            download_video_from_link(url, video_path)
            bot.edit_message_text("📤 កំពុងផ្ញើវីដេអូជូនអ្នក...", cid, wait_msg.message_id)
            with open(video_path, "rb") as vf:
                bot.send_video(cid, vf, caption="ដោនឡូតបានជោគជ័យ! ✅\nMake by thesal")
            try:
                bot.delete_message(cid, wait_msg.message_id)
            except Exception:
                pass
        except Exception as e:
            bot.edit_message_text(f"❌ បញ្ហាដោនឡូតវីដេអូ៖ {str(e)[:140]}", cid, wait_msg.message_id)
        finally:
            remove_file(video_path)

        bot.send_message(cid, "ជ្រើសរើសមុខងារបន្ត៖", reply_markup=two_buttons_menu())
        return

    if mode == "AI_THUMB":
        wait_msg = bot.send_message(cid, "🤖 កំពុងទាញវីដេអូ ស្វែងរកចំណុចទាក់ទាញ និងបង្កើត ថាមនែល by AI... ⏳")
        try:
            _, title = download_video_from_link(url, video_path)
            _, hook = build_ai_thumbnail(video_path, title, thumb_path, f"f_{stamp}")

            with open(thumb_path, "rb") as img_f:
                bot.send_photo(
                    cid,
                    img_f,
                    caption=f"🤖 <b>ថាមនែល by AI (1280x720)</b> រួចរាល់! ✅\n🔥 Hook: <b>{hook}</b>\nMake by thesal",
                )
            try:
                bot.delete_message(cid, wait_msg.message_id)
            except Exception:
                pass
        except Exception as e:
            bot.edit_message_text(f"❌ បញ្ហាបង្កើត ថាមនែល by AI៖ {str(e)[:140]}", cid, wait_msg.message_id)
        finally:
            remove_file(thumb_path)
            remove_file(video_path)

        bot.send_message(cid, "ជ្រើសរើសមុខងារបន្ត៖", reply_markup=two_buttons_menu())


if __name__ == "__main__":
    print("Thesal Bot (2 Buttons: Download + AI Thumbnail) is running...")
    bot.infinity_polling(skip_pending=True, timeout=20, long_polling_timeout=20)
