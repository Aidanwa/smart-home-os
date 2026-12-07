# services/agent/core/provider_factory.py
""" This file serves the correct construction of LLM provider instances based on user-specific settings stored in the database.
It abstracts away the logic of determining which provider to use and how to fetch the necessary API keys"""
import os
import logging
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from shared.database.core import AsyncSessionLocal
from shared.database.models import CalendarProfile, HealthProfile, UserPreference, UserSecret
from providers.openai import OpenAIProvider
from providers.base import BaseLLMProvider
from shared.security import decrypt_secret

logger = logging.getLogger(__name__)

async def web_search_enabled(user_id: str) -> bool:
    """Has this user turned on web search (Settings → Agent)? Off by default."""
    try:
        async with AsyncSessionLocal() as session:
            settings = await session.scalar(
                select(UserPreference.agent_settings).where(UserPreference.user_id == uuid.UUID(user_id)))
        return (settings or {}).get("web_search") is True
    except Exception as e:
        logger.warning(f"Couldn't read the web search setting: {e}")
        return False


async def health_access(user_id: str) -> bool:
    """Whether this user lets the assistant use their health numbers (Settings → Agent), and only
    while health is on for them (Settings → Account). Off by default. The gateway enforces the same;
    the journal and photos are never available to the assistant."""
    try:
        async with AsyncSessionLocal() as session:
            uid = uuid.UUID(user_id)
            settings = await session.scalar(
                select(UserPreference.agent_settings).where(UserPreference.user_id == uid)) or {}
            on = await session.scalar(select(HealthProfile.enabled).where(HealthProfile.user_id == uid))
        return on is True and settings.get("health_access") is True
    except Exception as e:
        logger.warning(f"Couldn't read the health access setting: {e}")
        return False


async def calendar_access(user_id: str) -> bool:
    """Whether this user lets the assistant use their calendar (Settings → Agent), and only while
    calendar is on for them (Settings → Connections). Off by default. The gateway enforces the same."""
    try:
        async with AsyncSessionLocal() as session:
            uid = uuid.UUID(user_id)
            settings = await session.scalar(
                select(UserPreference.agent_settings).where(UserPreference.user_id == uid)) or {}
            on = await session.scalar(select(CalendarProfile.enabled).where(CalendarProfile.user_id == uid))
        return on is True and settings.get("calendar_access") is True
    except Exception as e:
        logger.warning(f"Couldn't read the calendar access setting: {e}")
        return False


async def todo_access(user_id: str) -> bool:
    """Whether this user has the to-do list on (Settings → Account) and lets the assistant use it
    (Settings → Agent). Both off by default. The gateway enforces the same."""
    try:
        async with AsyncSessionLocal() as session:
            row = (await session.execute(
                select(UserPreference.agent_settings, UserPreference.ui_settings)
                .where(UserPreference.user_id == uuid.UUID(user_id)))).first()
        if row is None:
            return False
        agent, ui = row[0] or {}, row[1] or {}
        return agent.get("todo_access") is True and ui.get("todo_enabled") is True
    except Exception as e:
        logger.warning(f"Couldn't read the to-do access setting: {e}")
        return False


async def build_llm_provider(user_id: str, db: AsyncSession) -> BaseLLMProvider:
    """
    Dynamically builds the correct LLM provider based on the user's database settings.
    """
    # 1. Fetch User Preferences
    pref_result = await db.execute(select(UserPreference).where(UserPreference.user_id == user_id))
    prefs = pref_result.scalar_one_or_none()
    
    # Defaults
    provider_name = "openai"
    model_name = "gpt-5-mini"
    use_system_key = True
    
    if prefs and prefs.agent_settings:
        agent_settings = prefs.agent_settings
        provider_name = agent_settings.get("provider", provider_name)
        model_name = agent_settings.get("model", model_name)
        use_system_key = agent_settings.get("use_system_api_key", use_system_key)
        
    api_key = None
    
    # 2. Fetch User Secret if not using system key
    if not use_system_key:
        secret_result = await db.execute(
            select(UserSecret).where(
                UserSecret.user_id == user_id, 
                UserSecret.provider == provider_name
            )
        )
        secret = secret_result.scalar_one_or_none()
        if secret:
            api_key = decrypt_secret(secret.encrypted_credentials)
            
    # 3. Fallback to System Key
    if not api_key and use_system_key:
        if provider_name == "openai":
            api_key = os.getenv("OPENAI_API_KEY")
        # Add elif blocks for other providers' system keys here as you expand
        
    if not api_key:
        logger.warning(f"No API key found for user {user_id} using provider {provider_name}.")
        raise ValueError(f"Missing API key for {provider_name}. Please update your settings.")
        
    # 4. Initialize Provider
    if provider_name == "openai":
        return OpenAIProvider(api_key=api_key, model=model_name)
    elif provider_name == "anthropic":
        # return AnthropicProvider(api_key=api_key, model=model_name)
        pass
    elif provider_name == "ollama":
        # return OllamaProvider(model=model_name)
        pass
        
    # Default fallback
    return OpenAIProvider(api_key=api_key, model=model_name)