"""Tool to download and play the generated song through the robot speaker."""

import sys
import asyncio
import io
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


def _decode_mp3_bytes_to_float32(mp3_bytes: bytes) -> tuple[int, np.ndarray]:
    """Decode MP3 bytes to float32 PCM. Returns (sample_rate, audio_data)."""
    from pydub import AudioSegment

    audio = AudioSegment.from_mp3(io.BytesIO(mp3_bytes))
    if audio.channels > 1:
        audio = audio.set_channels(1)
    samples = np.array(audio.get_array_of_samples(), dtype=np.float32)
    max_val = float(2 ** (audio.sample_width * 8 - 1))
    samples = samples / max_val
    return audio.frame_rate, samples


class PlaySong(Tool):
    """Play the generated personalised song through the robot's speaker."""

    name = "play_song"
    description = (
        "Play the generated personalised song through the robot's speaker. "
        "Call this after check_song_status returns 'ready'. The song plays "
        "in exclusive mode (pauses other audio)."
    )
    parameters_schema = {
        "type": "object",
        "properties": {},
        "required": [],
    }

    async def __call__(self, deps: ToolDependencies, **kwargs: Any) -> Dict[str, Any]:
        """Download the song from ACE-Step API and play it through the speaker."""
        import _acestep_state as acestep_state

        if deps.audio_mixer is None:
            return {"status": "error", "message": "Audio mixer not available (requires headless mode)."}

        if not acestep_state.audio_url:
            return {"status": "error", "message": "No song ready. Call check_song_status first."}

        # Stop BGM
        acestep_state.bgm_stop_event.set()
        acestep_state.is_playing_song = True
        deps.audio_mixer.stop("bgm")

        # Download audio from ACE-Step API
        logger.info("play_song: downloading from %s", acestep_state.audio_url)
        try:
            import aiohttp

            download_url = f"{acestep_state.api_base_url}{acestep_state.audio_url}"
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    download_url,
                    timeout=aiohttp.ClientTimeout(total=60),
                ) as resp:
                    if resp.status != 200:
                        body = await resp.text()
                        logger.error("Download failed %d: %s", resp.status, body)
                        return {"status": "error", "message": f"Download failed: {resp.status}"}
                    mp3_bytes = await resp.read()
        except ImportError:
            return {"status": "error", "message": "aiohttp not installed"}
        except Exception as e:
            logger.error("Song download failed: %s", e)
            return {"status": "error", "message": f"Download failed: {e}"}

        logger.info("play_song: downloaded %d bytes", len(mp3_bytes))

        # Decode MP3
        try:
            src_rate, audio_data = await asyncio.to_thread(
                _decode_mp3_bytes_to_float32, mp3_bytes
            )
        except Exception as e:
            logger.error("Failed to decode song: %s", e)
            return {"status": "error", "message": f"Failed to decode audio: {e}"}

        # Resample to robot output rate
        output_rate = deps.reachy_mini.media.get_output_audio_samplerate()
        if src_rate != output_rate:
            new_len = int(len(audio_data) * output_rate / src_rate)
            audio_data = resample(audio_data, new_len).astype(np.float32)

        duration_s = len(audio_data) / output_rate
        logger.info("play_song: playing %.1fs of audio at %dHz", duration_s, output_rate)

        # Set exclusive mode so the song gets the full speaker
        deps.audio_mixer.set_exclusive("song")

        # Push audio in chunks (non-blocking background task)
        chunk_size = 4096

        async def _play_song_loop() -> None:
            offset = 0
            while offset < len(audio_data):
                chunk = audio_data[offset : offset + chunk_size]
                deps.audio_mixer.push("song", chunk)
                offset += chunk_size
                await asyncio.sleep(chunk_size / output_rate * 0.9)

            # Song finished — clear exclusive mode
            deps.audio_mixer.clear_exclusive()
            acestep_state.is_playing_song = False
            logger.info("play_song: playback complete")

        asyncio.ensure_future(_play_song_loop())

        return {
            "status": "playing",
            "duration_seconds": round(duration_s, 1),
            "message": f"Now playing your personalised song! ({round(duration_s)}s)",
        }
