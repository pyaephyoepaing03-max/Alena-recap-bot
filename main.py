import os
import asyncio
import tempfile
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
from openai import OpenAI
from google.cloud import texttospeech
from google.oauth2 import service_account
import json

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY")
GOOGLE_JSON_STR = os.environ.get("GOOGLE_CREDENTIALS_JSON")

client = OpenAI(api_key=OPENAI_API_KEY)

def get_tts_client():
    info = json.loads(GOOGLE_JSON_STR)
    creds = service_account.Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    return texttospeech.TextToSpeechClient(credentials=creds)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "မင်္ဂလာပါ! Alena Recap Bot မှ ကြိုဆိုပါတယ်။\n"
        "ဗီဒီယို သို့မဟုတ် အသံဖိုင် ပို့ပေးပါ။ "
        "မြန်မာအကျဉ်းချုပ်၊ စာတန်းထိုးနဲ့ အသံဖိုင် ပြန်ပေးပါမယ်။"
    )

async def handle_media(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    media = msg.video or msg.audio or msg.voice or msg.document
    if not media:
        return
    status_msg = await msg.reply_text("⏳ ဗီဒီယိုကို လုပ်ဆောင်နေပါတယ်...")

    try:
        tg_file = await media.get_file()
        with tempfile.TemporaryDirectory() as tmp:
            video_path = os.path.join(tmp, "input.mp4")
            await tg_file.download_to_drive(video_path)

            with open(video_path, "rb") as f:
                transcript = client.audio.transcriptions.create(
                    model="whisper-1",
                    file=f,
                    response_format="verbose_json",
                    timestamp_granularities=["segment"],
                )

            segments = [
                {"start": s.start, "end": s.end, "text": s.text}
                for s in (transcript.segments or [])
            ]

            # Translate to Myanmar
            texts = [seg["text"].strip() for seg in segments]
            joined = "\n".join(f"[{i}] {t}" for i, t in enumerate(texts))
            prompt = (
                "အောက်ပါ စာကြောင်းတွေကို မြန်မာဘာသာသို့ ဘာသာပြန်ပါ။ "
                "နံပါတ်တံဆိပ် [0], [1] စသည်တို့ကို မပြောင်းပါနဲ့။\n\n"
                f"{joined}"
            )
            resp = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": prompt}],
            )
            translated = resp.choices[0].message.content.strip().split("\n")
            my_segments = []
            for i, seg in enumerate(segments):
                t = translated[i] if i < len(translated) else seg["text"]
                t = t.split("]", 1)[-1].strip() if "]" in t else t
                my_segments.append({"start": seg["start"], "end": seg["end"], "text": t})

            # Build SRT
            def fmt(sec):
                h = int(sec // 3600)
                m = int((sec % 3600) // 60)
                s = int(sec % 60)
                ms = int((sec - int(sec)) * 1000)
                return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

            srt_lines = []
            for i, seg in enumerate(my_segments, 1):
                srt_lines.append(
                    f"{i}\n{fmt(seg['start'])} --> {fmt(seg['end'])}\n{seg['text']}\n"
                )
            srt_content = "\n".join(srt_lines)
            srt_path = os.path.join(tmp, "subtitle.srt")
            with open(srt_path, "w", encoding="utf-8") as f:
                f.write(srt_content)

            # Recap
            recap_resp = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{
                    "role": "user",
                    "content": (
                        "အောက်ပါ ဗီဒီယိုစာသားကို မြန်မာဘာသာနဲ့ "
                        "အဓိကအချက် ၅ ချက် အကျဉ်းချုပ်ပေးပါ။\n\n"
                        + "\n".join(s["text"] for s in my_segments)
                    ),
                }],
            )
            recap_text = recap_resp.choices[0].message.content

            # TTS Myanmar
            tts_client = get_tts_client()
            synthesis_input = texttospeech.SynthesisInput(text=recap_text)
            voice = texttospeech.VoiceSelectionParams(
                language_code="my-MM", name="my-MM-Standard-A"
            )
            audio_config = texttospeech.AudioConfig(
                audio_encoding=texttospeech.AudioEncoding.MP3
            )
            tts_resp = tts_client.synthesize_speech(
                input=synthesis_input, voice=voice, audio_config=audio_config
            )
            voice_path = os.path.join(tmp, "recap_voice.mp3")
            with open(voice_path, "wb") as f:
                f.write(tts_resp.audio_content)

            await status_msg.edit_text("✅ ပြီးပါပြီ။ ရလဒ်များ ပို့နေပါတယ်...")
            await msg.reply_text(f"📝 မြန်မာ အကျဉ်းချုပ်:\n\n{recap_text}")
            await msg.reply_document(open(srt_path, "rb"), filename="Alena_subtitle_my.srt")
            await msg.reply_audio(open(voice_path, "rb"), title="Alena Recap Voice")

    except Exception as e:
        await status_msg.edit_text(f"❌ အမှားဖြစ်သွားပါတယ်: {e}")

def main():
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(
        filters.VIDEO | filters.AUDIO | filters.VOICE | filters.Document.ALL,
        handle_media
    ))
    app.run_polling()

if __name__ == "__main__":
    main()
