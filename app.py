"""
Soundwaver - Audio Transcription App
ElevenLabs Scribe v2 + OpenAI Whisper | Flask + localhost:4300
"""

import os
import sys
import json
import math
import time
import subprocess
import webbrowser
import threading
from pathlib import Path
from datetime import datetime

from flask import Flask, render_template, request, jsonify
from dotenv import load_dotenv
from mutagen import File as MutagenFile
from pydub import AudioSegment
from pydub.utils import mediainfo

# Load .env
load_dotenv(override=True)

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 2 * 1024 * 1024 * 1024  # 2GB

# Config file path
CONFIG_PATH = Path(__file__).parent / 'config.json'
UPLOAD_DIR = Path(__file__).parent / 'uploads'
UPLOAD_DIR.mkdir(exist_ok=True)

DEFAULT_CONFIG = {
    'api_key': '',
    'openai_api_key': '',
    'transcription_engine': 'elevenlabs',  # 'elevenlabs' or 'openai'
    'output_folder': str(Path.home() / 'Documents' / 'Transcripts'),
    'default_language': 'el',
    'timestamps_enabled': True,
    'diarization_enabled': True,
    'filler_removal': False,
    'max_speakers': 5,
    'timestamp_format': 'mm:ss',
    'model_version': 'scribe_v2',
    'auto_open_notepad': True,
    'auto_compress': True,
    # ── Νέα (2026-09-03) ──
    'openai_model': 'auto',        # auto | gpt-transcribe | gpt-4o-mini-transcribe
                                   # | gpt-4o-transcribe-diarize | whisper-1
    'keyterms': [],                # Λεξικό δικών σου όρων (max 100)
    'extra_formats': [],           # srt | docx | pdf | html  (ElevenLabs, δωρεάν)
    'mark_low_confidence': False,  # Σήμανση αμφίβολων λέξεων με **λέξη**
    'confidence_threshold': 0.5,
    'diarization_sensitivity': 'auto',  # auto | fewer | more
    'speaker_rename': False        # Ρωτάει ονόματα ομιλητών πριν την αποθήκευση
}

# ── Τιμές ανά μοντέλο (δολάρια/λεπτό), επαληθευμένες 2026-09-03 ──
OPENAI_RATES = {
    'gpt-transcribe': 0.0045,
    'gpt-4o-transcribe': 0.006,
    'gpt-4o-mini-transcribe': 0.003,
    'gpt-4o-transcribe-diarize': 0.006,
    'whisper-1': 0.006,
}
# ElevenLabs Scribe v2: $0.22/ώρα. Το keyterms προσθέτει $0.05/ώρα.
ELEVENLABS_RATE_PER_MIN = 0.22 / 60
ELEVENLABS_KEYTERMS_EXTRA_PER_MIN = 0.05 / 60


def pick_openai_model(config):
    """Διαλέγει το μοντέλο OpenAI. 'auto' = diarize όταν θέλουμε ομιλητές."""
    choice = config.get('openai_model', 'auto')
    if choice and choice != 'auto':
        return choice
    if config.get('diarization_enabled', False):
        return 'gpt-4o-transcribe-diarize'
    return 'gpt-transcribe'


def normalize_keyterms(raw):
    """Καθαρίζει τη λίστα όρων στα όρια του API: <=100, <50 χαρ., <=5 λέξεις."""
    if isinstance(raw, str):
        raw = raw.replace(',', '\n').split('\n')
    if not isinstance(raw, list):
        return []
    out = []
    for t in raw:
        t = str(t).strip()
        if not t or len(t) >= 50 or len(t.split()) > 5:
            continue
        if t not in out:
            out.append(t)
        if len(out) >= 100:
            break
    return out

# Filler words/patterns to remove (safe whitelist approach)
FILLER_PATTERNS = {
    # English fillers
    'um', 'uh', 'uhh', 'uhm', 'umm', 'hmm', 'hm', 'hmm-hmm',
    'mm-hmm', 'mm', 'mmm', 'mhm', 'uh-huh', 'ah', 'ahh',
    'er', 'err', 'erm',
    # Greek fillers
    'εε', 'εεε', 'εμ', 'χμ', 'χμμ', 'μμ', 'μμμ', 'αα', 'ααα',
}

# Full-line filler patterns (lines that are ONLY fillers/interjections)
FILLER_LINE_PATTERNS = {
    'mm-hmm', 'mm-hmm.', 'mm.', 'mmm.', 'hmm.', 'hm.', 'mhm.',
    'uh-huh.', 'uh-huh', 'um.', 'uh.', 'ah.', 'ahh.',
    'yeah.', 'yes.', 'okay.', 'ok.', 'right.', 'sure.',
    'yeah, yeah.', 'yeah, yeah, yeah.', 'mm-hmm.', 'true.',
    'nice.', 'ναι.', 'ναι, ναι.', 'εντάξει.', 'σωστά.',
    'μμ.', 'χμ.', 'αα.',
}

def remove_fillers_from_word(text):
    """Remove filler words from text, preserving meaningful content."""
    import re
    words = text.split()
    cleaned = []
    for w in words:
        # Strip punctuation for comparison
        stripped = re.sub(r'[.,;:!?\-]', '', w.lower())
        if stripped not in FILLER_PATTERNS:
            cleaned.append(w)
    result = ' '.join(cleaned).strip()
    # Clean up double spaces
    result = re.sub(r'\s{2,}', ' ', result)
    return result

def is_filler_line(text):
    """Check if entire line is just filler (safe to remove completely)."""
    stripped = text.strip().lower()
    # Remove speaker prefix like "A: " or "B: "
    import re
    stripped_no_prefix = re.sub(r'^[A-Z]:\s*', '', stripped)
    return stripped_no_prefix in FILLER_LINE_PATTERNS

def clean_transcript(text, remove_empty_lines=True):
    """Remove filler words and filler-only lines from transcript text."""
    import re
    lines = text.split('\n')
    cleaned_lines = []
    header_count = 0  # Count === lines, body starts after the 2nd one

    for line in lines:
        # Keep header section as-is (between === lines)
        if line.startswith('===='):
            cleaned_lines.append(line)
            header_count += 1
            continue
        if header_count < 2:
            # Still in header
            cleaned_lines.append(line)
            continue

        # Empty lines
        if not line.strip():
            cleaned_lines.append(line)
            continue

        # Check if entire line is filler → skip it
        # Extract text after timestamp + optional speaker prefix
        match = re.match(r'^(\[[\d:]+\]\s*(?:[A-Z]:\s*)?)(.*)', line)
        if match:
            prefix = match.group(1)
            content = match.group(2)

            # Is the whole content just filler?
            if is_filler_line(content):
                continue  # Skip this line entirely

            # Clean fillers from within the text
            cleaned_content = remove_fillers_from_word(content)
            if cleaned_content:
                cleaned_lines.append(f'{prefix}{cleaned_content}')
            # If cleaning removed everything, skip the line
        else:
            # Non-timestamped line, keep as-is
            cleaned_lines.append(line)

    return '\n'.join(cleaned_lines)

# OpenAI Whisper max file size (25MB per request)
WHISPER_MAX_SIZE = 25 * 1024 * 1024
# Ρυθμός συμπίεσης των κομματιών. Ορίζει και πόσο μεγάλο μπορεί να είναι το καθένα.
CHUNK_BITRATE_KBPS = 128


def load_config():
    """Load config from JSON file."""
    if CONFIG_PATH.exists():
        try:
            with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
                saved = json.load(f)
                config = {**DEFAULT_CONFIG, **saved}
                return config
        except Exception:
            pass
    return DEFAULT_CONFIG.copy()


def save_config(config):
    """Save config to JSON file."""
    with open(CONFIG_PATH, 'w', encoding='utf-8') as f:
        json.dump(config, f, indent=2, ensure_ascii=False)


def _format_duration(seconds):
    """Format seconds into HH:MM:SS or MM:SS string."""
    mins, secs = divmod(int(seconds), 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f'{hours}:{mins:02d}:{secs:02d}'
    return f'{mins:02d}:{secs:02d}'


def _probe_duration(filepath):
    """Get duration using ffprobe (works for all formats including video)."""
    try:
        cmd = ['ffprobe', '-v', 'quiet', '-print_format', 'json',
               '-show_format', filepath]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if result.returncode == 0:
            data = json.loads(result.stdout)
            dur = float(data.get('format', {}).get('duration', 0))
            if dur > 0:
                return dur
    except Exception:
        pass
    return 0


def get_audio_info(filepath):
    """Get audio file information using mutagen, ffprobe, and pydub."""
    info = {
        'filename': os.path.basename(filepath),
        'size_bytes': os.path.getsize(filepath),
        'size_mb': round(os.path.getsize(filepath) / (1024 * 1024), 1),
        'format': os.path.splitext(filepath)[1].lstrip('.').upper(),
        'duration_seconds': 0,
        'duration_formatted': '00:00',
        'sample_rate': 0,
        'channels': 0,
        'bitrate': 0
    }

    # For video files, skip mutagen entirely — use ffprobe
    if is_video_file(filepath):
        dur = _probe_duration(filepath)
        if dur > 0:
            info['duration_seconds'] = int(dur)
            info['duration_formatted'] = _format_duration(dur)
        return info

    # For audio files, try mutagen first
    try:
        audio = MutagenFile(filepath)
        if audio and audio.info:
            info['duration_seconds'] = int(audio.info.length)
            info['duration_formatted'] = _format_duration(audio.info.length)
            if hasattr(audio.info, 'sample_rate'):
                info['sample_rate'] = audio.info.sample_rate
            if hasattr(audio.info, 'channels'):
                info['channels'] = audio.info.channels
            if hasattr(audio.info, 'bitrate'):
                info['bitrate'] = audio.info.bitrate
    except Exception:
        pass

    # Fallback: ffprobe (handles edge cases mutagen can't)
    if info['duration_seconds'] == 0:
        dur = _probe_duration(filepath)
        if dur > 0:
            info['duration_seconds'] = int(dur)
            info['duration_formatted'] = _format_duration(dur)

    return info


def compress_to_mp3(filepath, bitrate='128k'):
    """Compress WAV/large files to MP3 using FFmpeg subprocess (faster for large files)."""
    output_path = filepath.rsplit('.', 1)[0] + '_compressed.mp3'
    try:
        cmd = ['ffmpeg', '-y', '-i', filepath, '-vn', '-acodec', 'libmp3lame',
               '-b:a', bitrate, '-ar', '44100', '-ac', '1', output_path]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if result.returncode != 0:
            raise Exception(result.stderr[-500:] if result.stderr else 'FFmpeg error')
        return output_path
    except subprocess.TimeoutExpired:
        raise Exception('Η συμπίεση έληξε (timeout 10 λεπτά)')
    except Exception as e:
        raise Exception(f'Σφάλμα συμπίεσης: {str(e)}')


# Maximum file size ElevenLabs accepts (bytes)
ELEVENLABS_MAX_SIZE = 2 * 1024 * 1024 * 1024  # 2GB

VIDEO_EXTENSIONS = {'.mp4', '.mkv', '.avi', '.mov', '.webm', '.flv', '.wmv'}


def is_video_file(filepath):
    """Check if file is a video format."""
    ext = os.path.splitext(filepath)[1].lower()
    return ext in VIDEO_EXTENSIONS


def extract_audio_from_video(filepath):
    """Extract audio track from video file using FFmpeg. Returns path to MP3."""
    output_path = filepath.rsplit('.', 1)[0] + '_audio.mp3'
    try:
        cmd = ['ffmpeg', '-y', '-i', filepath, '-vn', '-acodec', 'libmp3lame',
               '-b:a', '192k', '-ar', '44100', output_path]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if result.returncode != 0:
            raise Exception(result.stderr[-500:] if result.stderr else 'FFmpeg error')
        return output_path
    except subprocess.TimeoutExpired:
        raise Exception('Η εξαγωγή ήχου έληξε (timeout 10 λεπτά)')
    except Exception as e:
        raise Exception(f'Σφάλμα εξαγωγής ήχου: {str(e)}')


def format_timestamp(seconds, fmt='mm:ss'):
    """Format seconds to timestamp string."""
    mins, secs = divmod(int(seconds), 60)
    hours, mins = divmod(mins, 60)
    if fmt == 'hh:mm:ss':
        return f'[{hours:02d}:{mins:02d}:{secs:02d}]'
    else:
        total_mins = hours * 60 + mins
        return f'[{total_mins:02d}:{secs:02d}]'


def transcribe_audio(filepath, config):
    """Transcribe audio using ElevenLabs Scribe v2 API."""
    from elevenlabs import ElevenLabs

    client = ElevenLabs(api_key=config['api_key'])

    # Prepare parameters
    language = config.get('default_language', 'el')
    if language == 'auto':
        language = None

    diarize = config.get('diarization_enabled', False)
    num_speakers = config.get('max_speakers', 5) if diarize else None

    kwargs = {
        'model_id': config.get('model_version', 'scribe_v2'),
        'language_code': language if language else None,
        'diarize': diarize,
        'tag_audio_events': False,
    }

    # Ευαισθησία ομιλητών. Το API τη δέχεται ΜΟΝΟ όταν num_speakers είναι κενό,
    # οπότε μια μη-αυτόματη επιλογή ακυρώνει το «Μέγιστοι Ομιλητές».
    sensitivity = config.get('diarization_sensitivity', 'auto')
    if diarize and sensitivity in ('fewer', 'more'):
        kwargs['diarization_threshold'] = 0.35 if sensitivity == 'fewer' else 0.12
    else:
        kwargs['num_speakers'] = num_speakers

    # Λεξικό δικών μας όρων (χρεώνεται μόνο όταν δεν είναι άδειο)
    keyterms = normalize_keyterms(config.get('keyterms', []))
    if keyterms:
        kwargs['keyterms'] = keyterms

    # Επιπλέον μορφές εξόδου (srt, docx, pdf, html) στην ίδια κλήση, χωρίς χρέωση
    extra = [f for f in config.get('extra_formats', []) if f in ('srt', 'docx', 'pdf', 'html')]
    if extra:
        kwargs['additional_formats'] = [
            {
                'format': f,
                'include_speakers': diarize,
                'include_timestamps': config.get('timestamps_enabled', True),
            }
            for f in extra
        ]

    with open(filepath, 'rb') as audio_file:
        kwargs['file'] = audio_file
        result = client.speech_to_text.convert(**kwargs)

    return result


def split_audio_for_whisper(filepath):
    """Split audio file into chunks under 25MB for Whisper API.
    Returns list of chunk file paths."""
    file_size = os.path.getsize(filepath)
    if file_size <= WHISPER_MAX_SIZE:
        return [filepath]

    duration = _probe_duration(filepath)
    if duration <= 0:
        raise Exception('Δεν μπόρεσα να βρω τη διάρκεια του αρχείου για splitting.')

    # Τα κομμάτια βγαίνουν ΣΥΜΠΙΕΣΜΕΝΑ σε 128k mono. Άρα το πλήθος τους μετριέται
    # από το μέγεθος ΜΕΤΑ τη συμπίεση.
    # 128 kbps = 16.000 bytes/δευτ. Κρατάμε 10% περιθώριο κάτω από το όριο.
    bytes_per_second = CHUNK_BITRATE_KBPS * 1000 / 8
    max_chunk_seconds = (WHISPER_MAX_SIZE * 0.9) / bytes_per_second
    num_chunks = max(1, math.ceil(duration / max_chunk_seconds))

    chunk_duration = duration / num_chunks
    chunks = []

    for i in range(num_chunks):
        start_time = i * chunk_duration
        chunk_path = filepath.rsplit('.', 1)[0] + f'_chunk{i}.mp3'
        cmd = ['ffmpeg', '-y', '-i', filepath,
               '-ss', str(start_time), '-t', str(chunk_duration),
               '-vn', '-acodec', 'libmp3lame', '-b:a', f'{CHUNK_BITRATE_KBPS}k',
               '-ar', '16000', '-ac', '1', chunk_path]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if result.returncode != 0:
            # Cleanup chunks created so far
            for c in chunks:
                try: os.remove(c)
                except: pass
            raise Exception(f'Σφάλμα splitting chunk {i}: {result.stderr[-200:]}')
        # Only add if file actually has content
        if os.path.exists(chunk_path) and os.path.getsize(chunk_path) > 1000:
            chunks.append(chunk_path)

    return chunks


def transcribe_openai(filepath, config):
    """Μεταγραφή με OpenAI. Διαλέγει μοντέλο, χειρίζεται αρχεία >25MB σε κομμάτια.

    Τα όρια του API (openai 2.21.0):
      - gpt-4o-transcribe-diarize: response_format='diarized_json' για ομιλητές,
        απαιτεί chunking_strategy για >30 δευτ., ΔΕΝ δέχεται prompt.
      - gpt-transcribe / gpt-4o-mini-transcribe: μόνο response_format='json'
        (χωρίς χρονοσημάνσεις), δέχονται prompt.
      - whisper-1: verbose_json + timestamp_granularities, δέχεται prompt.
    """
    from openai import OpenAI

    client = OpenAI(api_key=config['openai_api_key'])

    language = config.get('default_language', 'el')
    # Whisper uses ISO 639-1 codes (el, en, etc.)
    if language == 'auto':
        language = None

    model = pick_openai_model(config)
    is_diarize = model == 'gpt-4o-transcribe-diarize'
    wants_speakers = config.get('diarization_enabled', False)
    # Το λεξικό όρων περνάει ως prompt εκεί που το δέχεται το μοντέλο
    keyterms = normalize_keyterms(config.get('keyterms', []))

    # Check if we need to split
    chunks = split_audio_for_whisper(filepath)
    all_segments = []
    full_text_parts = []
    time_offset = 0.0

    for chunk_path in chunks:
        with open(chunk_path, 'rb') as audio_file:
            kwargs = {'model': model, 'file': audio_file}

            if is_diarize:
                kwargs['response_format'] = 'diarized_json'
                # Υποχρεωτικό για είσοδο πάνω από 30 δευτερόλεπτα. Κόβει στις σιωπές.
                kwargs['chunking_strategy'] = 'auto'
            elif model == 'whisper-1':
                kwargs['response_format'] = 'verbose_json'
                kwargs['timestamp_granularities'] = ['segment']
                if keyterms:
                    kwargs['prompt'] = ', '.join(keyterms)
            else:
                kwargs['response_format'] = 'json'
                if keyterms:
                    kwargs['prompt'] = ', '.join(keyterms)

            if language:
                kwargs['language'] = language

            result = client.audio.transcriptions.create(**kwargs)

        # Collect segments with offset
        if hasattr(result, 'segments') and result.segments:
            for seg in result.segments:
                get = (lambda k, d=None: seg.get(k, d)) if isinstance(seg, dict) \
                    else (lambda k, d=None: getattr(seg, k, d))
                seg_dict = {
                    'start': (get('start', 0) or 0) + time_offset,
                    'end': (get('end', 0) or 0) + time_offset,
                    'text': get('text', '') or ''
                }
                if is_diarize and wants_speakers:
                    seg_dict['speaker'] = get('speaker', None)
                all_segments.append(seg_dict)

        # Get chunk duration for offset
        chunk_dur = getattr(result, 'duration', None) if is_diarize else None
        if not chunk_dur or chunk_dur <= 0:
            chunk_dur = _probe_duration(chunk_path)
        if chunk_dur > 0:
            time_offset += chunk_dur

        # Collect text
        text = result.text if hasattr(result, 'text') else ''
        if text:
            full_text_parts.append(text.strip())

    # Cleanup chunk files (only if they were created by splitting)
    if len(chunks) > 1:
        for chunk_path in chunks:
            try: os.remove(chunk_path)
            except: pass

    # Return a dict that mimics ElevenLabs result structure (for build_transcript_text)
    return {
        '_engine': 'openai',
        '_model': model,
        'text': ' '.join(full_text_parts),
        'segments': all_segments,
        'language': language or getattr(result, 'language', 'unknown')
    }


def build_transcript_text(result, config, audio_info, original_filename=None):
    """Build the final transcript text from API result.
    Supports both ElevenLabs (object with .words) and OpenAI Whisper (dict with segments)."""
    lines = []
    timestamps = config.get('timestamps_enabled', True)
    diarize = config.get('diarization_enabled', False)
    fmt = config.get('timestamp_format', 'mm:ss')
    is_openai = isinstance(result, dict) and result.get('_engine') == 'openai'

    # Header
    lines.append('=' * 60)
    lines.append(f'SOUNDWAVER TRANSCRIPT')
    display_filename = original_filename or audio_info["filename"]
    lines.append(f'Αρχείο: {display_filename}')
    lines.append(f'Διάρκεια: {audio_info["duration_formatted"]}')
    lines.append(f'Μέγεθος: {audio_info["size_mb"]} MB')

    # Language
    lang_map = {
        'el': 'Ελληνικά', 'ell': 'Ελληνικά', 'gre': 'Ελληνικά',
        'en': 'Αγγλικά', 'eng': 'Αγγλικά',
        'auto': 'Αυτόματη ανίχνευση'
    }
    if is_openai:
        detected_lang = result.get('language', None)
    else:
        detected_lang = getattr(result, 'language_code', None)
    lang_display = lang_map.get(detected_lang, detected_lang or 'Άγνωστη')
    lines.append(f'Γλώσσα: {lang_display}')

    lines.append(f'Ημερομηνία: {datetime.now().strftime("%d/%m/%Y %H:%M")}')

    if is_openai:
        lines.append(f'Μοντέλο: OpenAI {result.get("_model", "whisper-1")}')
    else:
        lines.append(f'Μοντέλο: ElevenLabs {config.get("model_version", "scribe_v2")}')
    keyterms_used = normalize_keyterms(config.get('keyterms', []))
    if keyterms_used:
        lines.append(f'Λεξικό όρων: {len(keyterms_used)} λέξεις')
    lines.append('=' * 60)
    lines.append('')

    def get_speaker_label(speaker_id):
        """Convert speaker_id to letter (A, B, C...)."""
        try:
            num = int(speaker_id.replace('speaker_', '')) if isinstance(speaker_id, str) else int(speaker_id)
        except (ValueError, AttributeError):
            num = hash(str(speaker_id)) % 26
        return chr(65 + num % 26)

    # ── OpenAI Whisper output (segment-based) ──
    if is_openai:
        segments = result.get('segments', [])
        if segments:
            for seg in segments:
                text = seg.get('text', '').strip()
                if not text:
                    continue
                prefix = ''
                if timestamps:
                    prefix = format_timestamp(seg.get('start', 0), fmt) + ' '
                speaker = seg.get('speaker') if diarize else None
                if speaker:
                    # Το OpenAI δίνει ήδη γράμματα (A, B, C)
                    prefix += f'{str(speaker).strip()}: '
                lines.append(f'{prefix}{text}')
        elif result.get('text'):
            lines.append(result['text'])

        return '\n'.join(lines)

    # ── ElevenLabs output (word-based) ──
    mark_low = config.get('mark_low_confidence', False)
    conf_threshold = float(config.get('confidence_threshold', 0.5) or 0.5)
    drop_fillers = config.get('filler_removal', False)

    def maybe_mark(text, word_obj):
        """Σημαίνει τις αμφίβολες λέξεις με **λέξη**.
        Παρακάμπτει όσες θα σβήσει έτσι κι αλλιώς η αφαίρεση fillers, ώστε να
        συνεχίσει να τις αναγνωρίζει το clean_transcript. Ελέγχει ΚΑΙ τα δύο
        σύνολα: τα ενδιάμεσα («εε») και τις ολόκληρες γραμμές («Ναι.»)."""
        if not mark_low:
            return text
        conf = getattr(word_obj, 'confidence', None)
        if conf is None or conf >= conf_threshold:
            return text
        if drop_fillers:
            import re as _re
            lowered = text.lower().strip()
            if _re.sub(r'[.,;:!?\-]', '', lowered) in FILLER_PATTERNS:
                return text
            if lowered in FILLER_LINE_PATTERNS:
                return text
        return f'**{text}**'

    if hasattr(result, 'words') and result.words:
        current_speaker = None
        current_line = []
        current_start = 0

        for word in result.words:
            raw_text = (word.text if hasattr(word, 'text') else str(word)).strip()
            if not raw_text:
                continue
            word_text = maybe_mark(raw_text, word)
            word_start = word.start if hasattr(word, 'start') else 0
            word_speaker = None

            if diarize and hasattr(word, 'speaker_id'):
                word_speaker = word.speaker_id

            # Speaker change or new segment
            if diarize and word_speaker is not None and word_speaker != current_speaker:
                # Flush current line
                if current_line:
                    line = ' '.join(current_line)
                    prefix = ''
                    if timestamps:
                        prefix = format_timestamp(current_start, fmt) + ' '
                    if current_speaker is not None:
                        prefix += f'{get_speaker_label(current_speaker)}: '
                    lines.append(f'{prefix}{line}')
                    current_line = []

                current_speaker = word_speaker
                current_start = word_start

            if not current_line:
                current_start = word_start

            current_line.append(word_text)

            # Break on sentence endings (η σήμανση ** δεν πρέπει να το μπερδέψει)
            if raw_text.rstrip().endswith(('.', '!', '?', ';', '·')):
                line = ' '.join(current_line)
                prefix = ''
                if timestamps:
                    prefix = format_timestamp(current_start, fmt) + ' '
                if diarize and current_speaker is not None:
                    prefix += f'{get_speaker_label(current_speaker)}: '
                lines.append(f'{prefix}{line}')
                current_line = []

        # Flush remaining
        if current_line:
            line = ' '.join(current_line)
            prefix = ''
            if timestamps:
                prefix = format_timestamp(current_start, fmt) + ' '
            if diarize and current_speaker is not None:
                prefix += f'{get_speaker_label(current_speaker)}: '
            lines.append(f'{prefix}{line}')

    elif hasattr(result, 'text') and result.text:
        # Fallback: plain text
        lines.append(result.text)

    return '\n'.join(lines)


def save_extra_formats(result, txt_path):
    """Σώζει τα επιπλέον αρχεία (srt, docx, pdf, html) δίπλα στο .txt.
    Το ElevenLabs τα γυρνάει στην ίδια κλήση, χωρίς δεύτερη χρέωση."""
    import base64
    extras = getattr(result, 'additional_formats', None)
    if not extras:
        return []
    saved = []
    base = Path(txt_path).with_suffix('')
    for item in extras:
        try:
            ext = getattr(item, 'file_extension', None) or 'txt'
            content = getattr(item, 'content', '')
            is_b64 = getattr(item, 'is_base_64_encoded', False)
            target = Path(f'{base}.{ext.lstrip(".")}')
            if is_b64:
                target.write_bytes(base64.b64decode(content))
            else:
                target.write_text(content, encoding='utf-8')
            saved.append(str(target))
        except Exception as e:
            print(f'[extra-format] Απέτυχε το {getattr(item, "requested_format", "?")}: {e}')
    return saved


SPEAKER_LINE_RE = None


def detect_speakers(transcript):
    """Βρίσκει τις ετικέτες ομιλητών (A, B, C...) μέσα στο έτοιμο κείμενο."""
    import re
    global SPEAKER_LINE_RE
    if SPEAKER_LINE_RE is None:
        # Προαιρετική χρονοσήμανση, μετά ετικέτα ομιλητή, μετά άνω κάτω τελεία
        SPEAKER_LINE_RE = re.compile(r'^(?:\[\d{2}:\d{2}(?::\d{2})?\]\s*)?([A-Z]{1,12}):\s')
    found = []
    for line in transcript.split('\n'):
        m = SPEAKER_LINE_RE.match(line)
        if m and m.group(1) not in found:
            found.append(m.group(1))
    return found


def rename_speakers(transcript, mapping):
    """Αντικαθιστά τις ετικέτες ομιλητών με πραγματικά ονόματα."""
    import re
    if not mapping:
        return transcript
    out = []
    for line in transcript.split('\n'):
        m = re.match(r'^((?:\[\d{2}:\d{2}(?::\d{2})?\]\s*)?)([A-Z]{1,12}):(\s)', line)
        if m and m.group(2) in mapping:
            new_name = str(mapping[m.group(2)]).strip()
            if new_name:
                line = f'{m.group(1)}{new_name}:{m.group(3)}' + line[m.end():]
        out.append(line)
    return '\n'.join(out)


def calculate_cost(duration_seconds, engine='elevenlabs', model=None, keyterms=False):
    """Κόστος: το ElevenLabs μετράει credits, το OpenAI δολάρια."""
    minutes = duration_seconds / 60
    if engine == 'openai':
        rate = OPENAI_RATES.get(model or 'whisper-1', 0.006)
        cost = minutes * rate
        # Σταθερά 4 δεκαδικά, ώστε να μη βγαίνει «$0.0» σε μικρό αρχείο
        return {'value': round(cost, 4), 'unit': '$', 'display': f'${cost:.4f}'}
    else:
        # ElevenLabs: ~96 credits/λεπτό (μετρημένο: 2.873 credits σε 30 λεπτά)
        credits = int(minutes * 96)
        # Το λεξικό όρων χρεώνεται επιπλέον, το δείχνουμε σε δολάρια δίπλα
        display = f'{credits:,} credits'
        if keyterms:
            extra = minutes * ELEVENLABS_KEYTERMS_EXTRA_PER_MIN
            display += f' (+${extra:.4f} λεξικό)'
        return {'value': credits, 'unit': 'credits', 'display': display}


# ─── Routes ───────────────────────────────────────────────

@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/config', methods=['GET'])
def get_config():
    config = load_config()
    # Don't send full API keys to frontend
    safe_config = config.copy()
    # ElevenLabs key
    if safe_config.get('api_key'):
        key = safe_config['api_key']
        safe_config['api_key_masked'] = '********' + key[-4:] if len(key) > 4 else '****'
        safe_config['api_key_set'] = True
    else:
        safe_config['api_key_masked'] = ''
        safe_config['api_key_set'] = False
    safe_config.pop('api_key', None)
    # OpenAI key
    if safe_config.get('openai_api_key'):
        okey = safe_config['openai_api_key']
        safe_config['openai_key_masked'] = '********' + okey[-4:] if len(okey) > 4 else '****'
        safe_config['openai_key_set'] = True
    else:
        safe_config['openai_key_masked'] = ''
        safe_config['openai_key_set'] = False
    safe_config.pop('openai_api_key', None)
    return jsonify(safe_config)


@app.route('/api/config', methods=['POST'])
def update_config():
    config = load_config()
    data = request.json

    for key in DEFAULT_CONFIG:
        if key in data:
            config[key] = data[key]

    # Το λεξικό όρων έρχεται ως κείμενο από το textarea, μία λέξη ανά γραμμή
    if 'keyterms' in data:
        config['keyterms'] = normalize_keyterms(data['keyterms'])

    # Create output folder if it doesn't exist
    output_folder = Path(config['output_folder'])
    output_folder.mkdir(parents=True, exist_ok=True)

    save_config(config)
    return jsonify({'status': 'ok'})


@app.route('/api/test-key', methods=['POST'])
def test_api_key():
    """Test if the ElevenLabs API key is valid."""
    config = load_config()
    if not config.get('api_key'):
        return jsonify({'valid': False, 'error': 'Δεν έχει οριστεί ElevenLabs API key'})

    try:
        from elevenlabs import ElevenLabs
        client = ElevenLabs(api_key=config['api_key'])
        user = client.user.get()
        return jsonify({
            'valid': True,
            'message': 'ElevenLabs API key έγκυρο!'
        })
    except Exception as e:
        return jsonify({'valid': False, 'error': str(e)})


@app.route('/api/test-openai-key', methods=['POST'])
def test_openai_key():
    """Test if the OpenAI API key is valid."""
    config = load_config()
    if not config.get('openai_api_key'):
        return jsonify({'valid': False, 'error': 'Δεν έχει οριστεί OpenAI API key'})

    try:
        from openai import OpenAI
        client = OpenAI(api_key=config['openai_api_key'])
        # List models to verify the key works
        models = client.models.list()
        return jsonify({
            'valid': True,
            'message': 'OpenAI API key έγκυρο!'
        })
    except Exception as e:
        return jsonify({'valid': False, 'error': str(e)})


@app.route('/api/file-info', methods=['POST'])
def file_info():
    """Get audio file info without transcribing."""
    if 'file' not in request.files:
        return jsonify({'error': 'Δεν επιλέχθηκε αρχείο'}), 400

    file = request.files['file']
    if file.filename == '':
        return jsonify({'error': 'Δεν επιλέχθηκε αρχείο'}), 400

    # Save temporarily to get info
    temp_path = str(UPLOAD_DIR / file.filename)
    file.save(temp_path)

    try:
        is_video = is_video_file(temp_path)
        info = get_audio_info(temp_path)
        info['is_video'] = is_video
        if is_video:
            info['note'] = 'Video - ο ήχος θα εξαχθεί αυτόματα'
        return jsonify(info)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/transcribe', methods=['POST'])
def transcribe():
    """Main transcription endpoint. Supports ElevenLabs and OpenAI engines.

    Bulk mode params (all optional, default false):
      - bulk_mode: skip interactive modals (size_warning, confirm_overwrite),
                   auto-compress oversized files, auto-rename existing outputs.
      - skip_save: return transcript JSON without writing to disk
                   (frontend collects all transcripts and POSTs to /api/save-combined).
      - auto_open: override the auto_open_notepad config setting per request.
    """
    config = load_config()

    engine = request.form.get('engine') or config.get('transcription_engine', 'elevenlabs')

    if engine == 'openai':
        if not config.get('openai_api_key'):
            return jsonify({'error': 'Δεν έχει οριστεί OpenAI API key. Πήγαινε στις Ρυθμίσεις.'}), 400
    else:
        if not config.get('api_key'):
            return jsonify({'error': 'Δεν έχει οριστεί ElevenLabs API key. Πήγαινε στις Ρυθμίσεις.'}), 400

    if 'file' not in request.files:
        return jsonify({'error': 'Δεν επιλέχθηκε αρχείο'}), 400

    file = request.files['file']
    if file.filename == '':
        return jsonify({'error': 'Δεν επιλέχθηκε αρχείο'}), 400

    # Bulk-mode flags
    bulk_mode = request.form.get('bulk_mode') == 'true'
    skip_save = request.form.get('skip_save') == 'true'
    auto_open_override = request.form.get('auto_open')  # 'true' / 'false' / None

    # Override config with request params
    if request.form.get('language'):
        config['default_language'] = request.form['language']
    if request.form.get('timestamps') is not None:
        config['timestamps_enabled'] = request.form['timestamps'] == 'true'
    if request.form.get('diarization') is not None:
        config['diarization_enabled'] = request.form['diarization'] == 'true'
    if request.form.get('max_speakers'):
        config['max_speakers'] = int(request.form['max_speakers'])

    original_filename = file.filename
    temp_path = str(UPLOAD_DIR / original_filename)
    file.save(temp_path)

    temp_files = [temp_path]

    try:
        # Step 1: Video → Audio conversion (if needed)
        converted_from_video = False
        ext = os.path.splitext(temp_path)[1].lower()

        if is_video_file(temp_path):
            file_to_process = extract_audio_from_video(temp_path)
            temp_files.append(file_to_process)
            converted_from_video = True
        else:
            file_to_process = temp_path

        audio_info = get_audio_info(file_to_process)

        # Step 2: Size check (ElevenLabs: 2GB, OpenAI: handled by chunking)
        file_size = os.path.getsize(file_to_process)
        force_compress = False
        if engine == 'elevenlabs' and file_size > ELEVENLABS_MAX_SIZE:
            if bulk_mode:
                # Auto-compress in bulk mode (no modal interruption)
                force_compress = True
            else:
                size_gb = round(file_size / (1024 * 1024 * 1024), 2)
                return jsonify({
                    'status': 'size_warning',
                    'size_gb': size_gb,
                    'message': f'Το αρχείο ήχου είναι {size_gb} GB (max: 2 GB). Θέλεις να το συμπιέσω;',
                    'temp_path': file_to_process
                })

        # Step 3: Auto-compress WAV/FLAC/large files (or force in bulk-mode oversize)
        file_to_transcribe = file_to_process
        compressed = False

        needs_size_compress = ext in ('.wav', '.flac', '.aiff') or (
            converted_from_video and os.path.getsize(file_to_process) > 50 * 1024 * 1024
        )
        if force_compress or needs_size_compress:
            size_mb = os.path.getsize(file_to_process) / (1024 * 1024)
            if force_compress or size_mb > 50:
                file_to_transcribe = compress_to_mp3(file_to_process)
                temp_files.append(file_to_transcribe)
                compressed = True

        if engine == 'openai':
            result = transcribe_openai(file_to_transcribe, config)
        else:
            result = transcribe_audio(file_to_transcribe, config)

        transcript = build_transcript_text(result, config, audio_info, original_filename)

        # Filler removal
        filler_removal = config.get('filler_removal', False)
        if request.form.get('filler_removal') is not None:
            filler_removal = request.form['filler_removal'] == 'true'
        if filler_removal:
            transcript = clean_transcript(transcript)

        # Confidence (ElevenLabs only)
        confidence = None
        if engine != 'openai' and hasattr(result, 'words') and result.words:
            confidences = [w.confidence for w in result.words
                           if hasattr(w, 'confidence') and w.confidence is not None]
            if confidences:
                confidence = round(sum(confidences) / len(confidences) * 100, 1)

        used_model = result.get('_model') if isinstance(result, dict) else None
        cost_info = calculate_cost(
            audio_info['duration_seconds'], engine, used_model,
            keyterms=bool(normalize_keyterms(config.get('keyterms', [])))
        )

        # Ονόματα ομιλητών που βρέθηκαν, για το πάνελ μετονομασίας
        speakers_found = detect_speakers(transcript)

        # ── skip_save: return transcript without writing to disk (bulk combined mode) ──
        if skip_save:
            _cleanup_temps(temp_files)
            return jsonify({
                'status': 'success',
                'transcript': transcript,
                'output_path': None,
                'confidence': confidence,
                'cost': cost_info['display'],
                'duration': audio_info['duration_formatted'],
                'compressed': compressed,
                'converted_from_video': converted_from_video,
                'engine': engine,
                'original_filename': original_filename
            })

        # Save to disk
        output_folder = Path(config['output_folder'])
        output_folder.mkdir(parents=True, exist_ok=True)

        base_name = os.path.splitext(original_filename)[0]
        output_filename = f'{base_name}_transcript.txt'
        output_path = output_folder / output_filename

        # Πάνελ ονομάτων ομιλητών, ΠΡΙΝ γραφτεί το αρχείο. Έτσι δεν παλεύει με το
        # παράθυρο αντικατάστασης ούτε με ένα Notepad που κρατάει παλιό περιεχόμενο.
        if (config.get('speaker_rename', False) and not bulk_mode
                and len(speakers_found) >= 2):
            _cleanup_temps(temp_files)
            return jsonify({
                'status': 'need_speaker_names',
                'transcript': transcript,
                'output_path': str(output_path),
                'speakers': speakers_found,
                'confidence': confidence,
                'cost': cost_info['display'],
                'duration': audio_info['duration_formatted'],
                'compressed': compressed,
                'converted_from_video': converted_from_video,
                'engine': engine,
                'original_filename': original_filename
            })

        # Existing file handling
        if output_path.exists():
            if bulk_mode:
                # Auto-rename with counter (no modal)
                counter = 2
                while output_path.exists():
                    output_path = output_folder / f'{base_name}_transcript_{counter}.txt'
                    counter += 1
            else:
                _cleanup_temps(temp_files)
                return jsonify({
                    'status': 'confirm_overwrite',
                    'transcript': transcript,
                    'output_path': str(output_path),
                    'confidence': confidence,
                    'cost': cost_info['display'],
                    'duration': audio_info['duration_formatted'],
                    'compressed': compressed,
                    'converted_from_video': converted_from_video,
                    'engine': engine
                })

        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(transcript)

        extra_files = save_extra_formats(result, output_path)

        # Auto-open in Notepad (request param overrides config)
        if auto_open_override is not None:
            should_open = auto_open_override == 'true'
        else:
            should_open = config.get('auto_open_notepad', True)
        if should_open:
            subprocess.Popen(['notepad.exe', str(output_path)])

        _cleanup_temps(temp_files)

        return jsonify({
            'status': 'success',
            'transcript': transcript,
            'output_path': str(output_path),
            'confidence': confidence,
            'cost': cost_info['display'],
            'duration': audio_info['duration_formatted'],
            'compressed': compressed,
            'converted_from_video': converted_from_video,
            'engine': engine,
            'extra_files': extra_files,
            'original_filename': original_filename
        })

    except Exception as e:
        _cleanup_temps(temp_files)
        return jsonify({'error': str(e)}), 500


@app.route('/api/compress-and-transcribe', methods=['POST'])
def compress_and_transcribe():
    """Compress an oversized file and transcribe it."""
    config = load_config()

    if not config.get('api_key'):
        return jsonify({'error': 'Δεν έχει οριστεί API key.'}), 400

    if 'file' not in request.files:
        return jsonify({'error': 'Δεν επιλέχθηκε αρχείο'}), 400

    file = request.files['file']
    if file.filename == '':
        return jsonify({'error': 'Δεν επιλέχθηκε αρχείο'}), 400

    # Override config with request params
    if request.form.get('language'):
        config['default_language'] = request.form['language']
    if request.form.get('timestamps') is not None:
        config['timestamps_enabled'] = request.form['timestamps'] == 'true'
    if request.form.get('diarization') is not None:
        config['diarization_enabled'] = request.form['diarization'] == 'true'
    if request.form.get('max_speakers'):
        config['max_speakers'] = int(request.form['max_speakers'])

    original_filename = file.filename
    temp_path = str(UPLOAD_DIR / original_filename)
    file.save(temp_path)

    temp_files = [temp_path]

    try:
        # Step 1: Video → Audio if needed
        if is_video_file(temp_path):
            file_to_process = extract_audio_from_video(temp_path)
            temp_files.append(file_to_process)
        else:
            file_to_process = temp_path

        # Step 2: Force compress to MP3
        compressed_path = compress_to_mp3(file_to_process, bitrate='128k')
        temp_files.append(compressed_path)

        # Verify it's under 2GB now
        if os.path.getsize(compressed_path) > ELEVENLABS_MAX_SIZE:
            _cleanup_temps(temp_files)
            return jsonify({'error': 'Το αρχείο παραμένει >2GB μετά τη συμπίεση. Δοκίμασε μικρότερο αρχείο.'}), 400

        # Get audio info
        audio_info = get_audio_info(compressed_path)

        # Transcribe
        result = transcribe_audio(compressed_path, config)

        # Build transcript
        transcript = build_transcript_text(result, config, audio_info, original_filename)

        # Apply filler removal if enabled
        filler_removal = config.get('filler_removal', False)
        if request.form.get('filler_removal') is not None:
            filler_removal = request.form['filler_removal'] == 'true'
        if filler_removal:
            transcript = clean_transcript(transcript)

        # Confidence
        confidence = None
        if hasattr(result, 'words') and result.words:
            confidences = [w.confidence for w in result.words if hasattr(w, 'confidence') and w.confidence is not None]
            if confidences:
                confidence = round(sum(confidences) / len(confidences) * 100, 1)

        # Αυτή η διαδρομή είναι μόνο ElevenLabs: την ενεργοποιεί το όριο των 2GB,
        # που ελέγχεται μόνο όταν η μηχανή είναι ElevenLabs.
        cost_info = calculate_cost(
            audio_info['duration_seconds'], 'elevenlabs',
            keyterms=bool(normalize_keyterms(config.get('keyterms', [])))
        )

        # Save
        output_folder = Path(config['output_folder'])
        output_folder.mkdir(parents=True, exist_ok=True)

        base_name = os.path.splitext(original_filename)[0]
        output_filename = f'{base_name}_transcript.txt'
        output_path = output_folder / output_filename

        if output_path.exists():
            _cleanup_temps(temp_files)
            return jsonify({
                'status': 'confirm_overwrite',
                'transcript': transcript,
                'output_path': str(output_path),
                'confidence': confidence,
                'cost': cost_info['display'],
                'duration': audio_info['duration_formatted'],
                'compressed': True,
                'converted_from_video': is_video_file(temp_path)
            })

        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(transcript)

        save_extra_formats(result, output_path)

        if config.get('auto_open_notepad'):
            subprocess.Popen(['notepad.exe', str(output_path)])

        _cleanup_temps(temp_files)

        return jsonify({
            'status': 'success',
            'transcript': transcript,
            'output_path': str(output_path),
            'confidence': confidence,
            'cost': cost_info['display'],
            'duration': audio_info['duration_formatted'],
            'compressed': True,
            'converted_from_video': is_video_file(temp_path)
        })

    except Exception as e:
        _cleanup_temps(temp_files)
        return jsonify({'error': str(e)}), 500


@app.route('/api/open-file', methods=['POST'])
def open_file():
    """Open a transcript file in Notepad or the system default app."""
    data = request.json
    filepath = data.get('path', '')

    if not filepath or not os.path.exists(filepath):
        return jsonify({'error': 'Το αρχείο δεν βρέθηκε'}), 404

    try:
        subprocess.Popen(['notepad.exe', filepath])
        return jsonify({'status': 'ok'})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/open-folder', methods=['POST'])
def open_folder():
    """Open the output folder in Explorer."""
    data = request.json
    filepath = data.get('path', '')

    if filepath:
        folder = os.path.dirname(filepath)
    else:
        config = load_config()
        folder = config.get('output_folder', '')

    if not folder or not os.path.exists(folder):
        return jsonify({'error': 'Ο φάκελος δεν βρέθηκε'}), 404

    try:
        subprocess.Popen(['explorer.exe', folder])
        return jsonify({'status': 'ok'})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/save-transcript', methods=['POST'])
def save_transcript():
    """Save transcript (used for overwrite confirmation)."""
    data = request.json
    config = load_config()

    output_path = data.get('output_path')
    transcript = data.get('transcript')
    overwrite = data.get('overwrite', False)
    speaker_names = data.get('speaker_names') or {}

    if not output_path or not transcript:
        return jsonify({'error': 'Λείπουν δεδομένα'}), 400

    # Πραγματικά ονόματα στη θέση των A, B, C
    if speaker_names:
        transcript = rename_speakers(transcript, speaker_names)

    path = Path(output_path)

    if path.exists() and not overwrite:
        # Create numbered version
        base = path.stem
        ext = path.suffix
        counter = 2
        while path.exists():
            path = path.parent / f'{base}_{counter}{ext}'
            counter += 1

    with open(path, 'w', encoding='utf-8') as f:
        f.write(transcript)

    # Auto-open in Notepad
    if config.get('auto_open_notepad'):
        subprocess.Popen(['notepad.exe', str(path)])

    return jsonify({'status': 'ok', 'output_path': str(path), 'transcript': transcript})


@app.route('/api/save-combined', methods=['POST'])
def save_combined():
    """Save multiple transcripts as ONE combined .txt file (bulk mode).

    POST JSON:
      {
        "transcripts": [{"filename": "meeting1.mp3", "transcript": "..."}, ...],
        "output_filename": "optional-custom-name.txt",  (default: bulk-transcripts-YYYYMMDD-HHMMSS.txt)
        "auto_open": true  (default: true)
      }
    """
    config = load_config()
    data = request.json or {}

    transcripts = data.get('transcripts', [])
    if not transcripts:
        return jsonify({'error': 'Δεν υπάρχουν transcripts προς συνένωση'}), 400

    output_folder = Path(config['output_folder'])
    output_folder.mkdir(parents=True, exist_ok=True)

    # Filename
    custom_name = data.get('output_filename', '').strip()
    if custom_name:
        if not custom_name.lower().endswith('.txt'):
            custom_name += '.txt'
        filename = custom_name
    else:
        ts = datetime.now().strftime('%Y%m%d-%H%M%S')
        filename = f'bulk-transcripts-{ts}.txt'

    output_path = output_folder / filename
    # Auto-rename if exists
    if output_path.exists():
        base = output_path.stem
        ext = output_path.suffix
        counter = 2
        while output_path.exists():
            output_path = output_folder / f'{base}_{counter}{ext}'
            counter += 1

    # Build combined content with master header + per-file separators
    sep = '\n\n\n' + ('#' * 60) + '\n'
    parts = []

    master_header = [
        '=' * 60,
        'SOUNDWAVER COMBINED TRANSCRIPT',
        f'Αρχεία: {len(transcripts)}',
        f'Ημερομηνία: {datetime.now().strftime("%d/%m/%Y %H:%M")}',
        '=' * 60,
        '',
    ]
    parts.append('\n'.join(master_header))

    for i, item in enumerate(transcripts, 1):
        fname = item.get('filename', f'file_{i}')
        text = item.get('transcript', '').strip()
        if not text:
            continue
        marker = f'{sep}# FILE {i}/{len(transcripts)}: {fname}\n' + ('#' * 60) + '\n\n'
        parts.append(marker + text)

    combined_text = ''.join(parts)

    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(combined_text)

    auto_open = data.get('auto_open')
    if auto_open is None:
        auto_open = config.get('auto_open_notepad', True)
    if auto_open:
        subprocess.Popen(['notepad.exe', str(output_path)])

    return jsonify({
        'status': 'ok',
        'output_path': str(output_path),
        'filename': output_path.name,
        'count': len(transcripts)
    })


def _cleanup_temps(temp_files):
    """Clean up all temporary files."""
    for f in temp_files:
        try:
            if f and os.path.exists(f):
                os.remove(f)
        except Exception:
            pass


# ─── Main ─────────────────────────────────────────────────

if __name__ == '__main__':
    # Ensure output folder exists
    config = load_config()
    Path(config['output_folder']).mkdir(parents=True, exist_ok=True)

    # Open browser after a short delay
    def open_browser():
        time.sleep(1.5)
        webbrowser.open('http://localhost:4300')

    threading.Thread(target=open_browser, daemon=True).start()

    print('\n  Soundwaver - Audio Transcription')
    print('  http://localhost:4300')
    print('  Ctrl+C to stop\n')

    app.run(host='127.0.0.1', port=4300, debug=False)
