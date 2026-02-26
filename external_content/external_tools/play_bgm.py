"""Tool to play background music during song generation wait."""

import sys
import asyncio
import logging
from pathlib import Path
from typing import Any, Dict

import numpy as np
from scipy.signal import resample

# Ensure the external tools directory is on sys.path for shared module imports
_tools_dir = str(Path(__file__).parent)
if _tools_dir not in sys.path:
    sys.path.insert(0, _tools_dir)

from reachy_mini_conversation_app.tools.core_tools import Tool, ToolDependencies

logger = logging.getLogger(__name__)

# Directory containing pre-generated BGM tracks
BGM_DIR = Path(__file__).parent / "bgm"

# Map mood keywords to BGM files
BGM_TRACKS = {
    "chill": "bgm_chill.mp3",
    "upbeat": "bgm_upbeat.mp3",
    "dreamy": "bgm_dreamy.mp3",
    "jazzy": "bgm_jazzy.mp3",
}

# Background task reference for cleanup
_bgm_task: asyncio.Task | None = None


def _decode_mp3_to_float32(file_path: Path) -> tuple[int, np.ndarray]:
    """Decode an MP3 file to float32 PCM samples. Returns (sample_rate, audio_data)."""
    try:
        from pydub import AudioSegment

        audio = AudioSegment.from_mp3(str(file_path))
        # Convert to mono
        if audio.channels > 1:
            audio = audio.set_channels(1)
        # Get raw samples as numpy array
        samples = np.array(audio.get_array_of_samples(), dtype=np.float32)
        # Normalize to [-1.0, 1.0]
        max_val = float(2 ** (audio.sample_width * 8 - 1))
        samples = samples / max_val
        return audio.frame_rate, samples
    except ImportError:
        logger.error("pydub not installed. Run: pip install pydub")
        raise


class PlayBgm(Tool):
    """Play gentle background music while waiting for song generation."""

    name = "play_bgm"
    description = (
        "Play soft background music while waiting for the song to generate. "
        "Call this right after generate_song. The music plays at low volume "
        "and automatically ducks when you're speaking."
    )
    parameters_schema = {
        "type": "object",
        "properties": {
            "mood": {
                "type": "string",
                "description": "Mood of background music: 'chill', 'upbeat', 'dreamy', or 'jazzy'.",
            },
        },
        "required": [],
    }

    async def __call__(self, deps: ToolDependencies, **kwargs: Any) -> Dict[str, Any]:
        """Start background music playback via the AudioMixer."""
        global _bgm_task
        import _acestep_state as acestep_state

        if deps.audio_mixer is None:
            return {"status": "error", "message": "Audio mixer not available (requires headless mode)."}

        mood = kwargs.get("mood", "chill")
        track_name = BGM_TRACKS.get(mood)

        # If mood doesn't match, pick first available track
        if not track_name or not (BGM_DIR / track_name).exists():
            available = [f for f in BGM_DIR.glob("*.mp3")] if BGM_DIR.exists() else []
            if not available:
                return {"status": "error", "message": "No BGM tracks found. Add MP3 files to bgm/ directory."}
            track_path = available[0]
            track_name = track_path.name
        else:
            track_path = BGM_DIR / track_name

        logger.info("play_bgm: starting %s", track_name)

        # Reset stop event
        acestep_state.bgm_stop_event.clear()

        # Decode audio
        try:
            src_rate, audio_data = await asyncio.to_thread(_decode_mp3_to_float32, track_path)
        except Exception as e:
            logger.error("Failed to decode BGM: %s", e)
            return {"status": "error", "message": f"Failed to decode BGM: {e}"}

        # Resample to robot output rate
        output_rate = deps.reachy_mini.media.get_output_audio_samplerate()
        if src_rate != output_rate:
            new_len = int(len(audio_data) * output_rate / src_rate)
            audio_data = resample(audio_data, new_len).astype(np.float32)

        # Cancel any existing BGM task
        if _bgm_task is not None and not _bgm_task.done():
            _bgm_task.cancel()

        # Start background playback task
        chunk_size = 4096  # ~0.17s at 24kHz

        async def _play_bgm_loop() -> None:
            """Push BGM chunks to the mixer in a background loop."""
            offset = 0
            while offset < len(audio_data):
                if acestep_state.bgm_stop_event.is_set():
                    logger.info("BGM stopped by event")
                    break
                chunk = audio_data[offset : offset + chunk_size]
                deps.audio_mixer.push("bgm", chunk)
                offset += chunk_size
                # Pace the output to ~real-time (chunk_size / output_rate seconds)
                await asyncio.sleep(chunk_size / output_rate * 0.9)

            # Loop the BGM if it finished and stop event not set
            if not acestep_state.bgm_stop_event.is_set() and offset >= len(audio_data):
                logger.info("BGM looping")
                asyncio.ensure_future(_play_bgm_loop())

        _bgm_task = asyncio.ensure_future(_play_bgm_loop())

        duration_s = len(audio_data) / output_rate
        return {
            "status": "playing",
            "track": track_name,
            "duration_seconds": round(duration_s, 1),
            "message": f"Background music '{mood}' is now playing softly.",
        }
