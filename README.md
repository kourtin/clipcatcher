#     ClipCatcher - YouTube Highlight Extractor

This application automatically extracts the most valuable moments (highlights) from a YouTube video using AI-powered content analysis, and generates a condensed highlights video.

It combines the following technologies:

- **Backend**: FastAPI, yt_dlp, FFmpeg, audio transcription models, and LLM (Large Language Model) for intelligent highlight detection.

- **Frontend**: React/Next.js for real-time visualization and download of extracted clips.

The goal is to provide a fully automated workflow, from video download to highlights compilation.

## Features / Functionalities of the Application

The application offers a rich set of features for both automation and user interaction:
- **Automated Video Processing**
  - Downloads and transcribes YouTube videos automatically.
  - Extracts highlights without manual editing.
- **Real-time Progress Monitoring**
  - SSE-based live updates for download, transcription, analysis, and clip generation.
  - Progress bar and step description for better UX.
- **Highlight Management**
  - Lists all detected highlights with timestamp, duration, and description.
  - Displays clips individually and allows users to preview them.
- **Final Video Compilation**
  - Automatically concatenates all highlight clips into a single video.
  - Generates an accompanying text file with details of each highlight.
- **Download Options**
  - Download individual clips or the complete ZIP archive of highlights.
  - Accessible static storage of generated clips.
- **Caching & Reusability**
  - Segments, analysis results, and clips are cached to avoid redundant processing.
  - Efficient for repeated analysis of the same video.
- **User-Friendly Frontend**
  - Intuitive interface with input field, progress bar, highlight cards, and video preview.
  - Seamless integration with backend for full automation.

## Overall Architecture
The application architecture can be summarized as follows:
```
 ┌───────────────┐        ┌───────────────┐
 │     User      │ -----> │  Frontend UI  │
 └───────────────┘        └───────────────┘
                                  |
                                  v
                          ┌───────────────┐
                          │  FastAPI API  │
                          └───────────────┘
                                  |
    ┌──────────────┬──────────────┬───────────────┬─────────────┐
    v              v              v               v             v
 Video/Audio    Audio          LLM Analysis   FFmpeg Clip    Storage
  Download     Transcription   Key Moments    Generation     Management
```

## Backend Features
1. **Video/Audio Download**
   - Downloads video and audio separately using yt_dlp. 
   - Files are stored in a cache directory to avoid repeated downloads. 
   - Creates a dedicated folder for each processed video.
2. **Audio Transcription**
   - Splits audio into segments for transcription. 
   - Saves segments in a JSON file for reuse. 
   - Optimized for long videos.
3. **Key Moment Analysis**
   - Uses a LLM to detect the most relevant highlights from transcribed segments.
   - Each highlight includes:
     - **Timestamp** (start)
     - **Duration**
     - **Description text**
4. **Clip Generation**
   - Extracts video segments using FFmpeg. 
   - Concatenates clips to produce the final highlights video. 
   - Generates a clip_reasons.txt file listing each highlight and the reason for selection.
5. **Real-time Progress Tracking**
   - Endpoint /progress/{job_id} streams progress via Server-Sent Events (SSE).
   - Tracks major steps: downloading, transcription, analysis, and clip generation.
6. **Download**
   - Endpoint /download/{video_id} provides a ZIP file containing all highlights.
   - Videos and text files remain accessible via the static /highlights endpoint.

## Frontend Features
The frontend allows users to:
1. **Enter a YouTube URL.** 
2. **Preview the original video.**
3. **Track extraction progress in real-time (progress bar + current step).**
4. **View detected highlights with text descriptions.**
5. **Watch the final highlights video.**
6. **Download all clips as a ZIP file.**

## Generated File Structure
```
highlights/
└── <video_id>_<slug_title>/
    ├── <video_id>_clips.mp4
    ├── clip_reasons.txt
    ├── highlight_001_<timestamp>.mp4
    ├── highlight_002_<timestamp>.mp4
    └── ...
```

## Requirements

- Python 3.10+
- FFmpeg (installed and available in PATH)
- Ollama server with a supported model (default: `gemma3:27b-it-qat`)
- GPU recommended for faster transcription (CPU fallback available)

## Installation

1. **Clone or download this repository**

2. **Install Python dependencies**:
```bash
    pip install -r requirements.txt 
```

3. **Install FFmpeg**:
   - Windows: Download from [ffmpeg.org](https://ffmpeg.org/download.html) or use `winget install ffmpeg`
   - macOS: `brew install ffmpeg`
   - Linux: `sudo apt install ffmpeg`

4. **Set up Ollama**:
   - Install Ollama from [ollama.ai](https://ollama.ai)
   - Pull the model: `ollama pull gemma3:27b-it-qat`
   - Ensure Ollama server is running

## Configuration

Create a `.env` file based on `.env.example`:

```bash
    cp .env.example .env
```

Edit `.env` to customize settings:

| Variable | Default                  | Description |
|----------|--------------------------|-------------|
| `HIGHLIGHT_RATIO` | `0.05`                   | Percentage of video to extract as highlights (0.05 = 5%) |
| `AVG_CLIP_LENGTH` | `30`                     | Target average clip length in seconds |
| `OLLAMA_ENDPOINT` | `http://localhost:11434` | Ollama API endpoint |
| `OLLAMA_API_KEY` | `""`                     | Optional API key for remote Ollama |
| `OLLAMA_MODEL` | `gemma3:27b-it-qat`      | Ollama model to use for analysis |
| `OLLAMA_CONTEXT_SIZE` | `65536`                    | The Ollama context size - Long contexte (64k tokens) |
| `CACHE_DIR` | `cache`                  | Cache directory for downloads |
| `FFMPEG_LOCATION` | `E:/LIBS_DEV/ffmpeg/bin`                  | The ffmpeg location |
| `YT_COOKIES_FILE` | `""`                     | Path to cookies.txt for YouTube Premium (optional) |

## Usage

### Step 1 — Start the backend (real-time API)
- Start the API on port 8000:
```bash
  uvicorn backend.app:app --reload --port 8000
```

- Quick checks to verify the API is running:
  - [http://localhost:8000/docs](http://localhost:8000/docs) → the documentation should be displayed.

### Step 2 — Serve the frontend
- In a second terminal:
  - Navigate to the frontend folder:
  ```bash
    cd frontend
  ```
  - Start the Next.js application:
  ```bash
    pnpm dev
  ```
    - Open [http://localhost:3000](http://localhost:3000) in your browser.

### Use the application
- Enter, for example, the URL [https://www.youtube.com/watch?v=tXaFIXpY7mI](https://www.youtube.com/watch?v=tXaFIXpY7mI) in the input field and click Analyze.


## Caching

The script caches files in the `cache/` directory:
- `{video_id}.mp3` - Downloaded audio
- `{video_id}.mp4` - Downloaded video
- `{video_id}_segments.json` - Transcription segments

Delete cached files to force re-download or re-transcription.

## YouTube Premium / Private Videos

To access age-restricted, premium, or private videos:

1. Install a browser extension like "Get cookies.txt LOCALLY"
2. Export cookies from YouTube while logged in
3. Set `YT_COOKIES_FILE` in `.env` to the path of your cookies file

## Performance Tips

- **GPU Acceleration**: Install CUDA-enabled PyTorch for 5-10x faster transcription
- **Remote Ollama**: Use a powerful remote server for LLM analysis by setting `OLLAMA_ENDPOINT` and `OLLAMA_API_KEY`
- **Model Selection**: Larger models produce better results but are slower. Try `llama3.1:70b` for best quality or `gemma2:9b` for speed

## Troubleshooting

**"CUDA not available, using CPU"**
- Transcription will be slower but still works. Install CUDA toolkit and GPU-enabled PyTorch for acceleration.

**"No moments identified by LLM!"**
- Check that Ollama server is running: `ollama list`
- Verify model is available: `ollama pull gemma3:27b-it-qat`
- Review Ollama logs for errors

**FFmpeg errors**
- Ensure FFmpeg is installed and in PATH: `ffmpeg -version`
- Try re-downloading the video (delete cached files)
