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

## Deployment

Deploy this folder as a Python web service with FFmpeg available. Set the frontend's alignment API URL to the deployed service's base URL. Do not expose a private server or API key in public frontend code. The repository does not contain a hosted endpoint or credentials yet.
