# Quran Sync — MP4 rendering service

The website uses manual word timing. No speech-recognition or forced-alignment model is required.

## What the service does

- Accepts the original audio file and manually supplied word start/end times.
- Renders a 1920×1080, 30 fps MP4 with a black background and one word visible at a time.
- Fades each word in over 300 ms and out over 300 ms.
- Uses white text and highlights recognized Divine Names in yellow.
- Combines the rendered frames with the selected audio excerpt.

## Run

Requires Python 3.10–3.12 and FFmpeg installed and available on PATH.

```bash
cd backend
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 8000
```

Health check: GET /health

## MP4 export

Send multipart form data to POST /render:

- audio_file: original audio file
- words_json: JSON array with each word's clip-relative start and end times
- clip_start: selected excerpt start in the original recording
- clip_end: selected excerpt end in the original recording
- font_file: optional TTF/OTF font upload (Lazer Regular)

Example words_json:

```json
[{"text":"بِسْمِ","start":0.4,"end":0.8},{"text":"اللَّهِ","start":0.8,"end":1.4}]
```

If no font is uploaded, the server uses its installed DejaVu fallback. Rendering is server-side and may take time on CPU.

## Deployment

Deploy this folder as a Python web service with FFmpeg available. Set the frontend's export service URL to the deployed service's base URL. The repository does not contain a hosted endpoint or credentials yet.