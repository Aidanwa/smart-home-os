from abc import ABC, abstractmethod
from typing import List, Dict, Any, Optional, AsyncGenerator

class BaseLLMProvider(ABC):
    """
    The abstract interface for all language model integrations using streaming.
    """
    
    @abstractmethod
    async def generate_stream(
        self, 
        messages: List[Dict[str, Any]], 
        tools: Optional[List[Dict[str, Any]]] = None,
        web_search: bool = False,
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """
        Streams the response from the LLM.
        
        Yields:
            Dicts representing either text chunks or completed tool calls:
            - {"type": "text_chunk", "content": "..."}
            - {"type": "web_search", "call_id": "...", "arguments": "{...}", "status": "pending"|"completed", "ok": bool}
              (the provider runs the search itself; this only reports it)
            - {"type": "tool_calls", "response_id": "...", "message": [...], "replay": [...] or None}
              (replay: what to send back instead of message for the rest of this request)
            - {"type": "done", "response_id": "..."}
        """
        pass