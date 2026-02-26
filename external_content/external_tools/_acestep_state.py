"""Shared state for ACE-Step tools (generate, poll, play)."""

import os
import asyncio

# Task tracking
task_id: str | None = None
audio_url: str | None = None

# API configuration
api_base_url: str = os.environ.get("ACESTEP_API_URL", "http://localhost:8001")

# BGM control
bgm_stop_event: asyncio.Event = asyncio.Event()
is_playing_song: bool = False

# Robot output sample rate (set at runtime by play tools)
output_sample_rate: int | None = None
