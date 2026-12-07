import os
import re
import yt_dlp
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

# ដាក់ Token របស់អ្នក
TOKEN = "8286034659:AAEc3xeBsxUGY_yKgR5mRcV04_FG_5gweuY"

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "សួស្តី! 👋 សូមផ្ញើ Link វីដេអូ (TikTok, Facebook, YouTube, IG...) មកទីនេះ ខ្ញុំនឹងទាញយកឱ្យអ្នកភ្លាម!"
    )

def download_video(url: str):
    output_filename = "downloaded_video.mp4"
    if os.path.exists(output_filename):
        os.remove(output_filename)

    ydl_opts = {
        'format': 'best[ext=mp4]/best',
        'outtmpl': output_filename,
        'noplaylist': True,
        'quiet': True,
        'max_filesize': 50 * 1024 * 1024,
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([url])

    return output_filename

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text or ""
    url_match = re.search(r'(https?://[^\s]+)', text)
    if not url_match:
        await update.message.reply_text("សូមផ្ញើជា Link វីដេអូដែលត្រឹមត្រូវ។")
        return

    url = url_match.group(0)
    status_msg = await update.message.reply_text("កំពុងទាញយកវីដេអូ សូមរង់ចាំបន្តិច... ⏳")

    try:
        video_path = download_video(url)
        await status_msg.edit_text("កំពុងផ្ញើវីដេអូជូនអ្នក... 📤")

        with open(video_path, 'rb') as video_file:
            await update.message.reply_video(
                video=video_file,
                caption="ទាញយកបានជោគជ័យ! ✅"
            )

        await status_msg.delete()
        if os.path.exists(video_path):
            os.remove(video_path)

    except Exception as e:
        await status_msg.edit_text(
            f"មានបញ្ហាក្នុងការទាញយក! ❌\n(អាចមកពីវីដេអូមានទំហំធំជាង 50MB ឬ Link ជា Private)\nកំហុស៖ {str(e)[:100]}"
        )

def main():
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    print("Bot កំពុងដំណើរការ...")
    app.run_polling()

if __name__ == "__main__":
    main()
