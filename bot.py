import io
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

# Gemini API Key (ដាក់ក្នុង Render -> Environment -> KEY: GEMINI_API_KEY, VALUE: <Key របស់អ្នក>)
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()

MAX_TG_BYTES = 50 * 1024 * 1024  # 50MB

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


def load_khmer_font(size: int, bold: bool = True):
    if bold:
        candidates = [
            "Battambang-Black.ttf",
            "fonts/Battambang-Black.ttf",
            "Battambang-Bold.ttf",
            "fonts/Battambang-Bold.ttf",
            "Khmer S4 Regular.ttf",
            "fonts/Khmer S4 Regular.ttf",
        ]
    else:
        candidates = [
            "Battambang-Bold.ttf",
            "fonts/Battambang-Bold.ttf",
            "Khmer S4 Regular.ttf",
            "fonts/Khmer S4 Regular.ttf",
            "Battambang-Black.ttf",
            "fonts/Battambang-Black.ttf",
        ]

    for font_path in candidates:
        if os.path.exists(font_path):
            try:
                return ImageFont.truetype(font_path, size=size)
            except Exception:
                continue

    return ImageFont.load_default()


def wrap_text_lines(draw: ImageDraw.ImageDraw, text: str, font, max_width: int, max_lines: int = 2) -> list[str]:
    words = text.split()
    if not words:
        return [text]

    lines = []
    current = ""
    for w in words:
        test_line = f"{current} {w}".strip()
        bbox = draw.textbbox((0, 0), test_line, font=font)
        line_w = bbox[2] - bbox[0]
        if line_w <= max_width or not current:
            current = test_line
        else:
            lines.append(current)
            current = w
            if len(lines) >= max_lines:
                break

    if len(lines) < max_lines and current:
        lines.append(current)

    return lines[:max_lines]


def draw_outlined_text(
    draw: ImageDraw.ImageDraw,
    pos: tuple[int, int],
    text: str,
    font,
    fill=(255, 235, 59),
    outline=(0, 0, 0),
    stroke: int = 4,
):
    x, y = pos
    for dx in range(-stroke, stroke + 1):
        for dy in range(-stroke, stroke + 1):
            if dx != 0 or dy != 0:
                draw.text((x + dx, y + dy), text, font=font, fill=outline)
    draw.text((x, y), text, font=font, fill=fill)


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


def compress_to_under_50mb(src_path: str, dst_path: str) -> str:
    """បង្រួមវីដេអូឱ្យក្រោម 50MB ដើម្បីកុំឱ្យជាប់ Error 413 លើ Telegram Bot API"""
    remove_file(dst_path)
    dur = get_duration(src_path)
    if dur <= 0:
        dur = 60.0

    target_bits = 45 * 8 * 1024 * 1024
    audio_bps = 128_000
    video_bps = max(250_000, int((target_bits / dur) - audio_bps))

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        src_path,
        "-vf",
        "scale=-2:720",
        "-c:v",
        "libx264",
        "-b:v",
        str(video_bps),
        "-preset",
        "fast",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        dst_path,
    ]
    subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
    return dst_path


def download_video_from_link(url: str, out_path: str) -> tuple[str, str]:
    remove_file(out_path)
    ydl_opts = {
        "format": "best[ext=mp4]/bestvideo[ext=mp4]+bestaudio[ext=m4a]/best",
        "outtmpl": out_path,
        "noplaylist": True,
        "quiet": True,
        "merge_output_format": "mp4",
    }
    title = "វីដេអូថ្មី"
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        if isinstance(info, dict) and info.get("title"):
            title = str(info["title"]).strip()

    if not os.path.exists(out_path) or os.path.getsize(out_path) == 0:
        raise FileNotFoundError("មិនអាចទាញយកវីដេអូពី Link នេះបានទេ។")

    return out_path, title


def extract_frames(video_path: str, prefix: str) -> list[str]:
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


def paste_smooth_horizontal(canvas: Image.Image, img: Image.Image, x_pos: int, blend_px: int = 110):
    img_rgba = img.convert("RGBA")
    w, h = img_rgba.size

    if x_pos <= 0 or blend_px <= 0:
        canvas.paste(img_rgba, (max(0, x_pos), 0), img_rgba)
        return

    fade_w = min(blend_px, w)
    mask = Image.new("L", (w, h), 255)
    mask_px = mask.load()

    for x in range(fade_w):
        alpha = int(255 * (x / fade_w))
        for y in range(h):
            mask_px[x, y] = alpha

    img_rgba.putalpha(mask)
    canvas.alpha_composite(img_rgba, dest=(x_pos, 0))


def create_collage_base(frame_paths: list[str], out_collage: str) -> str:
    w, h = 1280, 720
    canvas = Image.new("RGBA", (w, h), (15, 23, 42, 255))

    if len(frame_paths) >= 3:
        im1 = Image.open(frame_paths[0]).convert("RGB").resize((500, h), Image.Resampling.LANCZOS)
        im2 = Image.open(frame_paths[1]).convert("RGB").resize((500, h), Image.Resampling.LANCZOS)
        im3 = Image.open(frame_paths[2]).convert("RGB").resize((500, h), Image.Resampling.LANCZOS)

        canvas.paste(im1.convert("RGBA"), (0, 0))
        paste_smooth_horizontal(canvas, im2, x_pos=390, blend_px=110)
        paste_smooth_horizontal(canvas, im3, x_pos=780, blend_px=110)
    else:
        im1 = Image.open(frame_paths[0]).convert("RGB").resize((700, h), Image.Resampling.LANCZOS)
        im2 = Image.open(frame_paths[1]).convert("RGB").resize((700, h), Image.Resampling.LANCZOS)

        canvas.paste(im1.convert("RGBA"), (0, 0))
        paste_smooth_horizontal(canvas, im2, x_pos=580, blend_px=110)

    final_rgb = canvas.convert("RGB")
    remove_file(out_collage)
    final_rgb.save(out_collage, format="JPEG", quality=93)
    return out_collage


def generate_ai_thumbnail_image(collage_path: str, video_title: str, out_thumb: str) -> str | None:
    if not GEMINI_API_KEY:
        return None

    client = genai.Client(api_key=GEMINI_API_KEY)
    prompt = (
        f"Create a clean, eye-catching 16:9 YouTube thumbnail (1280x720) using the seamlessly blended multi-scene image provided "
        f"for the video titled: '{video_title}'. "
        "Keep all scenes seamlessly blended together with NO grid lines, NO borders, and NO dividing bars. "
        f"Display ONLY the video title '{video_title}' in bold Khmer text with dark outline and bright yellow/white highlight. "
        "Do NOT include view counts, reaction counts, numbers, or any creator/channel signature."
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
                    im = Image.open(io.BytesIO(raw)).convert("RGB").resize((1280, 720), Image.Resampling.LANCZOS)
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
                            im = Image.open(io.BytesIO(inline.data)).convert("RGB").resize((1280, 720), Image.Resampling.LANCZOS)
                            im.save(out_thumb, format="JPEG", quality=95)
                            return out_thumb
        except Exception:
            continue

    return None


def fallback_khmer_thumbnail(collage_path: str, video_title: str, out_thumb: str):
    img = Image.open(collage_path).convert("RGBA").resize((1280, 720), Image.Resampling.LANCZOS)

    grad = Image.new("L", (1280, 720), 0)
    grad_px = grad.load()
    for y in range(430, 720):
        alpha = int(200 * ((y - 430) / 290))
        for x in range(1280):
            grad_px[x, y] = alpha

    dark_overlay = Image.new("RGBA", (1280, 720), (10, 15, 28, 255))
    dark_overlay.putalpha(grad)
    composed = Image.alpha_composite(img, dark_overlay).convert("RGB")

    draw = ImageDraw.Draw(composed)
    font_title = load_khmer_font(46, bold=True)
    clean_title = (video_title or "វីដេអូថ្មី").strip()
    lines = wrap_text_lines(draw, clean_title, font_title, max_width=1200, max_lines=2)

    y_pos = 535 if len(lines) == 2 else 575
    for idx, line in enumerate(lines):
        color = (255, 235, 59) if idx == 0 else (255, 255, 255)
        draw_outlined_text(draw, (40, y_pos), line, font_title, fill=color, outline=(0, 0, 0), stroke=4)
        y_pos += 72

    remove_file(out_thumb)
    composed.save(out_thumb, format="JPEG", quality=95)


def build_thumbnail_workflow(video_path: str, video_title: str, out_thumb: str, prefix: str) -> str:
    frames = extract_frames(video_path, prefix)
    if len(frames) < 2:
        raise ValueError("ទាញរូបភាពពីវីដេអូបានតិចជាង ២ សន្លឹក។")

    collage_path = f"{prefix}_collage.jpg"
    try:
        create_collage_base(frames, collage_path)
        ai_out = generate_ai_thumbnail_image(collage_path, video_title, out_thumb)
        if not ai_out or not os.path.exists(out_thumb):
            fallback_khmer_thumbnail(collage_path, video_title, out_thumb)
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
        "សួស្តី! 👋 សូមជ្រើសរើសមុខងារ ២ ខាងក្រោម៖",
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
            "🤖 <b>បង្កើត ថាមនែល by AI</b>\nសូមផ្ញើ <b>Link វីដេអូ</b> ចូលមកទីនេះ ខ្ញុំនឹងយកចំណងជើង និងរូបភាពពីវីដេអូមកបង្កើតជា <b>ថាមនែល</b> ជូន!",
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
    comp_path = f"comp_{stamp}.mp4"
    thumb_path = f"ai_thumb_{stamp}.jpg"

    if mode == "DL":
        wait_msg = bot.send_message(cid, "📥 កំពុងទាញយកវីដេអូពី Link... ⏳")
        try:
            _, title = download_video_from_link(url, video_path)
            send_path = video_path

            if os.path.getsize(video_path) > MAX_TG_BYTES:
                size_mb = os.path.getsize(video_path) / (1024 * 1024)
                bot.edit_message_text(
                    f"📦 វីដេអូធំ {size_mb:.1f}MB (&gt;50MB)។ កំពុងបង្រួមឱ្យផ្ញើបានលើ Telegram...",
                    cid,
                    wait_msg.message_id,
                )
                send_path = compress_to_under_50mb(video_path, comp_path)

            bot.edit_message_text("📤 កំពុងផ្ញើវីដេអូជូនអ្នក...", cid, wait_msg.message_id)
            with open(send_path, "rb") as vf:
                bot.send_video(cid, vf, caption=f"🎬 <b>{title}</b>")
            try:
                bot.delete_message(cid, wait_msg.message_id)
            except Exception:
                pass
        except Exception as e:
            bot.edit_message_text(f"❌ បញ្ហាដោនឡូតវីដេអូ៖ {str(e)[:140]}", cid, wait_msg.message_id)
        finally:
            remove_file(comp_path)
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
                    caption=f"🖼️ <b>{title}</b>",
                )
            try:
                bot.delete_message(cid, wait_msg.message_id)
            except Exception:
                pass
        except Exception as e:
            bot.edit_message_text(f"❌ បញ្ហាបង្កើត ថាមនែល by AI៖ {str(e)[:140]}", cid, wait_msg.message_id)
        finally:
            remove_file(thumb_path)
            remove_file(comp_path)
            remove_file(video_path)

        bot.send_message(cid, "ជ្រើសរើសមុខងារបន្ត៖", reply_markup=two_buttons_menu())


if __name__ == "__main__":
    bot.remove_webhook()
    print("Bot is running...")
    bot.infinity_polling(skip_pending=True, timeout=20, long_polling_timeout=20)
