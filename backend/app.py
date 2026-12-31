import os
import re
import tempfile
from pathlib import Path
from typing import List

import numpy as np
import whisperx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="Quran Sync Arabic Forced Aligner", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

DEVICE = os.getenv("ALIGN_DEVICE", "cpu")
MODEL_NAME = os.getenv(
    "ARABIC_ALIGN_MODEL",
    "jonatasgrosman/wav2vec2-large-xlsr-53-arabic",
)
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "150"))
align_model = None
align_metadata = None


def get_aligner():
    global align_model, align_metadata
    if align_model is None:
        align_model, align_metadata = whisperx.load_align_model(
            language_code="ar",
            device=DEVICE,
            model_name=MODEL_NAME,
        )
    return align_model, align_metadata


def clean_word(word: str) -> str:
    # Keep the user's original display text elsewhere; normalize only the
    # matching text sent to the acoustic aligner.
    word = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", word)
    return word.strip()


@app.get("/health")
def health():
    return {
        "ok": True,
        "service": "quran-sync-aligner",
        "model_loaded": align_model is not None,
        "language": "ar",
        "device": DEVICE,
    }


@app.post("/align")
async def align_audio(
    audio_file: UploadFile = File(...),
    segments_json: str = Form(...),
    clip_start: float = Form(0.0),
    clip_end: float = Form(...),
):
    if clip_start < 0 or clip_end <= clip_start:
        raise HTTPException(400, "clip_end must be greater than clip_start.")
    raw = await audio_file.read()
    if not raw:
        raise HTTPException(400, "The uploaded audio file is empty.")
    if len(raw) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"Audio exceeds {MAX_UPLOAD_MB} MB.")

    import json
    try:
        segments = json.loads(segments_json)
    except json.JSONDecodeError:
        raise HTTPException(400, "segments_json must be valid JSON.")
    if not isinstance(segments, list) or not segments:
        raise HTTPException(400, "Add at least one text segment.")
    if any(not isinstance(s, str) or not s.strip() for s in segments):
        raise HTTPException(400, "Every segment must be a non-empty string.")

    original_words = []
    align_words = []
    segment_word_counts = []
    for segment_index, segment in enumerate(segments):
        words = segment.split()
        segment_word_counts.append(len(words))
        for word in words:
            original_words.append({"text": word, "segment_index": segment_index})
            align_words.append(clean_word(word))

    transcript = " ".join(w for w in align_words if w)
    if not transcript:
        raise HTTPException(400, "No alignable Arabic text was found.")

    suffix = Path(audio_file.filename or "recording.wav").suffix or ".audio"
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp:
            temp.write(raw)
            temp_path = temp.name

        audio = whisperx.load_audio(temp_path)
        sample_rate = 16000
        start_sample = int(clip_start * sample_rate)
        end_sample = min(len(audio), int(clip_end * sample_rate))
        if start_sample >= len(audio) or end_sample <= start_sample:
            raise HTTPException(400, "The selected clip is outside the audio duration.")
        clip = np.asarray(audio[start_sample:end_sample], dtype=np.float32)

        model, metadata = get_aligner()
        aligned = whisperx.align(
            [{"start": 0.0, "end": len(clip) / sample_rate, "text": transcript}],
            model,
            metadata,
            clip,
            DEVICE,
            return_char_alignments=False,
        )
        found = aligned.get("word_segments", [])
        if len(found) != len(original_words):
            raise HTTPException(
                422,
                "The aligner could not match every supplied word. Check the text/audio and try shorter segments.",
            )

        result = []
        cursor = 0
        for segment_index, count in enumerate(segment_word_counts):
            segment_result = []
            for _ in range(count):
                word_time = found[cursor]
                original = original_words[cursor]
                if word_time.get("start") is None or word_time.get("end") is None:
                    raise HTTPException(422, "One or more words could not be timed reliably.")
                segment_result.append({
                    "text": original["text"],
                    "start": round(float(word_time["start"]) + clip_start, 3),
                    "end": round(float(word_time["end"]) + clip_start, 3),
                    "confidence": word_time.get("score"),
                })
                cursor += 1
            result.append({"segment_index": segment_index, "words": segment_result})

        return {
            "language": "ar",
            "model": MODEL_NAME,
            "clip_start": clip_start,
            "clip_end": clip_end,
            "segments": result,
            "warning": "راجع التوقيتات على التلاوة قبل التصدير؛ المحاذاة الصوتية قد تخطئ مع اختلاف الرواية أو الوقف أو النص.",
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(500, f"Alignment failed: {type(exc).__name__}: {exc}")
    finally:
        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)
