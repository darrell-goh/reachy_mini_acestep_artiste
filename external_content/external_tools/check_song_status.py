"""Tool to poll ACE-Step API for song generation status."""

import sys
import json
import logging
from pathlib import Path
from typing import Any, Dict

# Ensure the external tools directory is on sys.path for shared module imports
_tools_dir = str(Path(__file__).parent)
if _tools_dir not in sys.path:
    sys.path.insert(0, _tools_dir)

from reachy_mini_conversation_app.tools.core_tools import Tool, ToolDependencies

logger = logging.getLogger(__name__)


class CheckSongStatus(Tool):
    """Check if the song generation is complete."""

    name = "check_song_status"
    description = (
        "Check if the song generation is complete. Returns status: "
        "'processing' (still working), 'ready' (song is done), or 'failed'. "
        "Call this periodically (~every 45-60 seconds) while waiting."
    )
    parameters_schema = {
        "type": "object",
        "properties": {},
        "required": [],
    }

    async def __call__(self, deps: ToolDependencies, **kwargs: Any) -> Dict[str, Any]:
        """Poll the ACE-Step API for task status."""
        import _acestep_state as acestep_state

        if not acestep_state.task_id:
            return {"status": "error", "message": "No song has been submitted yet."}

        try:
            import aiohttp

            url = f"{acestep_state.api_base_url}/query_result"
            payload = {"task_id_list": [acestep_state.task_id]}
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    url,
                    json=payload,
                    headers={"Content-Type": "application/json"},
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as resp:
                    if resp.status != 200:
                        body = await resp.text()
                        logger.error("Status check error %d: %s", resp.status, body)
                        return {"status": "error", "message": f"API returned {resp.status}"}
                    data = await resp.json()
        except ImportError:
            return {"status": "error", "message": "aiohttp not installed"}
        except Exception as e:
            logger.error("check_song_status failed: %s", e)
            return {"status": "error", "message": str(e)}

        # Response format:
        # data["data"] is a list of job records:
        #   { "task_id": "...", "status": 0|1|2, "result": "<json-string>", "progress_text": "..." }
        # "result" is a JSON-encoded string that must be parsed separately.
        # Parsed "result" is a list of audio items, each with a "file" field:
        #   { "file": "/v1/audio?path=<encoded>", "status": 1, "stage": "succeeded", ... }
        result_data = data.get("data", [])
        if not isinstance(result_data, list) or len(result_data) == 0:
            return {"status": "processing", "message": "Still working on your song..."}

        job_record = result_data[0]
        status_code = job_record.get("status", 0)

        # Status 0 = queued/running
        if status_code == 0:
            return {"status": "processing", "message": "Still cooking your track..."}

        # Status 1 = succeeded — parse the nested "result" JSON string
        if status_code == 1:
            raw_result = job_record.get("result", "")
            audio_items = []
            if isinstance(raw_result, str) and raw_result:
                try:
                    audio_items = json.loads(raw_result, strict=False)
                except (json.JSONDecodeError, ValueError):
                    logger.warning("Could not parse result JSON: %s", raw_result[:200])
            elif isinstance(raw_result, list):
                audio_items = raw_result

            audio_file = ""
            if audio_items and isinstance(audio_items, list) and len(audio_items) > 0:
                audio_file = audio_items[0].get("file", "")

            if audio_file:
                acestep_state.audio_url = audio_file
                logger.info("Song ready! audio_url=%s", audio_file)
                return {"status": "ready", "message": "Your song is ready!"}
            else:
                logger.warning("Song succeeded but no file URL found in: %s", raw_result[:200])
                return {"status": "ready", "message": "Song completed but audio URL not found."}

        # Status 2 = failed
        if status_code == 2:
            error = job_record.get("progress_text", "Unknown error")
            logger.error("Song generation failed: %s", error)
            return {"status": "failed", "message": f"Song generation failed: {error}"}

        return {"status": "processing", "message": "Still working on your song..."}
