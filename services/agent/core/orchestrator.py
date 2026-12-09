import asyncio
import logging
import json
from typing import Callable, List, Dict, Any, AsyncGenerator, Tuple
from core.memory import MemoryManager
from core.provider_factory import calendar_access, health_access, todo_access, web_search_enabled
from tools.weather_service import WeatherService
from tools.gateway_api import GatewayClient
from tools.spotify_service import SpotifyService
from providers.base import BaseLLMProvider
from datetime import datetime, timedelta
from tools.schema import get_agent_tools
from zoneinfo import ZoneInfo
from shared.database.core import get_db
from sqlalchemy.future import select
from shared.database.models import Home


def tool_outcome(output: str) -> tuple[bool, str | None]:
    """Did a tool call work? Tools report failure as {"error": ...} or {"status": "error"|"partial_success", "message": ...}."""
    try:
        data = json.loads(output)
    except Exception:
        return True, None
    if not isinstance(data, dict):
        return True, None
    if data.get("error"):
        return False, str(data["error"])
    if data.get("status") in ("error", "partial_success"):
        return False, str(data.get("message") or data.get("status"))
    return True, None


STOPPED_OUTPUT = json.dumps({"error": "Stopped by the user before this finished; it may or may not have taken effect."})

logger = logging.getLogger(__name__)

# Tools whose calls change Spotify playback, so the cached "now playing" context must be refetched.
SPOTIFY_STATE_TOOLS = {"spot_play", "spot_ctrl", "spot_queue"}

WEB_SEARCH_NOTE = (
    "\n\nWeb search is on. Use it for current or outside information, not for this home's devices, weather or "
    "music. Cite web information with inline Markdown links. Never put names, street addresses, coordinates "
    "or who's home in a search."
)

# Never offered to a request made with an API token (for_token): they read health, calendar or to-do
# data back. Such a request can still add an event, a birthday or a to-do. Today's events and frog
# stay out of its prompt.
TOKEN_HIDDEN_TOOLS = frozenset({"health_get", "health_exercise", "health_exercise_save", "cal_list", "cal_update", "cal_delete",
                                "todo_list", "todo_done", "todo_update"})


class SmartHomeOrchestrator:
    def __init__(
        self,
        llm_provider: BaseLLMProvider,
        gateway_client: GatewayClient,
        weather_service: WeatherService,
        memory_manager: MemoryManager,
        spotify_service: SpotifyService,
        system_prompt_tmpl: str,
        tool_map: Dict[str, Callable],
        ephemeral: bool = False,
        prompt_suffix: str = "",
        excluded_tools: frozenset = frozenset(),
        allow_web_search: bool = False,
    ):
        # allow_web_search: offer it if the user has turned it on (chat, not routine runs).
        # ephemeral: don't read or write the user's chat history (routine runs).
        # prompt_suffix: appended to the system prompt. excluded_tools: never offered or run.
        self.llm = llm_provider
        self.gateway = gateway_client
        self.memory = memory_manager
        self.weather = weather_service
        self.spotify = spotify_service
        self.system_prompt_tmpl = system_prompt_tmpl
        self.tools_schema = []
        self._has_spotify, self._health, self._calendar, self._todo = False, False, False, False  # what tools_schema was built for
        self.tool_map = {k: v for k, v in tool_map.items() if k not in excluded_tools}
        self.excluded_tools = excluded_tools
        self.ephemeral = ephemeral
        self.prompt_suffix = prompt_suffix
        self.max_iterations = 5
        self.allow_web_search = allow_web_search
        self.web_search = False  # set for each request from the user's setting
        self.via_token = False   # see for_token()

        # --- System-Level Caches ---
        self._system_weather_cache: str | None = None
        self._weather_last_fetched: datetime | None = None
        self._weather_cache_ttl = timedelta(hours=1)

    async def _build_system_prompt(
        self,
        user_id: str,
        cached_weather: str | None = None,
        cached_spotify: str | None = None
    ) -> Tuple[str, str, str]:

        home_context = await self.gateway.get_filtered_context(user_id)

        # 1. Fetch Home Profile for Timezone and Nickname
        tz_name = "UTC"

        # Fast local DB fetch
        async for session in get_db():
            home = await session.scalar(select(Home).limit(1))
            if home:
                home_nickname = home.nickname
                tz_name = home.timezone
            else:
                home_nickname = "User has not configured their home profile. They can do this in Settings → Home Settings."
            break

        # 2. Calculate accurate local time based on Home timezone
        try:
            now = datetime.now(ZoneInfo(tz_name))
        except Exception as e:
            logger.warning(f"Invalid timezone '{tz_name}', falling back to system local: {e}")
            now = datetime.now().astimezone()

        if cached_weather is None:
            if (self._system_weather_cache is None or
                self._weather_last_fetched is None or
                (now - self._weather_last_fetched) > self._weather_cache_ttl):

                weather_response = await self.weather.get_weather(
                    user_id=user_id, type="hourly", time="now", loc="home"
                )
                if weather_response.get("status") == "success":
                    self._system_weather_cache = weather_response["data"]
                else:
                    self._system_weather_cache = "Current weather unavailable."
                self._weather_last_fetched = now
            current_weather = self._system_weather_cache
        else:
            current_weather = cached_weather

        # Inject user_id to read specific user relational tokens
        if cached_spotify is None:
            current_spotify = await self.spotify.get_spotify_context(user_id=user_id)
            logger.debug(f"Fetched vault-resolved Spotify context for user: {user_id}")
        else:
            current_spotify = cached_spotify

        facts = await self.memory.get_user_memory_facts(user_id) or []

        if facts:
            memory_context = ""
            for idx, fact in enumerate(facts):
                memory_context += f"[{idx}] {fact}\n"
        else:
            memory_context = "No long-term memories recorded yet."
        time_str = now.strftime('%A, %B %d, %Y at %I:%M %p %Z')
        # Today's events, for people who let the assistant use their calendar (not for API-token chats).
        if "cal_list" not in self.excluded_tools and await calendar_access(user_id):
            today = await self.gateway.calendar_today(user_id)
            if today:
                time_str += "\n" + today
        # Today's frog, for people who let the assistant use their to-do list (not for API-token chats).
        if "todo_list" not in self.excluded_tools and await todo_access(user_id):
            todo_line = await self.gateway.todo_today(user_id)
            if todo_line:
                time_str += "\n" + todo_line

        # Build Instructions
        instructions = self.system_prompt_tmpl.format(
            homename=home_nickname,
            homestate=home_context,
            userprofile=memory_context,
            weatherinfo=current_weather,
            spotifyinfo=current_spotify,
            timeinfo=time_str,
        ) + (WEB_SEARCH_NOTE if self.web_search else "") + self.prompt_suffix

        return instructions, current_weather, current_spotify

    def _tools_for(self, has_spotify: bool, health: bool = False, calendar: bool = False, todo: bool = False) -> list:
        self._has_spotify, self._health, self._calendar, self._todo = has_spotify, health, calendar, todo
        return [t for t in get_agent_tools(has_spotify=has_spotify, health=health, calendar=calendar, todo=todo)
                if t["name"] not in self.excluded_tools]

    def for_token(self):
        """This request came with a personal API token (an iPhone Shortcut, Siri), not the browser:
        it gets its own chat history, so it can't see what was said in the app, and no tool that reads
        health data (it can still log a coffee or a workout, if the person allows the assistant)."""
        self.via_token = True
        self.excluded_tools = frozenset(self.excluded_tools | TOKEN_HIDDEN_TOOLS)
        self.tool_map = {k: v for k, v in self.tool_map.items() if k not in self.excluded_tools}
        self.tools_schema = []
        return self

    def history_key(self, user_id: str) -> str:
        return f"{user_id}:token" if self.via_token else user_id

    def _remember(self, user_id: str, message: dict):
        if not self.ephemeral:
            self.memory.add_message(self.history_key(user_id), message)

    async def initialize_session(self, user_id: str) -> dict:
        """
        Warms up the system-level caches (Weather, Home DB, Tools Schema)
        when the user navigates to the Agent page so the first message is instant.
        """
        logger.debug(f"Initializing agent session and warming caches for user: {user_id}")

        # 1. Calling this will naturally trigger the TTL cache check for weather
        #    and pre-warm the database connection for the Home profile.
        await self._build_system_prompt(
            user_id=user_id,
            cached_weather=None,
            cached_spotify=None
        )

        # 2. Pre-check Spotify credentials so the tools schema is ready instantly
        has_spotify = await self.spotify.check_credentials(user_id)
        self.tools_schema = self._tools_for(has_spotify, await health_access(user_id), await calendar_access(user_id),
                                            await todo_access(user_id))

        return {"status": "success", "message": "Agent caches initialized."}

    async def process_intent_stream(self, user_id: str, user_text: str) -> AsyncGenerator[Dict[str, Any], None]:
        """Runs one request. If the caller cancels it (the user pressed Stop), the history is left
        valid for the next request: every tool call gets an output, and partial text is kept."""
        progress: Dict[str, Any] = {"open_calls": {}, "text": ""}
        try:
            async for chunk in self._process_intent_stream(user_id, user_text, progress):
                yield chunk
        except (asyncio.CancelledError, GeneratorExit):
            self._settle_stopped(user_id, progress)
            raise

    def _settle_stopped(self, user_id: str, progress: Dict[str, Any]):
        # The Responses API rejects a history with a function_call that has no output.
        for call_id in list(progress["open_calls"]):
            self._remember(user_id, {"type": "function_call_output", "call_id": call_id, "output": STOPPED_OUTPUT})
        progress["open_calls"].clear()
        if progress["text"]:
            self._remember(user_id, {"role": "assistant", "content": progress["text"] + " … (stopped)"})
            progress["text"] = ""

    async def _process_intent_stream(self, user_id: str, user_text: str, progress: Dict[str, Any]) -> AsyncGenerator[Dict[str, Any], None]:
        # Read for every message: one orchestrator serves a whole chat connection.
        self.web_search = self.allow_web_search and await web_search_enabled(user_id)

        # 1. First Run: Pass None for caches to force a full fetch of all contexts
        instructions, cached_weather, cached_spotify = await self._build_system_prompt(
            user_id=user_id,
            cached_weather=None,
            cached_spotify=None
        )

        # Conditionally build the tools schema based on the user's ID
        # should already do this in initialize_session onconnect function
        # Health access is read for every message, so turning it off takes effect at once.
        health = await health_access(user_id)
        calendar = await calendar_access(user_id)
        todo = await todo_access(user_id)
        if not self.tools_schema:
            self.tools_schema = self._tools_for(await self.spotify.check_credentials(user_id), health, calendar, todo)
        elif health != self._health or calendar != self._calendar or todo != self._todo:
            self.tools_schema = self._tools_for(self._has_spotify, health, calendar, todo)
        logger.debug(f"Tools schema for user {user_id}: {[tool['name'] for tool in self.tools_schema]}")
        # 2. Retrieve Pruned History
        # "tool_call" items (web searches) are only there for the chat to show.
        history = [] if self.ephemeral else [
            m for m in self.memory.get_history(self.history_key(user_id)) if m.get("type") != "tool_call"]

        # Start message array with System, then History, then the New Query
        current_messages = [{"role": "system", "content": instructions}]
        current_messages.extend(history)

        new_msg = {"role": "user", "content": user_text}
        current_messages.append(new_msg)
        self._remember(user_id, new_msg)

        # The Agentic Loop
        for iteration in range(self.max_iterations):
            logger.debug(f"Streaming Loop {iteration + 1}/{self.max_iterations}")

            stream = self.llm.generate_stream(
                messages=current_messages,
                tools=self.tools_schema,
                web_search=self.web_search,
            )

            accumulated_text = ""
            progress["text"] = ""

            async for chunk in stream:
                if chunk["type"] == "text_chunk":
                    accumulated_text += chunk["content"]
                    progress["text"] = accumulated_text
                    yield chunk

                elif chunk["type"] == "web_search":
                    event = {**chunk, "type": "tool_call", "name": "web_search"}
                    if chunk["status"] == "completed":
                        event["error"] = None if chunk["ok"] else "The web search failed."
                        self._remember(user_id, event)
                    yield event

                elif chunk["type"] == "error":
                    yield {"type": "text_chunk", "content": f"\n[Error: {chunk['content']}]"}
                    return

                elif chunk["type"] == "done":
                    if accumulated_text:
                        assistant_msg = {"role": "assistant", "content": accumulated_text}
                        current_messages.append(assistant_msg)
                        self._remember(user_id, assistant_msg)

                        logger.info(f"SYSTEM PROMPT:\n{current_messages[0]['content']}\n")
                        self.memory.pretty_print_history(self.history_key(user_id))
                    return

                elif chunk["type"] == "tool_calls":
                    tool_calls = chunk.get("message", [])

                    current_messages.extend(chunk.get("replay") or tool_calls)
                    progress["text"] = ""  # text before tool calls isn't kept in history either
                    for msg in tool_calls:
                        self._remember(user_id, msg)
                        if msg.get("call_id"):
                            progress["open_calls"][msg["call_id"]] = msg.get("name")

                        yield {
                            "type": "tool_call",
                            "call_id": msg.get("call_id"),
                            "name": msg.get("name", "Unknown Tool"),
                            "arguments": msg.get("arguments", "{}"),
                            "status": "pending"
                        }

                    # Execute Tools
                    tool_results = await self._execute_tool_calls(user_id, tool_calls)

                    current_messages.extend(tool_results)
                    outcomes = {}
                    for tr in tool_results:
                        self._remember(user_id, tr)
                        progress["open_calls"].pop(tr.get("call_id"), None)
                        outcomes[tr.get("call_id")] = tool_outcome(tr.get("output") or "")
                        # For callers that need outcomes (routine runs); the chat WS ignores this type.
                        yield {"type": "tool_result", "call_id": tr.get("call_id"), "output": tr.get("output")}

                    for msg in tool_calls:
                        ok, error = outcomes.get(msg.get("call_id"), (True, None))
                        yield {
                            "type": "tool_call",
                            "call_id": msg.get("call_id"),
                            "name": msg.get("name", "Unknown Tool"),
                            "arguments": msg.get("arguments", "{}"),
                            "status": "completed",
                            "ok": ok,
                            "error": (error or "")[:300] or None,
                        }

                    # -> THE INVALIDATION ENGINE <-
                    # Check what domains the tools actually interacted with
                    # Only tools that change playback state; spot_info/spot_search* are read-only.
                    touched_spotify = any(call.get("name", "") in SPOTIFY_STATE_TOOLS for call in tool_calls)

                    # Rebuild the prompt.
                    # If Spotify was touched, pass None to force a refetch. Otherwise pass the cache.
                    # Weather is always passed as cache because tools don't change the weather.
                    new_instructions, cached_weather, cached_spotify = await self._build_system_prompt(
                        user_id=user_id,
                        cached_weather=cached_weather,
                        cached_spotify=None if touched_spotify else cached_spotify
                    )

                    # Update the system prompt right before we restart the LLM generation
                    current_messages[0]["content"] = new_instructions

                    break

        yield {"type": "text_chunk", "content": "\n[System: Max reasoning steps reached.]"}


    async def _execute_tool_calls(self, user_id: str, tool_calls: List[Dict]) -> List[Dict]:
        results = []
        for call in tool_calls:
            tool_id = call.get("id")
            tool_name = call.get("name")
            try:
                args = json.loads(call.get("arguments", "{}"))
                tool_method = self.tool_map.get(tool_name)

                if not tool_method:
                    raise AttributeError(f"Tool '{tool_name}' is not registered.")

                result_data = await tool_method(user_id=user_id, **args)

            except Exception as e:
                result_data = {"error": str(e)}

            results.append({
                "type": "function_call_output",
                "call_id": tool_id,
                "output": json.dumps(result_data)
            })

        return results