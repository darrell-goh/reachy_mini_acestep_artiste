"""Tool to submit a song generation request to the ACE-Step API."""

import sys
import logging
from pathlib import Path
from typing import Any, Dict

# Ensure the external tools directory is on sys.path for shared module imports
_tools_dir = str(Path(__file__).parent)
if _tools_dir not in sys.path:
    sys.path.insert(0, _tools_dir)

from reachy_mini_conversation_app.tools.core_tools import Tool, ToolDependencies

logger = logging.getLogger(__name__)


class GenerateSong(Tool):
    """Submit a personalised song generation request to ACE-Step."""

    name = "generate_song"
    description = (
        "Generate a personalised song based on the user's vibe check answers. "
        "Call this ONCE after completing the survey with a synthesised caption, "
        "lyrics, and BPM."
    )
    parameters_schema = {
        "type": "object",
        "properties": {
            "caption": {
                "type": "string",
                "description": (
                    "Music style description synthesised from the survey. Include genre, "
                    "mood, instruments, vocal type, and energy level. Example: "
                    "'Uplifting indie pop, acoustic guitar and synth pads, warm and dreamy, "
                    "female vocal, building energy'"
                ),
            },
            "lyrics": {
                "type": "string",
                "description": (
                    "Song lyrics with structure tags like [Verse], [Chorus], [Bridge], "
                    "[Outro], [Instrumental]. Personalised to the user's survey answers."
                ),
            },
            "bpm": {
                "type": "integer",
                "description": (
                    "Tempo in BPM. 60-80 for chill, 90-110 for moderate, "
                    "120-140 for energetic, 140+ for high energy."
                ),
            },
            "mood": {
                "type": "string",
                "description": "One-word mood summary from the survey (e.g. 'dreamy', 'energetic', 'melancholic').",
            },
        },
        "required": ["caption", "lyrics", "bpm", "mood"],
    }

    async def __call__(self, deps: ToolDependencies, **kwargs: Any) -> Dict[str, Any]:
        """Submit the generation request to ACE-Step API."""
        import _acestep_state as acestep_state

        caption = kwargs.get("caption", "")
        lyrics = kwargs.get("lyrics", "")
        bpm = kwargs.get("bpm", 120)
        mood = kwargs.get("mood", "energetic")

        logger.info("generate_song: caption=%s bpm=%d mood=%s", caption[:80], bpm, mood)

        payload = {
            "prompt": caption,
            "lyrics": lyrics,
            "bpm": bpm,
            "audio_duration": 90,
            "vocal_language": "en",
            "thinking": True,
            "audio_format": "mp3",
        }

        try:
            import aiohttp

            url = f"{acestep_state.api_base_url}/release_task"
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    url,
                    json=payload,
                    headers={"Content-Type": "application/json"},
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    if resp.status != 200:
                        body = await resp.text()
                        logger.error("ACE-Step API error %d: %s", resp.status, body)
                        return {"status": "error", "message": f"API returned {resp.status}"}
                    data = await resp.json()
        except ImportError:
            return {"status": "error", "message": "aiohttp not installed. Run: pip install aiohttp"}
        except Exception as e:
            logger.error("generate_song failed: %s", e)
            return {"status": "error", "message": str(e)}

        # Extract task_id from response
        result_data = data.get("data", data)
        task_id = result_data.get("task_id")
        if not task_id:
            logger.error("No task_id in response: %s", data)
            return {"status": "error", "message": "No task_id returned from API"}

        acestep_state.task_id = task_id
        acestep_state.audio_url = None
        acestep_state.bgm_stop_event.clear()
        acestep_state.is_playing_song = False

        logger.info("Song generation submitted: task_id=%s", task_id)
        return {
            "status": "submitted",
            "task_id": task_id,
            "message": f"Your {mood} song is being created! This takes about 5 minutes.",
        }
