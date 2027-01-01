# Quran Sync — Arabic alignment service

This service performs **forced alignment**: it takes the exact Arabic text supplied by the user and estimates word start/end times from the uploaded recitation. It does not invent text through speech recognition.

## Important

- Arabic alignment uses WhisperX's Hugging Face default model: `jonatasgrosman/wav2vec2-large-xlsr-53-arabic`.
- This model is large. First startup downloads model weights and can take time.
- CPU mode is the default and can be slow. A server with a supported GPU is recommended for practical use.
- Quranic recitation, tajweed, long madd, pauses, and differences in Uthmani spelling can reduce alignment accuracy. Always review the returned timestamps.
- The service does not yet render MP4 files.

## Run

Requires Python 3.10–3.12 and FFmpeg installed and available on PATH.

```bash
cd backend
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 8000
```

Health check: `GET /health`

## Align request

Send multipart form data to `POST /align`:

- `audio_file`: the original audio file
- `segments_json`: JSON array of the manually entered text lines, e.g. `["بسم الله الرحمن الرحيم","الحمد لله رب العالمين"]`
- `clip_start`: start of the chosen excerpt in seconds, measured in the original recording
- `clip_end`: end of the chosen excerpt in seconds, measured in the original recording

The response preserves the user's original words and segment grouping, and returns each word's start/end time in seconds relative to the **full original audio**.

## MP4 export

The service also exposes `POST /render` and returns an MP4 file encoded as H.264/AAC at 1920×1080, 30 fps.

Send multipart form data:

- `audio_file`: the original audio file
- `words_json`: JSON array of words with clip-relative `start` and `end` times, for example `[{"text":"بسم","start":0.4,"end":0.8},{"text":"الله","start":0.8,"end":1.4}]`
- `clip_start`: selected excerpt start in the original recording
- `clip_end`: selected excerpt end in the original recording
- `font_file`: optional TTF/OTF font upload (the frontend forwards the selected Lazer Regular file)

The renderer creates a black 1920×1080 frame for each timed word, fades each word in over 300 ms and fades it out over 300 ms, keeps ordinary words white, highlights recognized Divine Names in yellow, and combines the frames with the selected audio excerpt. Gaps between timed words are black. The output is downloaded as `quran-sync-1920x1080.mp4`.

If no font is uploaded, the server uses its installed DejaVu fallback. For the intended typography, upload the Lazer Regular font file. Rendering is server-side and can take time on CPU.

## Deployment

Deploy this folder as a Python web service with FFmpeg available. Set the frontend's alignment API URL to the deployed service's base URL. Do not expose a private server or API key in public frontend code. The repository does not contain a hosted endpoint or credentials yet.
