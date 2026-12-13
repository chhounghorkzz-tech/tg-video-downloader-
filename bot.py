import os
import re
import subprocess
import time
from google import genai
from google.genai import types as genai_types
from PIL import Image, ImageDraw, ImageFont
import telebot
from telebot import types
import yt_dlp

# Telegram Bot Token
TOKEN = "8286034659:AAHuiL5pSMKPpM6sW76Q8gc2zmza_WGCOKY"

# Gemini API Key (ដាក់ក្នុង Render -> Environment -> GEMINI_API_KEY)
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()

# ដាក់ path font ខ្មែរ (ឧទាហរណ៍: "fonts/KhmerOS_muollight.ttf" ឬ "KhmerOS_muollight.ttf" ក្នុង Repo)
KHMER_FONT_PATH = os.environ.get("KHMER_FONT_PATH", "KhmerOS_muollight.ttf").strip()

bot = telebot.TeleBot(TOKEN, parse_mode="HTML")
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


def load_khmer_font(size: int):
    candidates = [
        KHMER_FONT_PATH,
        "fonts/KhmerOS_muollight.ttf",
        "fonts/KhmerOS_siemreap.ttf",
        "KhmerOS_siemreap.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansKhmer-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for p in candidates:
        if p and os.path.exists(p):
            try:
                return ImageFont.truetype(p, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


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


def extract_3_frames(video_path: str, prefix: str) -> list[str]:
    dur = get_duration(video_path)
    if dur <= 0:
        dur = 12.0

    points = [
        max(0.5, dur * 0.20),
        max(1.0, dur * 0.50),
        max(1.5, dur * 0.80),
    ]

    frames = []
    for idx, sec in enumerate(points, start=1):
        f_path = f"{prefix}_fr_{idx}.jpg"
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


def create_collage_base(frame_paths: list[str], out_collage: str) -> str:
    """ផ្គុំរូបភាព ២-៣ សន្លឹកចូលគ្នា 1280x720 ជាមូលដ្ឋានឱ្យ AI កែលម្អ"""
    w, h = 1280, 720
    canvas = Image.new("RGB", (w, h), (15, 23, 42))
    draw = ImageDraw.Draw(canvas)

    if len(frame_paths) >= 3:
        im1 = Image.open(frame_paths[0]).convert("RGB").resize((420, 720), Image.Resampling.LANCZOS)
        im2 = Image.open(frame_paths[1]).convert("RGB").resize((420, 720), Image.Resampling.LANCZOS)
        im3 = Image.open(frame_paths[2]).convert("RGB").resize((420, 720), Image.Resampling.LANCZOS)
        canvas.paste(im1, (0, 0))
        canvas.paste(im2, (430, 0))
        canvas.paste(im3, (860, 0))
        draw.rectangle([420, 0, 430, 720], fill=(255, 255, 255))
        draw.rectangle([850, 0, 860, 720], fill=(255, 255, 255))
    else:
        half = w // 2
        im1 = Image.open(frame_paths[0]).convert("RGB").resize((half - 5, h), Image.Resampling.LANCZOS)
        im2 = Image.open(frame_paths[1]).convert("RGB").resize((half - 5, h), Image.Resampling.LANCZOS)
        canvas.paste(im1, (0, 0))
        canvas.paste(im2, (half + 5, 0))
        draw.rectangle([half - 5, 0, half + 5, h], fill=(255, 255, 255))

    remove_file(out_collage)
    canvas.save(out_collage, format="JPEG", quality=92)
    return out_collage


def generate_ai_thumbnail_image(collage_path: str, video_title: str, out_thumb: str) -> str | None:
    """ប្រើ Gemini AI បង្កើតរូប Thumbnail 16:9 ទាក់ទាញពី Collage + ចំណងជើង"""
    if not GEMINI_API_KEY:
        return None

    client = genai.Client(api_key=GEMINI_API_KEY)
    prompt = (
        f"Create a high-impact 16:9 YouTube news/story thumbnail (1280x720) combining the scenes from the attached image "
        f"for the video titled: '{video_title}'. "
        "Add bold Khmer headline text with thick dark outline and vibrant yellow/white highlight so it stands out clearly, "
        "add subtle red/yellow indicator arrows or highlight rings on key subjects, boost contrast and clarity, "
        "and add a sleek bottom bar with a concise Khmer summary/location tag. Keep faces clear and natural."
    )

    with open(collage_path, "rb") as f:
        img_bytes = f.read()

    models_to_try = ["gemini-2.5-flash-image", "imagen-3.0-generate-002"]
    for model_name in models_to_try:
        try:
            if "imagen" in model_name:
                res = client.models.generate_images(
                    model=model_name,
                    prompt=prompt,
                    config=genai_types.GenerateImagesConfig(
                        number_of_images=1,
                        aspect_ratio="16:9",
                    ),
                )
                if res.generated_images:
                    raw = res.generated_images[0].image.image_bytes
                    im = Image.open(io_bytes_to_pil(raw)).convert("RGB").resize((1280, 720), Image.Resampling.LANCZOS)
                    im.save(out_thumb, format="JPEG", quality=95)
                    return out_thumb
            else:
                res = client.models.generate_content(
                    model=model_name,
                    contents=[
                        genai_types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg"),
                        prompt,
                    ],
                    config=genai_types.GenerateContentConfig(
                        response_modalities=["IMAGE", "TEXT"],
                    ),
                )
                for cand in (res.candidates or []):
                    for part in (cand.content.parts if cand.content and cand.content.parts else []):
                        inline = getattr(part, "inline_data", None)
                        if inline and getattr(inline, "data", None):
                            im = Image.open(io_bytes_to_pil(inline.data)).convert("RGB").resize((1280, 720), Image.Resampling.LANCZOS)
                            im.save(out_thumb, format="JPEG", quality=95)
                            return out_thumb
        except Exception:
            continue

    return None


def io_bytes_to_pil(data: bytes):
    import io
    return io.BytesIO(data)


def fallback_pillow_thumbnail(collage_path: str, video_title: str, out_thumb: str):
    """បម្រុងទុកដោយ Pillow + Font ខ្មែរ បើ AI Image មិនឆ្លើយតប"""
    img = Image.open(collage_path).convert("RGB").resize((1280, 720), Image.Resampling.LANCZOS)
    draw = ImageDraw.Draw(img)

    # ដាក់ស្រមោលខ្មៅផ្នែកខាងក្រោមដើម្បីឱ្យអក្សរលេចច្បាស់
    draw.rectangle([0, 500, 1280, 720], fill=(15, 23, 42))
    draw.rectangle([0, 665, 1280, 720], fill=(220, 38, 38))

    font_big = load_khmer_font(46)
    font_small = load_khmer_font(28)

    headline = (video_title or "ចំណុចទាក់ទាញក្នុងវីដេអូ")[:36]
    draw.text((32, 525), headline, font=font_big, fill=(255, 230, 0))
    draw.text((32, 675), "Make by thesal", font=font_small, fill=(255, 255, 255))

    remove_file(out_thumb)
    img.save(out_thumb, format="JPEG", quality=95)


def build_thumbnail_workflow(video_path: str, video_title: str, out_thumb: str, prefix: str) -> str:
    frames = extract_3_frames(video_path, prefix)
    if len(frames) < 2:
        raise ValueError("មិនអាចទាញរូបភាពពីវីដេអូបានគ្រប់គ្រាន់ទេ។")

    collage_path = f"{prefix}_collage.jpg"
    try:
        create_collage_base(frames, collage_path)
        ai_out = generate_ai_thumbnail_image(collage_path, video_title, out_thumb)
        if not ai_out or not os.path.exists(out_thumb):
            fallback_pillow_thumbnail(collage_path, video_title, out_thumb)
    finally:
        remove_file(collage_path)
        for fp in frames:
            remove_file(fp)

    return out_thumb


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
            "🤖 <b>បង្កើត ថាមនែល by AI</b>\nសូមផ្ញើ <b>Link វីដេអូ</b> ចូលមកទីនេះ ខ្ញុំនឹងទាញវីដេអូ យករូបភាពក្នុងវីដេអូ និងបង្កើតជា <b>ថាមនែល</b> ជូន!",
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
        wait_msg = bot.send_message(cid, "🤖 កំពុងទាញវីដេអូ និងបង្កើត ថាមនែល by AI... ⏳")
        try:
            _, title = download_video_from_link(url, video_path)
            build_thumbnail_workflow(video_path, title, thumb_path, f"f_{stamp}")

            with open(thumb_path, "rb") as img_f:
                bot.send_photo(
                    cid,
                    img_f,
                    caption="🤖 <b>ថាមនែល by AI (1280x720)</b> រួចរាល់! ✅\nMake by thesal",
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
    bot.remove_webhook()
    print("Thesal Bot with AI Thumbnail is running...")
    bot.infinity_polling(skip_pending=True, timeout=20, long_polling_timeout=20)
