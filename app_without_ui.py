"""
*** génération de highlights automatisé pour vidéos YouTube ***
Ce code est un script Python pour :
- télécharger une vidéo YouTube,
- extraire l’audio,
- générer une transcription avec Faster-Whisper,
- envoyer la transcription à un LLM (Ollama) pour détecter les meilleurs moments d’une vidéo (highlights),

install node.js runtime : https://nodejs.org/
install ffpmeg:
- Télécharger ffmpeg-release-full.7z ou ffmpeg-release-essentials.zip : https://www.gyan.dev/ffmpeg/builds/
- Décompresser l'archive, Renommer le dossier en ffmpeg, et Déplace-le dans par exemple "C:\ffmpeg"
- Ajouter FFmpeg au PATH: Paramètres → Système → Informations → Paramètres système avancés -> Variables d’environnement -> Path → Modifier -> Ajoute le cheminC:\ffmpeg\bin
"""

import os # Manipuler les fichiers, chemins et variables d'environnement
import subprocess # Exécuter des commandes système externes
import sys # Interagir avec l'exécution du programme
import json # Lire/écrire des données JSON
import yt_dlp # Télécharger des vidéos YouTube
from faster_whisper import WhisperModel # Transcription audio → texte
"""
Faster-Whisper, est une implémentation légère et très rapide du modèle Whisper (modèle de reconnaissance vocale).
Elle permet de transcrire (convertir audio → texte) ou traduire (audio dans une langue → texte dans une autre langue).
Elle fonctionne sur CPU ou GPU et est utilisée dans beaucoup d'applications.
"""
from ollama import Client # Appeler un modèle LLM local via Ollama
from pydantic import BaseModel # Définir des structures de données validées
"""
Pydantic, une librairie Python très utilisée pour :
- valider automatiquement les données,
- garantir le bon type des champs,
- sérialiser/désérialiser du JSON proprement,
- éviter les erreurs de structure dans les APIs ou les LLM.
"""
from dotenv import load_dotenv # Charger les variables depuis un fichier .env

# Load environment variables
load_dotenv()

# ---------- GET CONFIG ----------
HIGHLIGHT_RATIO = float(os.getenv("HIGHLIGHT_RATIO"))  # Percentage of video to extract as highlights (0.05 = 5%, so 1hr video → 3min of highlights)
AVG_CLIP_LENGTH = int(os.getenv("AVG_CLIP_LENGTH"))  # Estimated average clip length - ONLY used to calculate how many clips to extract and for LLM guidance (actual durations are chosen naturally by the LLM based on content)
OLLAMA_ENDPOINT = os.getenv("OLLAMA_ENDPOINT")
OLLAMA_API_KEY = os.getenv("OLLAMA_API_KEY")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL")
OLLAMA_CONTEXT_SIZE = int(os.getenv("OLLAMA_CONTEXT_SIZE"))  # Context window size (64k for long transcripts)
CACHE_DIR = os.path.abspath(os.getenv("CACHE_DIR"))  # Cache directory for downloads
YT_COOKIES_FILE = os.getenv("YT_COOKIES_FILE", "")  # Path to cookies.txt for YouTube Premium (export from browser using an extension like "Get cookies.txt")
FFMPEG_LOCATION = os.getenv("FFMPEG_LOCATION")
# ----------------------------

# ------ Data stuctures ------
# deux classes servent à définir une structure propre et validée pour les “highlights” que le LLM va produire à partir de la transcription de la vidéo.
# Pydantic models for structured output
# ---
# représente un moment intéressant dans la vidéo
class Moment(BaseModel):
    timestamp: int  # Start time in seconds
    duration: int  # Duration in seconds
    description: str  # Why this moment is interesting
# ---
# représente l'analyse complète des highlights : une liste d’objets de type Moment.
class HighlightAnalysis(BaseModel):
    moments: list[Moment]
# ----------------------------


def download_audio(url, video_id):
    """Download YouTube audio as mp3 (with caching)"""
    """
    télécharge l’audio d’une vidéo YouTube en MP3, en utilisant yt-dlp.
    url : l’URL YouTube de la vidéo
    video_id : un identifiant unique (ex : l’ID YouTube ou hash local)
    """
    audio_file = os.path.join(CACHE_DIR, f"{video_id}.mp3") # Construire le chemin du fichier audio où le fichier audio sera enregistré.

    # Vérifier si l’audio est déjà dans le cache pour éviter de le retélécharger
    if os.path.exists(audio_file):
        # Si le fichier existe déjà la fonction récupère simplement les métadonnées de la vidéo (info)
        # Puis renvoie le chemin du fichier mp3 et les informations de la vidéo
        print(f"Using cached audio: {audio_file}")
        with yt_dlp.YoutubeDL() as ydl:
            info = ydl.extract_info(url, download=False) # Extraire l'info qui contient des métadonnées utiles (titre, durée, auteur, formats)
        return audio_file, info

    print("Downloading audio...")

    # Configuration de yt-dlp pour télécharger la vidéo YouTube
    ydl_opts = {
        "format": "bestaudio/best", # Télécharge la meilleure qualité d’audio possible dans son format d’origine (.webm, .m4a…)
        "outtmpl": f"{CACHE_DIR}/{video_id}.%(ext)s", # Définit le nom du fichier téléchargé
        "postprocessors": [{ # Convertit automatiquement en MP3 via ffmpeg (192 kbps)
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }],
        "ffmpeg_location": FFMPEG_LOCATION,
    }

    # Ajouter un fichier cookies YouTube, s'il existe, qui permet :
    # - d'accéder aux vidéos premium, ou 18+, ou restrictions régionales
    # - d’éviter les publicités lors du téléchargement
    # - d’augmenter la vitesse de dl
    if YT_COOKIES_FILE and os.path.exists(YT_COOKIES_FILE):
        ydl_opts["cookiefile"] = YT_COOKIES_FILE

    # Exécuter le téléchargement
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True) # Télécharger et Extraire l'info qui contient des métadonnées utiles (titre, durée, auteur, formats)
        return audio_file, info


def download_video(url, video_id):
    """Download full video for cutting highlights later (with caching)"""
    """
    Télécharger la vidéo complète d’une URL YouTube afin de pouvoir ensuite découper les highlights (extraits) que le LLM aura identifiés.
    url : l’URL YouTube de la vidéo
    video_id : un identifiant unique (ex : l’ID YouTube ou hash local)
    """

    # Check for cached video (multiple extensions possible)
    # Vérifier si une version (la vidéo dans différents formats (mp4, mkv, webm)) déjà téléchargée existe dans le cache pour éviter de le retélécharger
    for ext in ['mp4', 'mkv', 'webm']:
        video_file = os.path.join(CACHE_DIR, f"{video_id}.{ext}")
        if os.path.exists(video_file):
            # Si le fichier existe déjà la fonction renvoie simplement le chemin du fichier de la vidéo
            print(f"Using cached video: {video_file}")
            return video_file

    print("Downloading video...")
    # Configuration de yt-dlp pour télécharger la vidéo YouTube
    video_opts = {
        "format": "bestvideo+bestaudio/best", # télécharger la meilleure piste vidéo possible et la meilleure piste audio possible et fusionner automatiquement les deux en un seul fichier vidéo
        "outtmpl": f"{CACHE_DIR}/{video_id}.%(ext)s", # Définit le nom du fichier téléchargé en génèrant automatiquement l’extension correcte.
        "ffmpeg_location": FFMPEG_LOCATION,
    }

    # Ajouter un fichier cookies YouTube, s'il existe, qui permet :
    # - d'accéder aux vidéos premium, ou 18+, ou restrictions régionales
    # - d’éviter les publicités lors du téléchargement
    # - d’augmenter la vitesse de dl
    if YT_COOKIES_FILE and os.path.exists(YT_COOKIES_FILE):
        video_opts["cookiefile"] = YT_COOKIES_FILE

    # Exécuter le téléchargement
    with yt_dlp.YoutubeDL(video_opts) as ydl:
        video_info = ydl.extract_info(url, download=True) # Télécharger et Extraire l'info qui contient des métadonnées utiles (titre, durée, auteur, formats)
        return ydl.prepare_filename(video_info) # permet de connaître le chemin exact du fichier final


def transcribe_with_faster_whisper(audio_path):
    """Use faster-whisper to get timestamped segments"""
    """
    Transcrire un fichier audio en utilisant Faster-Whisper, une version optimisée du modèle Whisper d’OpenAI.
    - détecter automatiquement si CUDA est disponible (GPU ou CPU),
    - charger le modèle Whisper,
    - transcrire l’audio avec timestamps (accompagnée d’indications de temps qui indiquent à quel moment chaque phrase ou segment est prononcé dans le fichier audio),
    audio_path: le chemin vers le fichier audio à transcrire.
    renvoie une liste de segments (Objet{start:v, end:v, text:""}) avec : début (start), fin (end), texte (text) ([{}])
    """

    print(f"Transcribing with faster-whisper...")
    print(f"Audio file size: {os.path.getsize(audio_path) / (1024*1024):.2f} MB")

    try:
        # Auto-detect best device
        device = "cuda"
        compute_type = "int8"
        # Utilisation de pytorch pour la détection de cuda
        # Faster-Whisper peut fonctionner sans avoir besoin de PyTorch pour l’inférence.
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

        device = "cpu"
        print(f"Loading Whisper model (large-v2, {device}, {compute_type})...")
        # Charger le modèle large-v2 (un des plus précis) pour la transcription
        model = WhisperModel("large-v2", device=device, compute_type=compute_type)
        print("Transcribing (this may take several minutes)...")

        # Transcrire en renvoyant :
        # segments_iter : un itérateur de segments (start, end, text)
        # info : informations globales (langue détectée, probabilité, durée totale, etc.)
        segments_iter, info = model.transcribe(
            audio_path, # le chemin vers le fichier audio à transcrire.
            language="en", # Force l'anglais pour accélérer la transcription (il n’a plus à deviner la langue) même si le modèle peut détecter la langue automatiquement
            beam_size=5, # Recherche plus intelligente (plus lent mais plus précis)
            # Whisper génère le texte mot par mot comme un modèle de langage, et À chaque étape, il peut :
            # choisir le mot le plus probable (méthode greedy) ou explorer plusieurs possibilités (méthode beam search)
            # Avec beam_size=5, Whisper teste 5 phrases potentielles et garde la meilleure.
            vad_filter=True, # Activation du Voice Activity Detection (supprime les silences)
            # permet de découper l’audio uniquement sur les zones où quelqu’un parle, d’ignorer les longs silences,
            # et d’éviter que Whisper ajoute : "...", “♪ musique ♪”, ou du bruit transcrit à tort
            vad_parameters=dict(min_silence_duration_ms=500) # Un silence doit durer au minimum 500 millisecondes (0,5 seconde) pour être considéré comme une vraie coupure entre deux segments.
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

# analyze_segment_group_with_llm
def analyze_segment_with_llm(segments, segment_num, total_segments):
    """Analyze a group of segments to find top 3 highlights"""
    """
    analyse un morceau d’une transcription (un groupe de segments) et demande à un LLM (Ollama) de :
    - Lire les phrases + timestamps
    - Trouver les 3 meilleurs moments
    - Donner un timestamp précis, une durée, et une description
    - Retourner le tout en JSON structuré conforme à Pydantic
    """

    # Construction du texte d’entrée
    # construit un texte comme : [12.3s - 15.8s]: The model works by...
    transcript_with_times = "\n".join([
        f"[{seg['start']:.1f}s - {seg['end']:.1f}s]: {seg['text']}" for seg in segments
    ])

    # Ajustement dynamique du niveau de "sélectivité" du LLM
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

    # Construction du prompt envoyé au LLM
    prompt = f"""You are an expert content curator analyzing part {segment_num}/{total_segments} of a video transcript.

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

        # Instanciation du client qui sert à envoyer des prompts, recevoir des réponses, et gérer la connexion avec Ollama
        # Le ** décompose les clés du dictionnaire en arguments nommés: host=OLLAMA_ENDPOINT, ...
        client = Client(**client_kwargs)

        # Appel du modèle avec le prompt
        response = client.chat(
            model=OLLAMA_MODEL, # Le nom du modèle local utilisé
            messages=[{"role": "user", "content": prompt}],
            format=HighlightAnalysis.model_json_schema(), # envoyé le schema à Ollama pour forcer la réponse dans un format précis (moments).
            options={
                "num_ctx": OLLAMA_CONTEXT_SIZE, # taille du contexte (ex : 4096, 8192…)
                "num_predict": 2048, # tokens maximum générés
                "temperature": 0.3, # plus bas = plus précis, moins créatif
                "top_p": 0.9, # nucleus sampling
            }
        )

        # Récupération du contenu du message :
        content = response['message']['content']
        # valider et parser automatiquement le JSON dans un modèle Python
        analysis = HighlightAnalysis.model_validate_json(content)
        return [m.model_dump() for m in analysis.moments] # .model_dump() convertit le moment en dict Python classique

    except Exception as e:
        print(f"Error during segment analysis: {e}")
        return []


def rank_highlights_with_llm(all_candidates, num_clips, total_duration):
    """Rank all candidate highlights and select top num_clips within total_duration budget"""
    """
    Classe et sélectionne les meilleurs extraits candidats (all_candidates) en demandant à un LLM (via Ollama) 
    de renvoyer exactement num_clips moments dont la durée totale respecte (ou s’approche de) la contrainte 
    de budget total_duration (en secondes). 
    La réponse attendue est un JSON strict conforme au modèle HighlightAnalysis.
    all_candidates: liste de dicts, chaque dict contient typiquement un Moment {"timestamp": int, "duration": int, "description": str} (candidats produits auparavant).
    num_clips: entier, nombre d’extraits finaux à retourner.
    total_duration: entier (secondes), durée totale cible pour tous les extraits sélectionnés.
    Renvoie une Liste de num_clips dictionnaires représentant les moments choisis, rangés du plus au moins important.
    """

    # Construction du texte d’entrée en transformant les candidats en une énumération lisible : 1. @120s (25s): Great insight about...
    candidates_text = "\n".join([
        f"{i + 1}. @{m['timestamp']}s ({m['duration']}s): {m['description']}"
        for i, m in enumerate(all_candidates)
    ])

    # Construction du prompt qui explique la tâche au LLM :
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


def analyze_with_llm(segments, duration):
    """Two-phase analysis: segment-level then final ranking"""
    """
    réalise une analyse en deux phases pour extraire des « highlights » d’une transcription :
    Phase 1 (local) : découper la transcription en segments temporels (~15 min), puis demander au LLM 
                      de renvoyer les 3 meilleurs moments pour chaque segment.
    Phase 2 (global) : regrouper tous les candidats issus de la phase 1, demander au LLM de les classer 
                       et sélectionner les meilleurs NUM_CLIPS respectant un budget total de durée.
    segments: la liste des segments transcrit (avec start, end, text), 
    duration: la durée totale de la vidéo en secondes.
    """

    # Calcul du budget et du nombre de clips
    # Calculate budget based on video duration
    # HIGHLIGHT_RATIO (par ex. 0.05) : proportion de la vidéo à allouer aux highlights.
    # TOTAL_DURATION = budget total en secondes = duration * HIGHLIGHT_RATIO.
    TOTAL_DURATION = int(duration * HIGHLIGHT_RATIO)
    # NUM_CLIPS : nombre de clips souhaités = plancher de TOTAL_DURATION / AVG_CLIP_LENGTH, mais au moins 3 (garantie minimale).
    NUM_CLIPS = max(3, TOTAL_DURATION // AVG_CLIP_LENGTH)

    print(f"Video duration: {duration / 60:.1f} min → Target highlights: {TOTAL_DURATION}s across {NUM_CLIPS} clips")

    # Paramètre de découpage temporel:
    # Chaque « segment » envoyé au LLM couvrira ~15 minutes de vidéo (valeur fixe ici).
    SEGMENT_DURATION = 900  # 15 minutes in seconds : durée de la fenêtre (FRAME_DURATION)

    # Groupe de segments par fenêtre temporelle:
    # Split into time-based segments
    segment_groups = [] # frames
    current_segment = [] # curent_segment_group | current_frame
    current_start = 0 # l’heure de début de la fenêtre en cours (initialisée à 0)

    # On parcourt segments (supposés triés par start croissant).
    for seg in segments:
        # Si le start du seg courant dépasse current_start + SEGMENT_DURATION, on considère qu’on entre dans une nouvelle fenêtre
        if seg['start'] >= current_start + SEGMENT_DURATION:
            if current_segment:
                segment_groups.append(current_segment) # on pousse l’ancienne current_segment dans segment_groups
            current_segment = [seg] # on démarre une nouvelle current_segment avec ce seg
            current_start = seg['start'] # on met current_start = seg['start'] (le début de la nouvelle fenêtre est fixé au start du segment, pas à un multiple fixe).
        else:
            current_segment.append(seg)

    if current_segment:
        segment_groups.append(current_segment) # À la fin, on ajoute la dernière current_segment.

    print(f"Analyzing transcript with LLM ({OLLAMA_MODEL})...")
    print(f"Split into {len(segment_groups)} segments (~15min each)") # Split into frames

    # Phase 1: Get top 3 from each segment
    """
    Pour chaque groupe temporel on appelle analyze_segment_with_llm(...) qui renvoie jusqu’à 3 moments (sous forme de dicts validés).
    On collecte tous ces candidats dans all_candidates.
    Remarque : si analyze_segment_with_llm renvoie [] (erreur, LLM non disponible), le pipeline continuera mais all_candidates restera vide si toutes les segments échouent.
    """
    all_candidates = []
    for i, seg_group in enumerate(segment_groups, 1):
        print(f"Analyzing segment group {i}/{len(segment_groups)}...")
        moments = analyze_segment_with_llm(seg_group, i, len(segment_groups))
        all_candidates.extend(moments)

    print(f"Found {len(all_candidates)} candidate moments")

    # Si aucun candidat n’a été trouvé, la fonction retourne une liste vide.
    if not all_candidates:
        return []

    # Phase 2: Rank all candidates and select top NUM_CLIPS
    """
    On appelle rank_highlights_with_llm qui prendra tous les candidats et retournera exactement NUM_CLIPS moments respectant (ou approchant) la contrainte TOTAL_DURATION.
    La fonction retourne la liste finale final_moments.
    """
    print(f"Ranking candidates to select final {NUM_CLIPS}...")
    final_moments = rank_highlights_with_llm(all_candidates, NUM_CLIPS, TOTAL_DURATION)

    return final_moments


def generate_ffmpeg_commands(moments, video_file, out_dir):
    """Generate ffmpeg commands to cut the highlight clips from LLM-identified moments"""
    """
    Parcourt la liste des meilleurs moments détectés par le LLM et Transforme chaque moment en une commande FFmpeg permettant d'extraire le moment de la vidéo
    moments : liste de moments renvoyés par le LLM
    video_file : fichier vidéo complet téléchargé (input)
    out_dir : dossier où sauver les clips
    """
    commands = [] # une liste vide pour stocker toutes les commandes FFmpeg.
    for idx, moment in enumerate(moments):
        start = moment['timestamp']
        end = start + moment['duration']
        description = moment['description']
        # Nom du fichier de sortie: highlight_001_523s.mp4
        clip_file = os.path.join(out_dir, f"highlight_{idx+1:03d}_{start:.0f}s.mp4") # (03d: 3 chiffres min et .0f: sans décimales)
        """
        Construction de la commande FFmpeg (outil de manipulation vidéo) pour l'extraction du highlight:
        -y → overwrite automatique (ne pas demander confirmation)
        -i "video_file" → fichier vidéo source
        -ss {start} → position de départ du clip
        -to {end} → position de fin
        -c copy → Extraction sans réencodage (clip_file: fichier de sortie)
        """
        cmd = f'ffmpeg -y -i "{video_file}" -ss {start:.2f} -to {end:.2f} -c copy "{clip_file}"'
        clip_name = clip_file.split("\\")[-1]
        commands.append((cmd, description, start, clip_name))
    return commands


def main():
    if len(sys.argv) < 2:
        print("Usage: python highlight_extractor_remote_cpu.py <youtube_url>")
        sys.exit(1)

    YOUTUBE_URL = sys.argv[1]

    # Extract video ID from URL
    with yt_dlp.YoutubeDL() as ydl:
        info = ydl.extract_info(YOUTUBE_URL, download=False)
        video_id = info['id']

    # Create cache directory
    os.makedirs(CACHE_DIR, exist_ok=True)

    audio_path, _ = download_audio(YOUTUBE_URL, video_id)
    video_file = download_video(YOUTUBE_URL, video_id)

    # ----- Transcribe the audio => segments:
    # Check for cached segments, and if not cache the segments
    import json
    segments_cache = os.path.join(CACHE_DIR, f"{video_id}_segments.json")
    if os.path.exists(segments_cache):
        print(f"Using cached segments: {segments_cache}")
        with open(segments_cache, "r", encoding="utf-8") as f:
            segments = json.load(f)
    else:
        segments = transcribe_with_faster_whisper(audio_path)
        if segments is None:
            print("Transcription failed!")
            return
        # Cache the segments
        with open(segments_cache, "w", encoding="utf-8") as f:
            json.dump(segments, f, indent=2)
        print(f"Segments cached to: {segments_cache}")

    # Get video duration for LLM context
    probe_cmd = f'ffprobe -v quiet -print_format json -show_format "{video_file}"'
    result = subprocess.run(probe_cmd, shell=True, capture_output=True, text=True)
    video_info = json.loads(result.stdout)
    duration = float(video_info['format']['duration'])

    # Use LLM to identify key moments
    key_moments_cache = os.path.join(CACHE_DIR, f"{video_id}_key_moments.json")
    if os.path.exists(key_moments_cache):
        print(f"Using cached key moments: {key_moments_cache}")
        with open(key_moments_cache, "r", encoding="utf-8") as f:
            moments = json.load(f)
    else:
        moments = analyze_with_llm(segments, duration)

    if not moments:
        print("No moments identified by LLM!")
        return

    # Sort moments by timestamp (ascending)
    moments = sorted(moments, key=lambda m: m['timestamp'])

    print(f"\nIdentified {len(moments)} key moments:")
    for i, m in enumerate(moments, 1):
        print(f"  {i}. @{m['timestamp']:.0f}s ({m['duration']:.0f}s): {m['description']}")

    # Get video title for folder name
    with yt_dlp.YoutubeDL() as ydl:
        video_info = ydl.extract_info(YOUTUBE_URL, download=False)
        video_title = video_info.get('title', video_id).replace('/', '_').replace('\\', '_').replace(':', '_').replace(
            '*', '_').replace('?', '_').replace('"', '_').replace('<', '_').replace('>', '_').replace('|', '_')

    print("\nGenerating highlights...")

    result_dir = os.path.join(os.path.abspath("highlights"), f"{video_id}_{video_title[:50]}")
    os.makedirs(result_dir, exist_ok=True)

    # Check for cached clips, and if not, cache the segments:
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

    # Create reasons text file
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

    print(f"\n✅ Highlights saved in: {result_dir}")
    print(f"✅ Reasons saved in: {reasons_file}")

if __name__ == "__main__":
    main()

print("************************* End ***************************")