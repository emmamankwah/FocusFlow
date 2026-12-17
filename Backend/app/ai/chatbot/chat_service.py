import logging
import os
import threading
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI
from openai.types.chat import ChatCompletionMessageParam

from app.ai.prompts import (
    DEFAULT_SYSTEM_PROMPT,
    planner_system_prompt,
    rag_system_prompt,
)

# Backend/.env (parents: chatbot -> ai -> app -> Backend).
load_dotenv(Path(__file__).resolve().parents[3] / ".env")

logger = logging.getLogger(__name__)

TEMPERATURES = {
    "planner": 0.3,
    "rag": 0.2,
    "default": 0.7,
}
MAX_REPLY_TOKENS = 1024

_client_lock = threading.Lock()
_cached_client: OpenAI | None = None
_cached_client_key: tuple[str | None, str | None] | None = None


def normalise_mode(mode: str) -> str:
    return mode if mode in TEMPERATURES else "default"


def build_system_prompt(context: str | None, mode: str = "planner") -> str:
    mode = normalise_mode(mode)
    if mode == "rag" and context:
        return rag_system_prompt(context)
    if mode == "planner" and context:
        return planner_system_prompt(context)
    return DEFAULT_SYSTEM_PROMPT


def get_llm_messages(
    messages,
    context: str | None = None,
    mode: str = "planner",
) -> list[ChatCompletionMessageParam]:
    llm_messages: list[ChatCompletionMessageParam] = [
        {"role": "system", "content": build_system_prompt(context, mode)}
    ]
    for message in messages:
        llm_messages.append({"role": message.role, "content": message.content})
    return llm_messages


def _normalise_base_url(base_url: str | None) -> str | None:
    if not base_url:
        return None
    cleaned = base_url.strip().rstrip("/")
    if not cleaned:
        return None
    lowered = cleaned.lower()
    if "openrouter.ai" in lowered and not lowered.endswith("/v1"):
        if lowered.endswith("/api"):
            cleaned = f"{cleaned}/v1"
        else:
            cleaned = f"{cleaned}/api/v1"
    return cleaned


def get_client() -> OpenAI:
    global _cached_client, _cached_client_key
    api_key = os.environ.get("OPENAI_API_KEY")
    base_url = _normalise_base_url(os.environ.get("OPENAI_BASE_URL"))
    cache_key = (api_key, base_url)
    if _cached_client is not None and _cached_client_key == cache_key:
        return _cached_client

    with _client_lock:
        if _cached_client is not None and _cached_client_key == cache_key:
            return _cached_client
        _cached_client = OpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=60.0,
        )
        _cached_client_key = cache_key
        return _cached_client


def get_reply(messages, context: str | None = None, mode: str = "planner") -> str:
    mode = normalise_mode(mode)
    completion = get_client().chat.completions.create(
        model=os.environ.get("OPENAI_MODEL", "nvidia/nemotron-3-ultra-550b-a55b:free"),
        messages=get_llm_messages(messages, context, mode),
        temperature=TEMPERATURES[mode],
        max_tokens=MAX_REPLY_TOKENS,
    )
    choices = getattr(completion, "choices", None) or []
    if not choices:
        return ""
    msg = choices[0].message
    content = getattr(msg, "content", None)
    # Never fall back to internal model reasoning traces (msg.reasoning), which
    # can leak system prompt instructions to end users.
    return content or ""
