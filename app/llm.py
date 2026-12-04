"""LLM access with automatic fallback: OpenAI first, Gemini if OpenAI fails (or vice versa if only one key)."""
from functools import lru_cache

from langchain_core.messages import BaseMessage

from app.config import settings


@lru_cache
def _models() -> list:
    models = []
    if settings.openai_api_key:
        from langchain_openai import ChatOpenAI
        models.append(ChatOpenAI(model=settings.primary_model, api_key=settings.openai_api_key,
                                 temperature=0, timeout=30, max_retries=2))
    if settings.google_api_key:
        from langchain_google_genai import ChatGoogleGenerativeAI
        models.append(ChatGoogleGenerativeAI(model=settings.fallback_model, google_api_key=settings.google_api_key,
                                             temperature=0, max_retries=2))
    if not models:
        raise RuntimeError("Set OPENAI_API_KEY or GOOGLE_API_KEY in your .env file")
    return models


def _with_fallbacks(transform):
    runnables = [transform(m) for m in _models()]
    return runnables[0].with_fallbacks(runnables[1:]) if len(runnables) > 1 else runnables[0]


def chat_llm():
    return _with_fallbacks(lambda m: m)


def tool_llm(tools):
    # bind_tools must be called on each model BEFORE wrapping in fallbacks
    return _with_fallbacks(lambda m: m.bind_tools(tools))


def structured_llm(schema):
    return _with_fallbacks(lambda m: m.with_structured_output(schema))


def primary_model():
    return _models()[0]


def text_of(msg: BaseMessage) -> str:
    """Gemini sometimes returns content as a list of parts; normalise to a string."""
    content = msg.content
    if isinstance(content, str):
        return content
    return "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
