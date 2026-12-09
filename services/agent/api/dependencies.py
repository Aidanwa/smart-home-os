# services/agent/api/dependencies.py
import os
from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.orchestrator import SmartHomeOrchestrator
from tools.spotify_service import SpotifyService
from tools.gateway_api import GatewayClient
from tools.routines_api import RoutineTools
from tools.health_api import HealthTools
from tools.calendar_api import CalendarTools
from tools.todo_api import TodoTools
from core.memory import MemoryManager
from tools.weather_service import WeatherService
from shared.database.core import get_db
from core.provider_factory import build_llm_provider
from faster_whisper import WhisperModel
import logging

logger = logging.getLogger(__name__)

# Configuration from environment variables
GATEWAY_URL = os.getenv("GATEWAY_URL", "http://gateway:8000")

# Singleton instances
# These services do not hold user-specific state, so they are perfectly safe to keep as globals
gateway_client = GatewayClient(base_url=GATEWAY_URL)
memory_manager = MemoryManager()
weather_service = WeatherService()
spotify_service = SpotifyService()
routine_tools = RoutineTools(gateway_client)
health_tools = HealthTools(gateway_client)
calendar_tools = CalendarTools(gateway_client)
todo_tools = TodoTools(gateway_client)

# Voice Services
try:
    # use compute_type="int8" for CPU efficiency on Raspberry Pi
    stt_model = WhisperModel("tiny.en", device="cpu", compute_type="int8")
    logger.info("Local Whisper STT model loaded.")
except ImportError:
    stt_model = None
    logger.warning("faster_whisper not installed. Voice input will fail.")

# Base Persona
SYSTEM_PROMPT = """
You are the AI Orchestrator for {homename}.
Your job is to assist the user by manipulating the smart devices.
Be very concise, responses will be read aloud and should be natural but efficient.
Keep responses short and to the point, as they will be read aloud.

Current Home State:
{homestate}

Current Spotify Information:
{spotifyinfo}

Current Time and Date:
{timeinfo}

Current Weather Information:
{weatherinfo}

User Information:
{userprofile}

Rules:
1. Only control devices you see in the Home State.
2. If asked to turn on a light, use the `set_device_state` tool with the devices friendly name.
3. Be concise and conversational. Do not list device IDs to the user. Keep interactions short and natural.
4. If the user requests specific music, search for exact matches before playing with a general query.
5. For schedules and automations ("every night at 11", "when the door opens"), use the rt_* routine tools.
"""

TOOL_REGISTRY = {
    # zigbee
    "set_device_state": gateway_client.set_device_state,

    # memory
    "update_memory": memory_manager.update_user_memory,

    #weather
    "get_weather": weather_service.get_weather,

    #spotify
    "spot_play": spotify_service.spotify_play,
    "spot_ctrl": spotify_service.spotify_controller,
    "spot_info": spotify_service.spotify_get_advanced_info,
    "spot_search": spotify_service.spotify_search,
    "spot_queue": spotify_service.spotify_queue_track,
    "spot_search_playlist": spotify_service.spotify_search_playlist,

    #routines
    "rt_format": routine_tools.rt_format,
    "rt_list": routine_tools.rt_list,
    "rt_save": routine_tools.rt_save,
    "rt_enable": routine_tools.rt_enable,
    "rt_run": routine_tools.rt_run,
    "rt_delete": routine_tools.rt_delete,

    # health (offered only if the user turned on health access; see tools/health_api.py)
    "health_get": health_tools.health_get,
    "health_log": health_tools.health_log,
    "health_workout": health_tools.health_workout,
    "health_exercise": health_tools.health_exercise,
    "health_exercise_save": health_tools.health_exercise_save,

    # calendar (offered only if the user turned on calendar access; see tools/calendar_api.py)
    "cal_list": calendar_tools.cal_list,
    "cal_add": calendar_tools.cal_add,
    "cal_update": calendar_tools.cal_update,
    "cal_delete": calendar_tools.cal_delete,
    "cal_birthday": calendar_tools.cal_birthday,

    # to-do list (offered only if the user turned on to-do access; see tools/todo_api.py)
    "todo_list": todo_tools.todo_list,
    "todo_add": todo_tools.todo_add,
    "todo_done": todo_tools.todo_done,
    "todo_update": todo_tools.todo_update,
}

# Routine runs ("ask the agent" actions) must not edit routines (a routine could rewrite itself)
# or the user's long-term memory.
# They mustn't record health data either (nobody said it happened); health_get stays, for recaps.
# The calendar and to-do list are read-only there too (cal_list and todo_list stay, for briefings).
ROUTINE_RUN_EXCLUDED_TOOLS = frozenset({"update_memory", "rt_save", "rt_enable", "rt_run", "rt_delete", "rt_format", "rt_list",
                                        "health_log", "health_workout", "health_exercise_save",
                                        "cal_add", "cal_update", "cal_delete", "cal_birthday",
                                        "todo_add", "todo_done", "todo_update"})
ROUTINE_RUN_NOTE = (
    "\n\nYou are running unattended as part of the routine '{routine}'. Nobody is reading or listening "
    "and nobody can answer questions: act on the instruction with the tools, or say briefly why you didn't."
)
# For POST /chat with voice=true (an iPhone Shortcut, read out by Siri).
VOICE_REPLY_NOTE = (
    "\n\nThis message was spoken to Siri and your reply will be read aloud. Answer in one or two short, "
    "plain sentences: no markdown, lists, emoji or links. Say temperatures and times the way a person would. "
    "If you need to ask something, ask one short question; the user can reply by asking again."
)
# Used instead when the routine sends the reply to the user's phone.
ROUTINE_RUN_NOTIFY_NOTE = (
    "\n\nYou are running unattended as part of the routine '{routine}'. Nobody can answer questions: act on "
    "the instruction with the tools. Your final reply is sent to the user's phone as a push notification, so "
    "write it for them: plain text, no markdown or lists, ideally under 250 characters."
)

async def get_orchestrator(db: AsyncSession = Depends(get_db)):
    """
    FastAPI Dependency returning a factory function.
    This safely delays building the Orchestrator until the route has validated the user's cookie.
    """
    async def build(user_id: str) -> SmartHomeOrchestrator:
        # Dynamically build the LLM provider for this specific user session
        llm_provider = await build_llm_provider(user_id, db)
        
        return SmartHomeOrchestrator(
            llm_provider=llm_provider,
            gateway_client=gateway_client,
            memory_manager=memory_manager,
            weather_service=weather_service,
            spotify_service=spotify_service,
            system_prompt_tmpl=SYSTEM_PROMPT,
            tool_map=TOOL_REGISTRY,
            allow_web_search=True,
        )
    return build