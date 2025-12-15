import os
import subprocess
import sys
import json
import yt_dlp  # Download YouTube videos
from faster_whisper import WhisperModel  # Transcrire audio → texte
from ollama import Client  # Appeler un modèle LLM local via Ollama
from pydantic import BaseModel  # Définir des structures de données valides
from dotenv import load_dotenv  # Charger les variables depuis un fichier .env

# Load environment variables
load_dotenv()

# ---------- GET CONFIG
# Percentage of video to extract as highlights (0.05 => 5%):
HIGHLIGHT_RATIO = float(os.getenv("HIGHLIGHT_RATIO"))
# Estimated average clip length:
# ONLY used to calculate how many clips to extract and for LLM guidance (actual durations are chosen naturally by the LLM based on content)
AVG_CLIP_LENGTH = int(os.getenv("AVG_CLIP_LENGTH"))
# Local Ollama server URL:
OLLAMA_ENDPOINT = os.getenv("OLLAMA_ENDPOINT")
# API key if requested by the Ollama server (generally not needed locally)
OLLAMA_API_KEY = os.getenv("OLLAMA_API_KEY")
# Name of the LLM model to use (Gemma 3, here with QAT quantization)
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL")
# The Ollama context size - Long contexte (64k tokens):
OLLAMA_CONTEXT_SIZE = int(os.getenv("OLLAMA_CONTEXT_SIZE"))
# Cache directory for downloads:
CACHE_DIR = os.path.abspath(os.getenv("CACHE_DIR"))
# Path to cookies.txt for YouTube Premium (export from browser using an extension like "Get cookies.txt"):
YT_COOKIES_FILE = os.getenv("YT_COOKIES_FILE")
# The ffmpeg location:
FFMPEG_LOCATION = os.getenv("FFMPEG_LOCATION")


# ---------- Data stuctures
# A structure that represents an interesting moment in the video
class Moment(BaseModel):
    timestamp: int  # Start time in seconds
    duration: int  # Duration in seconds
    description: str  # Why this moment is interesting
#
# A structure that represents the complete analysis of the highlights - a list of Moment-type objects.
class HighlightAnalysis(BaseModel):
    moments: list[Moment]


# ---------- Download YouTube audio as mp3 (with caching)
def download_audio(url, video_id):
    """
    Download the audio from a YouTube video as an MP3 file using yt-dlp.
    :param url: the YouTube URL of the video
    :param video_id: a unique identifier (e.g., the YouTube ID or a local hash)
    :return: A tuple containing:
        -audio_file: The path to the downloaded or cached MP3 audio file
        -info: The complete metadata of the video
    """

    # Construct the path to the audio file where the audio file will be saved :
    audio_file = os.path.join(CACHE_DIR, f"{video_id}.mp3")

    # Check if there is a cached audio, if so, no need to download:
    if os.path.exists(audio_file):
        print(f"Using cached audio: {audio_file}")
        # Retrieve just the video metadata (title, duration, author,formats, ...):
        with yt_dlp.YoutubeDL() as ydl:
            info = ydl.extract_info(url, download=False)
        return audio_file, info # return the path to the mp3 file and the video information

    # Download the audio if there is no cached one found:
    print("Downloading audio...")

    # Configuring yt-dlp to download the audio of the YouTube videos
    ydl_opts = {
        "ffmpeg_location": FFMPEG_LOCATION,
        "format": "bestaudio/best", # Download the best possible audio quality in its original format (.webm, .m4a…)
        "outtmpl": f"{CACHE_DIR}/{video_id}.%(ext)s",  # Sets the name of the uploaded file
        "postprocessors": [{  # Automatically converts to MP3 via ffmpeg (192 kbps)
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }],
    }

    """
    Add a YouTube cookies file, if one exists, which allows:
    - access to premium videos, 18+ videos, or regional restrictions
    - to avoid ads during download
    - to increase download speed
    """
    if YT_COOKIES_FILE and os.path.exists(YT_COOKIES_FILE):
        ydl_opts["cookiefile"] = YT_COOKIES_FILE

    # Download and extract the information that contains useful metadata (title, duration, author, formats):
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        return audio_file, info


# ---------- Download full video for cutting highlights later (with caching)
def download_video(url, video_id):
    """
    Download the full video from a YouTube URL so that you can then cut out the highlights (excerpts) that the LLM has identified.
    :param url: the YouTube URL of the video
    :param video_id: a unique identifier (e.g., the YouTube ID or a local hash)
    :return: A tuple containing:
        -audio_file: The path to the downloaded or cached video file
        -info: The complete metadata of the video
    """

    # Check if there is a cached video (multiple extensions possible), if so, no need to download:
    for ext in ['mp4', 'mkv', 'webm']:
        video_file = os.path.join(CACHE_DIR, f"{video_id}.{ext}")
        if os.path.exists(video_file):
            print(f"Using cached video: {video_file}")
            return video_file

    # Download the video if there is no cached one found:
    print("Downloading video...")

    # Configuring yt-dlp to download YouTube videos
    ydl_opts = {
        "ffmpeg_location": FFMPEG_LOCATION,
        # Download the best possible video track and the best possible audio track and automatically merge the two into a single video file:
        "format": "bestvideo+bestaudio/best",
        # Sets the name of the downloaded file by automatically generating the correct extension:
        "outtmpl": f"{CACHE_DIR}/{video_id}.%(ext)s",
    }

    """
    Add a YouTube cookies file, if one exists, which allows:
    - access to premium videos, 18+ videos, or regional restrictions
    - to avoid ads during download
    - to increase download speed
    """
    if YT_COOKIES_FILE and os.path.exists(YT_COOKIES_FILE):
        ydl_opts["cookiefile"] = YT_COOKIES_FILE

    # Download and extract the information that contains useful metadata (title, duration, author, formats):
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        video_info = ydl.extract_info(url, download=True)
        # Return the exact path of the final file and
        return ydl.prepare_filename(video_info)


# ---------- Transcribe an audio file, with timestamps
def transcribe_audio(audio_path):
    """Use faster-whisper to get timestamped segments"""
    """
    Transcribe an audio file, with timestamps (accompanied by time markers indicating when each segment is spoken in the audio file), using Faster-Whisper.
    :param audio_path: the path to the audio file to transcribe.
    :return: a list of segments (a segment is a dictionary {start (start time), end (end time), text (text)})
    """

    print(f"Transcribing with faster-whisper...")
    print(f"Audio file size: {os.path.getsize(audio_path) / (1024 * 1024):.2f} MB")

    try:
        # Auto-detect best device
        device = "cuda"
        compute_type = "int8"

        # Use CUDA with PyTorch if it exists:
        try:
            import torch
            if not torch.cuda.is_available():
                print("CUDA not available, using CPU")
                device = "cpu"
            else:
                print(f"Using CUDA: {torch.cuda.get_device_name(0)}")
        except ImportError:
            print("PyTorch not installed, using CPU")
            device = "cpu"

        # Load the large-v2 model (one of the most accurate) for transcription:
        print(f"Loading Whisper model (large-v2, {device}, {compute_type})...")
        model = WhisperModel("large-v2", device=device, compute_type=compute_type)

        print("Transcribing (this may take several minutes)...")

        """
        Transcribe the audio and return:
        - segments_iter: a segment iterator (start, end, text)
        - info: global information (detected language, probability, total duration, etc.)
        """
        segments_iter, info = model.transcribe(
            audio_path,
            language="en", # Force English to speed up transcription (it no longer needs to detect the language)
            beam_size=5,  # Test 5 potential sentences and keep the best one
            vad_filter=True,  # Cut the audio only to the spoken sections, ignoring the silences
            vad_parameters=dict(min_silence_duration_ms=500) # A silence must last at least 500 milliseconds to cut off.
        )

        # Convert segments to list with same format as whisper CLI
        segments = []
        for seg in segments_iter:
            segments.append({
                "start": seg.start,
                "end": seg.end,
                "text": seg.text.strip()
            })

        print(f"Transcription complete! Found {len(segments)} segments")
        print(f"Detected language: {info.language} (probability: {info.language_probability:.2f})")

        return segments

    except Exception as e:
        print(f"Transcription failed: {e}")
        return None


# ---------- Analyze a group of segments to find the top 3 highlights
def get_top3_highlights(group_of_segments, group_num, total_groups):
    """
    Analyze a group of segments of a transcript, and ask an LLM (Ollama) to find the 3 best moments.
    Each moment is provided as a dictionary with a precise timestamp, duration, and description.

    :param group_of_segments: the group of segments to analyze
    :param group_num: the number of the group of segments to analyze
    :param total_groups: the total number of groups of segments
    :return: a list of 3 moments in the form of HighlightAnalysis model
    """

    # Construction of the input text in the form "[12.3s - 15.8s]: The model works by...":
    transcript_with_times = "\n".join([
        f"[{seg['start']:.1f}s - {seg['end']:.1f}s]: {seg['text']}" for seg in group_of_segments
    ])

    # Adjust guidance based on target average clip length
    if AVG_CLIP_LENGTH <= 30:
        selectivity = "EXTREMELY selective - only the absolute best insights"
        duration_guidance = "Set duration to capture just the core insight (10-30s)"
    elif AVG_CLIP_LENGTH <= 60:
        selectivity = "Very selective - high-quality moments"
        duration_guidance = "Set duration to capture the complete thought with minimal context (20-60s)"
    else:
        selectivity = "Moderately selective - comprehensive coverage"
        duration_guidance = "Set duration to capture the full explanation with context (30-120s)"

    # Construction of the prompt sent to the LLM:
    prompt = f"""You are an expert content curator analyzing part {group_num}/{total_groups} of a video transcript.

    SELECTIVITY: {selectivity} (target ~{AVG_CLIP_LENGTH}s per clip on average)

    Timestamped Transcript: {transcript_with_times}

    Identify the TOP 3 most valuable moments from this part. Prioritize:

    1. **Novel insights or surprising information** - Things that challenge assumptions or reveal new perspectives
    2. **Actionable takeaways** - Practical advice, frameworks, or specific recommendations viewers can apply
    3. **Clear explanations of complex ideas** - Moments where difficult concepts are explained well
    4. **Memorable soundbites** - Quotable statements or strong opinions that resonate
    5. **Concrete examples or case studies** - Real-world applications that illustrate key points

    For each selected moment:
    - Use the EXACT timestamp where the content begins (from the transcript above)
    - {duration_guidance}
    - Write a compelling description that explains WHY this moment is valuable

    CRITICAL: Only use timestamps that actually appear in the transcript. Do not invent timestamps.

    Respond with a JSON object in this EXACT format:
    {{
      "moments": [
        {{
          "timestamp": 1234,
          "duration": 25,
          "description": "Explanation of why this moment is valuable"
        }}
      ]
    }}

    IMPORTANT:
    - "timestamp" must be an INTEGER (seconds, not string)
    - "duration" must be an INTEGER (seconds) - choose the natural length needed to capture the complete moment
    - "description" must be a STRING

    Return exactly 3 moments, ranked from most to least valuable."""

    try:
        client_kwargs = {"host": OLLAMA_ENDPOINT}
        if OLLAMA_API_KEY:
            client_kwargs["headers"] = {"Authorization": f"Bearer {OLLAMA_API_KEY}"}

        # Instantiation of the client used to send prompts, receive responses, and manage the connection with Ollama:
        client = Client(**client_kwargs)

        # Calling the model with the prompt:
        response = client.chat(
            model=OLLAMA_MODEL,
            messages=[{"role": "user", "content": prompt}],
            format=HighlightAnalysis.model_json_schema(),
            options={
                "num_ctx": OLLAMA_CONTEXT_SIZE,  # context size (ex : 4096, 8192…)
                "num_predict": 2048,  # tokens maximum générés
                "temperature": 0.3,  # plus bas = plus précis, moins créatif
                "top_p": 0.9,  # nucleus sampling
            }
        )

        # Retrieving message content:
        content = response['message']['content']

        # Automatically validate and parse the JSON in a Python template:
        analysis = HighlightAnalysis.model_validate_json(content)

        return [m.model_dump() for m in analysis.moments]  # .model_dump() converts the moment into a classic Python dict

    except Exception as e:
        print(f"Error during segment analysis: {e}")
        return []


# ---------- Rank all candidate highlights and select top num_clips within total_duration budget
def rank_highlights(all_candidates, num_clips, total_duration):
    """
    Sorts and selects the best moments, the number of which is `num_clips`, and whose total duration is `total_duration` (in seconds).
    :param all_candidates: list of moments (each moment is a dictionary with {timestamp, duration, description}).
    :param num_clips: the number of final clips to return.
    :param total_duration: the target total duration (in seconds) of all clips to select.
    :return: A list of the selected moments, numbered `num_clips`, sorted from most to least important, in the form of HighlightAnalysis model.
    """

    # Constructing the input text by transforming the candidates into a readable list: 1. @120s (25s): Great insight about...
    candidates_text = "\n".join([
        f"{i + 1}. @{m['timestamp']}s ({m['duration']}s): {m['description']}"
        for i, m in enumerate(all_candidates)
    ])

    # Construction of the prompt that explains the task to the LLM:
    prompt = f"""You are an expert content curator selecting the absolute best video highlights from these candidates:

    {candidates_text}

    Select the TOP {num_clips} moments that would make the best video highlights overall. 

    BUDGET CONSTRAINT: The total duration of selected clips should be close to {total_duration} seconds (you can adjust individual clip durations slightly if needed, but maintain the essence).

    Consider:
    - Quality and impact of the insight
    - Diversity of topics covered  
    - Practical value to viewers
    - Staying within the {total_duration}s total duration budget

    Use the timestamp and description from the candidates above, but you may adjust duration if needed to fit the budget while capturing complete thoughts.

    Respond with a JSON object in this EXACT format:
    {{
      "moments": [
        {{
          "timestamp": 1234,
          "duration": 20,
          "description": "Explanation of why this moment is valuable"
        }}
      ]
    }}

    IMPORTANT:
    - "timestamp" must be an INTEGER (seconds, not string)
    - "duration" must be an INTEGER (seconds, not string)
    - "description" must be a STRING

    Return exactly {num_clips} moments, ranked from most to least valuable."""

    try:
        client_kwargs = {"host": OLLAMA_ENDPOINT}
        if OLLAMA_API_KEY:
            client_kwargs["headers"] = {"Authorization": f"Bearer {OLLAMA_API_KEY}"}

        client = Client(**client_kwargs)

        response = client.chat(
            model=OLLAMA_MODEL,
            messages=[{"role": "user", "content": prompt}],
            format=HighlightAnalysis.model_json_schema(),
            options={
                "num_ctx": OLLAMA_CONTEXT_SIZE,
                "num_predict": 2048,
                "temperature": 0.3,
                "top_p": 0.9,
            }
        )

        content = response['message']['content']
        analysis = HighlightAnalysis.model_validate_json(content)
        return [m.model_dump() for m in analysis.moments]

    except Exception as e:
        print(f"Error during ranking: {e}")
        return all_candidates[:num_clips]


# ---------- Extracts highlights from a transcript
def analyze_with_llm(segments, duration):
    """
    Extracts highlights from a transcript in 3 phases:
    - Phase 1: Groups the transcript segments into time windows (~15 min),
    - Phase 2: Asks the LLM to return the 3 best moments for each segment window.
    - Phase 3: Asks the LLM to rank all candidate moments from the segment windows
               and select the best NUM_CLIPS that meet the desired total duration.

    :param segments: The list of transcript segments (each segment is a dict with {start, end, text}),
    :param duration: The total duration of the original video in seconds.

    :return: A list of the best moments in the form of the HighlightAnalysis model.
    """

    # Calculating the desired total duration of the highlights and the number of clips to extract:
    TOTAL_DURATION = int(duration * HIGHLIGHT_RATIO)
    NUM_CLIPS = max(3, TOTAL_DURATION//AVG_CLIP_LENGTH) # floor of TOTAL_DURATION/AVG_CLIP_LENGTH, but at least 3.

    print(f"Video duration: {duration / 60:.1f} min → Target highlights: {TOTAL_DURATION}s across {NUM_CLIPS} clips")

    # Define the duration of a time window for segments to be sent to the LLM:
    FRAME_DURATION = 900  # 15 minutes in seconds

    # ----- Phase 1: the segments by time window with a duration not exceeding FRAME_DURATION:
    groups_of_segments = []
    current_group = []
    current_start = 0 # the start time of the current window (initialized to 0)

    for seg in segments:
        # If the start time of the current segment exceeds current_start+FRAME_DURATION, a new window will open:
        if seg['start'] >= current_start + FRAME_DURATION:
            if current_group:
                groups_of_segments.append(current_group)  # Add the previous group before starting a new one.
            current_group = [seg]  # Strat a new group (frame) with the current segment
            current_start = seg['start']  # define the start time of the current group (frame).
        else:
            current_group.append(seg)

    if current_group:
        groups_of_segments.append(current_group)  # Add the last group.

    groups_num = len(groups_of_segments)

    print(f"Analyzing transcript with LLM ({OLLAMA_MODEL})...")
    print(f"Split into {groups_num} frames (~15min each)")

    # ----- Phase 2: Get top 3 from each frame of segments
    all_candidates = []
    for i, group in enumerate(groups_of_segments, 1):
        print(f"Analyzing group of segments {i}/{groups_num}...")
        moments = get_top3_highlights(group, i, groups_num)
        all_candidates.extend(moments)

    print(f"Found {len(all_candidates)} candidate moments")

    # If no candidate was found, the function returns an empty list:
    if len(all_candidates) == 0:
        return []

    # ----- Phase 3: Rank all candidates and select top NUM_CLIPS
    print(f"Ranking candidates to select final {NUM_CLIPS}...")
    final_moments = rank_highlights(all_candidates, NUM_CLIPS, TOTAL_DURATION)

    return final_moments


# ---------- Generate ffmpeg commands to cut the highlight clips from LLM-identified moments
def generate_ffmpeg_commands(moments, video_file, out_dir):
    """
    Builds the FFmpeg commands that allow you to extract selected moments from the video

    :param moments: list of moments from which to build the FFmpeg commands to extract them
    :param video_file: video file from which to extract the selected moments
    :param out_dir: folder where to save the clips

    :return: A list of FFmpeg commands that allow you to extract selected moments from the video
    """

    commands = []
    for idx, moment in enumerate(moments):
        start = moment['timestamp']
        end = start + moment['duration']
        description = moment['description']

        # Output file name: highlight_001_523s.mp4
        clip_file = os.path.join(out_dir, f"highlight_{idx + 1:03d}_{start:.0f}s.mp4")
        """
        Constructing the FFmpeg (video manipulation tool) command for highlight extraction:
        -y → automatic overwrite (do not ask for confirmation)
        -i "video_file" → source video file
        -ss {start} → starting position of the clip
        -to {end} → ending position
        -c copy → Extraction without re-encoding (clip_file: output file)
        """
        cmd = f'ffmpeg -y -i "{video_file}" -ss {start:.2f} -to {end:.2f} -c copy "{clip_file}"'
        clip_name = clip_file.split("\\")[-1]
        commands.append((cmd, description, start, clip_name))
    return commands

