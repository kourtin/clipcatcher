from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.responses import FileResponse
from pydantic import BaseModel
import subprocess, json, os, sys
import yt_dlp  # Download YouTube videos
import time
import uuid
import threading

from backend.clip_catcher import (
    download_audio,
    download_video,
    transcribe_audio,
    analyze_with_llm,
    generate_ffmpeg_commands
)

from dotenv import load_dotenv
load_dotenv()

# Cache directory for datas
CACHE_DIR = os.path.abspath(os.getenv("CACHE_DIR"))
# Global state storage
JOB_STATUS = {}

app = FastAPI()

from fastapi.middleware.cors import CORSMiddleware

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],  # ou ["*"] pour tester
    allow_methods=["*"],
    allow_headers=["*"],
)

class InputData(BaseModel):
    url: str

# To create an ASCII titles
import re
def safe_slug(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^\w\s-]", "", text)  # supprime emojis & symboles
    text = re.sub(r"\s+", "_", text)
    return text[:60]

@app.post("/process")
def process_video(data: InputData):
    YOUTUBE_URL = data.url

    # To retrieve real-time progress
    job_id = str(uuid.uuid4())
    JOB_STATUS[job_id] = {"percent": 0, "step": "Starting"}

    def run():
        # ----- Extract video ID from URL
        JOB_STATUS[job_id] = {"percent": 5, "step": "Extracting video ID from URL"}
        with yt_dlp.YoutubeDL() as ydl:
            info = ydl.extract_info(YOUTUBE_URL, download=False)
            video_id = info['id']

        # ----- Create cache directory
        os.makedirs(CACHE_DIR, exist_ok=True)

        # ----- Download both the audio and the video
        JOB_STATUS[job_id] = {"percent": 10, "step": "Downloading audio"}
        audio_path, _ = download_audio(YOUTUBE_URL, video_id)
        JOB_STATUS[job_id] = {"percent": 20, "step": "Downloading video"}
        video_file = download_video(YOUTUBE_URL, video_id)

        # ----- Transcribe the audio => segments:
        JOB_STATUS[job_id] = {"percent": 30, "step": "Transcribing (this may take several minutes)..."}
        # Path to the cache file containing the segmented transcript:
        segments_cache = os.path.join(CACHE_DIR, f"{video_id}_segments.json")
        # Check for cached segments, and if not, cache the segments:
        if os.path.exists(segments_cache):
            print(f"Using cached segments: {segments_cache}")
            with open(segments_cache, "r", encoding="utf-8") as f:
                segments = json.load(f)
        else:
            segments = transcribe_audio(audio_path)
            if segments is None:
                print("Transcription failed!")
                return
            # Cache the segments
            with open(segments_cache, "w", encoding="utf-8") as f:
                json.dump(segments, f, indent=2)
            print(f"Segments cached to: {segments_cache}")

        # ----- Retrieving video duration with FFprobe:
        probe_cmd = f'ffprobe -v quiet -print_format json -show_format "{video_file}"'
        # Reads the video metadata and extracts the total duration
        result = subprocess.run(probe_cmd, shell=True, capture_output=True, text=True)
        video_info = json.loads(result.stdout)
        duration = float(video_info['format']['duration'])

        # ----- Extract the best moments:
        JOB_STATUS[job_id] = {"percent": 60, "step": "Analyzing with LLM"}
        # Use LLM to identify key moments
        key_moments_cache = os.path.join(CACHE_DIR, f"{video_id}_key_moments.json")
        if os.path.exists(key_moments_cache):
            print(f"Using cached key moments: {key_moments_cache}")
            with open(key_moments_cache, "r", encoding="utf-8") as f:
                moments = json.load(f)
        else:
            moments = analyze_with_llm(segments, duration)

        if not moments:
            return {"error": "No moments found"}
        #
        # Sort the moments in chronological order (by timestamp (ascending))
        moments = sorted(moments, key=lambda m: m["timestamp"])
        #
        # Displaying identified moments:
        print(f"\nIdentified {len(moments)} key moments:")
        for i, m in enumerate(moments, 1):
            print(f"  {i}. @{m['timestamp']:.0f}s ({m['duration']:.0f}s): {m['description']}")

        # ----- Generate highlights:
        JOB_STATUS[job_id] = {"percent": 80, "step": "Generating highlights"}
        print("\nGenerating highlights...")

        # Get video title for folder name
        with yt_dlp.YoutubeDL() as ydl:
            video_info = ydl.extract_info(YOUTUBE_URL, download=False)
            video_title = video_info.get('title', video_id).replace('/', '_').replace('\\', '_').replace(':', '_').replace('*', '_').replace('?', '_').replace('"', '_').replace('<', '_').replace('>', '_').replace('|', '_')
            video_title = safe_slug(video_title)

        # Creation of the results folder = highlights/<video_id>_<titre>:
        result_dir = os.path.join(os.path.abspath("highlights"), f"{video_id}_{video_title}")
        os.makedirs(result_dir, exist_ok=True)

        # Check for cached clips, and if not, cache the segments:
        JOB_STATUS[job_id] = {"percent": 90, "step": "Generating the final clip of highlights"}
        final_clip_file = os.path.join(result_dir, f"{video_id}_clips.mp4")

        if os.path.exists(final_clip_file):
            print(f"Using cached final clip: {final_clip_file}")
        else:
            # Generating FFmpeg commands for extracting key moments from the video:
            commands = generate_ffmpeg_commands(moments, video_file, result_dir)
            # Executing cmd commands:
            clips_cache = os.path.join(result_dir, f"{video_id}_clips.txt")
            with open(clips_cache, "w", encoding="utf-8") as f:
                for idx, (cmd, text, timestamp, clip_name) in enumerate(commands):
                    print(f"\nHighlight {idx + 1}: {text}")
                    subprocess.run(cmd, shell=True)
                    f.write(f"file '{clip_name}'\n")
            # Generating the final video
            cmd = f'ffmpeg -f concat -safe 0 -i "{clips_cache}" -c copy "{final_clip_file}"'
            subprocess.run(cmd, shell=True)

        # ----- Create reasons text file
        reasons_file = os.path.join(result_dir, "clip_reasons.txt")
        with open(reasons_file, "w", encoding="utf-8") as f:
            f.write(f"Video: {video_title}\n")
            f.write(f"Video ID: {video_id}\n")
            f.write(f"URL: {YOUTUBE_URL}\n")
            f.write(f"\n{'=' * 80}\n\n")
            for i, m in enumerate(moments, 1):
                f.write(f"Clip {i:03d}: highlight_{i:03d}_{m['timestamp']:.0f}s.mp4\n")
                f.write(f"Timestamp: {m['timestamp']:.0f}s ({m['timestamp'] // 60:.0f}m {m['timestamp'] % 60:.0f}s)\n")
                f.write(f"Duration: {m['duration']}s\n")
                f.write(f"Reason: {m['description']}\n")
                f.write(f"\n{'-' * 80}\n\n")

        JOB_STATUS[job_id] = {
            "percent": 100,
            "step": "Done",
            "result": {
                "job_id": job_id,
                "video_id": video_id,
                "output_folder": f"/highlights/{os.path.basename(result_dir)}",
                "video_clips": f"/highlights/{os.path.basename(result_dir)}/{os.path.basename(final_clip_file)}",
                "moments": moments
            }
        }

        print(f"\n✅ Highlights saved in: {result_dir}")
        print(f"✅ Reasons saved in: {reasons_file}")


    threading.Thread(target=run).start()

    return {
        "job_id": job_id,
        #"video_id": video_id,
        #"output_folder": result_dir,
        #"video_clips": final_clip_file,
        #"moments": moments
    }

# Endpoint SSE to retrieve real-time progress
@app.get("/progress/{job_id}")
def progress(job_id: str):
    def event_stream():
        while True:
            if job_id not in JOB_STATUS:
                yield "data: {}\n\n"
                time.sleep(1)
                continue

            data = JOB_STATUS[job_id]
            yield f"data: {json.dumps(data)}\n\n"

            if data["percent"] >= 100:
                break

            time.sleep(1)

    return StreamingResponse(event_stream(), media_type="text/event-stream")

import zipfile

@app.get("/download/{video_id}")
def download_zip(video_id: str):
    base = [d for d in os.listdir("highlights") if d.startswith(video_id)][0]
    folder = os.path.join("highlights", base)
    zip_path = f"{folder}.zip"

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
        for file in os.listdir(folder):
            if file.endswith(".mp4"):
                zipf.write(
                    os.path.join(folder, file),
                    arcname=file
                )

    return FileResponse(zip_path, filename=f"{video_id}_clips.zip")

from fastapi.staticfiles import StaticFiles
app.mount("/highlights", StaticFiles(directory="highlights"), name="highlights")