import json
import logging
import os
import re
from typing import List, Dict, Any, Optional, AsyncGenerator
from httpcore import stream
from openai import AsyncOpenAI

from .base import BaseLLMProvider

logger = logging.getLogger(__name__)

# Built-in tool calls (searches and opened pages) allowed in one response.
MAX_WEB_CALLS = 5


def _web_call_args(item: Any) -> str:
    """What a web_search_call did, as JSON for the chat's tool chip."""
    action = getattr(item, "action", None)
    kind = getattr(action, "type", None)
    if kind == "search":
        queries = getattr(action, "queries", None) or [getattr(action, "query", None)]
        return json.dumps({"action": kind, "queries": [q for q in queries if q]})
    if kind:
        return json.dumps({"action": kind, "url": getattr(action, "url", None)})
    return "{}"


def _missing_sources(item: Any) -> str:
    """A Markdown list of a message's cited pages that its text doesn't already link to. OpenAI
    requires clickable sources, and the model doesn't always write the links itself."""
    text, cited = "", {}
    for part in getattr(item, "content", None) or []:
        text += getattr(part, "text", None) or ""
        for a in getattr(part, "annotations", None) or []:
            if getattr(a, "type", None) == "url_citation" and a.url.startswith(("https://", "http://")):
                cited.setdefault(a.url, a.title or "")
    links = []
    for url, title in cited.items():
        if url not in text:
            label = re.sub(r"[\[\]\\\s]+", " ", title).strip() or "Source"
            safe_url = re.sub(r"[<>\s]", "", url)
            links.append(f"[{label}](<{safe_url}>)")
    return "\n\nSources: " + ", ".join(links) if links else ""


class OpenAIProvider(BaseLLMProvider):
    """
    Implementation of the BaseLLMProvider using OpenAI's new Responses API.
    Supports native streaming, stateful storage, and agentic tool usage.
    """
    def __init__(self, api_key: Optional[str], model: str = "gpt-5-mini"):
        clean_api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.client = AsyncOpenAI(api_key=clean_api_key)
        self.model = model

    async def generate_stream(
        self, 
        messages: List[Dict[str, Any]], 
        tools: Optional[List[Dict[str, Any]]] = None,
        web_search: bool = False,
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """
        Streams the response using the Responses API.
        Yields text chunks as they arrive, and finally yields the completed 
        tool calls (if any) so the Orchestrator can execute them.
        """
        logger.debug(f"Calling Responses API ({self.model}) with streaming.")

        # Separate Instructions (System Prompt) from Input
        instructions = ""
        inputs = []
        for msg in messages:
            if msg.get("role") == "system":
                instructions = msg.get("content", "")
            else:
                sanitized_msg = dict(msg)
                if sanitized_msg.get("role") == "assistant" and sanitized_msg.get("content") is None:
                    sanitized_msg["content"] = ""
                    
                inputs.append(sanitized_msg)

        # Format Tools for the Responses API
        formatted_tools = []
        if tools:
            for tool in tools:
                formatted_tools.append({
                    "type": "function",
                    "name": tool.get("name"),
                    "description": tool.get("description", ""),
                    "parameters": tool.get("parameters", {}),
                })

        if web_search:
            formatted_tools.append({"type": "web_search", "search_context_size": "low"})

        # Build the payload
        kwargs = {
            "model": self.model,
            "instructions": instructions,
            "input": inputs,
            "store": False,
            "stream": True,
        }

        if formatted_tools:
            kwargs["tools"] = formatted_tools
        if web_search:
            kwargs["max_tool_calls"] = MAX_WEB_CALLS  # built-in tools only, not our functions
            # Needed to send a search back to the model with store=False (see replay below)
            kwargs["include"] = ["reasoning.encrypted_content"]

        logger.debug(f"Initiating streaming response with model {self.model}.")
        try:
            # Execute the stream
            stream = await self.client.responses.create(**kwargs)
            
            # We need to accumulate tool calls because they stream in chunks
            accumulated_tool_calls = {}
            final_response_id = None
            output_items = []
            searched = False

            async for chunk in stream:
                # 1. Grab the response ID (It arrives on the initial 'response.created' event)
                if chunk.type == "response.created" and hasattr(chunk, 'response'):
                    final_response_id = chunk.response.id

                # 2. Handle Text streaming
                if chunk.type == "response.output_text.delta":
                    yield {
                        "type": "text_chunk", 
                        # Note: The Responses API puts the string directly on chunk.delta
                        "content": chunk.delta 
                    }
                
                # 3. Handle Tool Calls
                elif chunk.type == "response.output_item.added":
                    if hasattr(chunk, 'item') and chunk.item.type == "function_call":
                        tc_id = chunk.item.id
                        accumulated_tool_calls[tc_id] = {
                            "type": "function_call",
                            "status": "completed",
                            "id": tc_id,
                            "call_id": tc_id,
                            "name": chunk.item.name,
                            "arguments": ""
                        }
                    elif hasattr(chunk, 'item') and chunk.item.type == "web_search_call":
                        searched = True
                        yield {"type": "web_search", "call_id": chunk.item.id, "arguments": "{}", "status": "pending"}

                elif chunk.type == "response.output_item.done":
                    output_items.append(chunk.item)
                    if chunk.item.type == "web_search_call":
                        yield {
                            "type": "web_search", "call_id": chunk.item.id, "arguments": _web_call_args(chunk.item),
                            "status": "completed", "ok": chunk.item.status != "failed",
                        }
                    elif chunk.item.type == "message":
                        sources = _missing_sources(chunk.item)
                        if sources:
                            yield {"type": "text_chunk", "content": sources}

                elif chunk.type == "response.function_call_arguments.delta":
                    tc_id = chunk.item_id
                    if tc_id in accumulated_tool_calls:
                        accumulated_tool_calls[tc_id]["arguments"] += chunk.delta

            # Once the stream ends, yield the final tool calls if any exist
            if accumulated_tool_calls:
                # After a search, send back everything the model produced, in order, so it still has
                # the results once our tools have run. Our calls keep the IDs their outputs use.
                replay = None
                if searched:
                    replay = [
                        accumulated_tool_calls.get(item.id) or item.model_dump(mode="json", exclude_none=True)
                        for item in output_items
                    ]
                yield {
                    "type": "tool_calls",
                    "response_id": final_response_id,
                    "message": list(accumulated_tool_calls.values()),
                    "replay": replay,
                }
            else:
                # If no tools were called, signal completion
                yield {
                    "type": "done",
                    "response_id": final_response_id
                }

        except Exception as e:
            logger.error(f"Responses API Stream Error: {str(e)}")
            yield {
                "type": "error",
                "content": f"Connection error: {str(e)}"
            }