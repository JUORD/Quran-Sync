import os
import re
import math
import tempfile
from pathlib import Path
from typing import List

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="Quran Sync MP4 Renderer", version="0.2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "150"))

@app.get("/health")
def health():
    return {
        "ok": True,
        "service": "quran-sync-renderer",
        "features": ["manual-word-timing", "mp4-render"],
    }


# MP4 rendering -------------------------------------------------------------
from io import BytesIO
import json
import shutil
import subprocess
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from PIL import Image, ImageDraw, ImageFont, features


DIVINE_NAMES = {
    "الله", "الرحمن", "الرحيم", "الملك", "القدوس", "السلام", "المؤمن",
    "المهيمن", "العزيز", "الجبار", "المتكبر", "الخالق", "البارئ", "المصور",
    "الغفار", "القهار", "الوهاب", "الرزاق", "الفتاح", "العليم", "السميع",
    "البصير", "الحكم", "العدل", "اللطيف", "الخبير", "الحليم", "العظيم",
    "الغفور", "الشكور", "العلي", "الكبير", "الحفيظ", "المقيت", "الحسيب",
    "الجليل", "الكريم", "الرقيب", "المجيب", "الواسع", "الحكيم", "الودود",
    "المجيد", "الباعث", "الشهيد", "الحق", "الوكيل", "القوي", "المتين",
    "الولي", "الحميد", "المحصي", "المبدئ", "المعيد", "المحيي", "المميت",
    "الحي", "القيوم", "الواحد", "الصمد", "القادر", "المقتدر", "الأول",
    "الآخر", "الظاهر", "الباطن", "التواب", "العفو", "الرؤوف", "النور",
    "الهادي", "البديع", "الباقي", "الوارث", "الرشيد", "الصبور",
}


def normalize_arabic_token(value):
    return re.sub(r"[\u064B-\u065F\u0670\u0640،؛؟.!:]", "", value).strip()


def load_render_font(font_path, size):
    layout = ImageFont.Layout.RAQM if features.check_feature("raqm") else ImageFont.Layout.BASIC
    if font_path:
        return ImageFont.truetype(font_path, size=size, layout_engine=layout)
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
    ]
    for candidate in candidates:
        if os.path.exists(candidate):
            return ImageFont.truetype(candidate, size=size, layout_engine=layout)
    raise RuntimeError("No Arabic-capable fallback font found; upload a TTF/OTF font.")


def make_word_frame(text, font_path, output_path, opacity=1.0):
    image = Image.new("RGB", (1920, 1080), (0, 0, 0))
    draw = ImageDraw.Draw(image)
    normalized = normalize_arabic_token(text)
    color = (240, 207, 72) if normalized in DIVINE_NAMES else (255, 255, 255)

    font_size = 104
    while font_size > 28:
        font = load_render_font(font_path, font_size)
        box = draw.textbbox((0, 0), text, font=font, direction="rtl", language="ar")
        if box[2] - box[0] <= 1740 and box[3] - box[1] <= 430:
            break
        font_size -= 4

    x = (1920 - (box[2] - box[0])) / 2 - box[0]
    y = (1080 - (box[3] - box[1])) / 2 - box[1]
    alpha = max(0.0, min(1.0, float(opacity)))
    blended = tuple(round(channel * alpha) for channel in color)
    draw.text((x, y), text, font=font, fill=blended, direction="rtl", language="ar")
    image.save(output_path, format="PNG")


@app.post("/render")
async def render_mp4(
    audio_file: UploadFile = File(...),
    words_json: str = Form(...),
    clip_start: float = Form(0.0),
    clip_end: float = Form(...),
    font_file: UploadFile | None = File(None),
):
    if clip_start < 0 or clip_end <= clip_start:
        raise HTTPException(400, "clip_end must be greater than clip_start.")
    raw = await audio_file.read()
    if not raw:
        raise HTTPException(400, "The uploaded audio file is empty.")
    if len(raw) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"Audio exceeds {MAX_UPLOAD_MB} MB.")
    try:
        words = json.loads(words_json)
    except json.JSONDecodeError:
        raise HTTPException(400, "words_json must be valid JSON.")
    if not isinstance(words, list) or not words:
        raise HTTPException(400, "No timed words were supplied.")

    duration = clip_end - clip_start
    cleaned = []
    for item in words:
        if not isinstance(item, dict) or not isinstance(item.get("text"), str):
            raise HTTPException(400, "Each word must contain text, start and end.")
        try:
            start = float(item["start"])
            end = float(item["end"])
        except (KeyError, TypeError, ValueError):
            raise HTTPException(400, "Every word needs numeric start and end times.")
        if not item["text"].strip() or start < 0 or end <= start or start >= duration:
            raise HTTPException(400, "A word has invalid timing or empty text.")
        cleaned.append({"text": item["text"].strip(), "start": start, "end": min(end, duration)})

    cleaned.sort(key=lambda item: item["start"])
    for previous, current in zip(cleaned, cleaned[1:]):
        if current["start"] < previous["start"]:
            raise HTTPException(400, "Word timings must be in chronological order.")

    temp_dir = tempfile.mkdtemp(prefix="quran_sync_render_")
    audio_path = os.path.join(temp_dir, "source_audio")
    font_path = None
    try:
        with open(audio_path, "wb") as target:
            target.write(raw)

        if font_file is not None:
            font_bytes = await font_file.read()
            if not font_bytes:
                raise HTTPException(400, "Uploaded font file is empty.")
            if len(font_bytes) > 20 * 1024 * 1024:
                raise HTTPException(413, "Font file exceeds 20 MB.")
            font_path = os.path.join(temp_dir, "custom_font.ttf")
            with open(font_path, "wb") as target:
                target.write(font_bytes)

        black_path = os.path.join(temp_dir, "black.png")
        Image.new("RGB", (1920, 1080), (0, 0, 0)).save(black_path)
        sequence = []
        cursor = 0.0
        image_number = 0

        def add_frame(path, seconds):
            nonlocal image_number
            seconds = float(seconds)
            if seconds < 0.025:
                return
            sequence.append((path, seconds))
            image_number += 1

        for item in cleaned:
            start = max(cursor, 0.0, item["start"])
            end = min(duration, item["end"])
            if item["start"] > cursor:
                add_frame(black_path, item["start"] - cursor)
                start = item["start"]
            if end > start:
                word_duration = end - start
                fade_seconds = 0.3
                frame_step = 1.0 / 30.0
                if word_duration < fade_seconds * 2:
                    frame_count = max(1, int(math.ceil(word_duration / frame_step)))
                    frame_durations = [word_duration / frame_count] * frame_count
                    for frame_index, frame_duration in enumerate(frame_durations):
                        elapsed = (frame_index + 0.5) * frame_duration
                        opacity = min(1.0, elapsed / fade_seconds, (word_duration - elapsed) / fade_seconds)
                        word_path = os.path.join(temp_dir, f"word_{image_number:05d}.png")
                        make_word_frame(item["text"], font_path, word_path, opacity)
                        add_frame(word_path, frame_duration)
                else:
                    fade_frames = max(1, int(round(fade_seconds / frame_step)))
                    for frame_index in range(fade_frames):
                        opacity = (frame_index + 1) / fade_frames
                        word_path = os.path.join(temp_dir, f"word_{image_number:05d}.png")
                        make_word_frame(item["text"], font_path, word_path, opacity)
                        add_frame(word_path, frame_step)
                    hold_duration = word_duration - 2 * fade_seconds
                    if hold_duration > 0.01:
                        word_path = os.path.join(temp_dir, f"word_{image_number:05d}.png")
                        make_word_frame(item["text"], font_path, word_path, 1.0)
                        add_frame(word_path, hold_duration)
                    for frame_index in range(fade_frames - 1, -1, -1):
                        opacity = frame_index / fade_frames
                        word_path = os.path.join(temp_dir, f"word_{image_number:05d}.png")
                        make_word_frame(item["text"], font_path, word_path, opacity)
                        add_frame(word_path, frame_step)
                cursor = end
        if cursor < duration:
            add_frame(black_path, duration - cursor)
        if not sequence:
            raise HTTPException(400, "No visible word intervals were found.")

        concat_path = os.path.join(temp_dir, "frames.txt")
        with open(concat_path, "w", encoding="utf-8") as manifest:
            for path, seconds in sequence:
                safe_path = path.replace("'", "'\\''")
                manifest.write(f"file '{safe_path}'\n")
                manifest.write(f"duration {seconds:.6f}\n")
            manifest.write(f"file '{sequence[-1][0]}'\n")

        output_path = os.path.join(temp_dir, "quran-sync-1080p.mp4")
        command = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "concat", "-safe", "0", "-i", concat_path,
            "-ss", str(clip_start), "-i", audio_path,
            "-t", str(duration),
            "-map", "0:v:0", "-map", "1:a:0",
            "-vf", "fps=30,format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart", "-shortest",
            output_path,
        ]
        completed = subprocess.run(command, capture_output=True, text=True, timeout=1800)
        if completed.returncode != 0 or not os.path.exists(output_path):
            raise RuntimeError(completed.stderr[-3000:] or "FFmpeg render failed.")

        return FileResponse(
            output_path,
            media_type="video/mp4",
            filename="quran-sync-1920x1080.mp4",
            background=BackgroundTask(shutil.rmtree, temp_dir, ignore_errors=True),
        )
    except HTTPException:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise
    except subprocess.TimeoutExpired:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise HTTPException(504, "Video rendering exceeded the 30-minute limit.")
    except Exception as exc:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise HTTPException(500, f"MP4 render failed: {type(exc).__name__}: {exc}")
