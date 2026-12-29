"""The only place that talks to Gemini. Every call is logged with stage, tokens and cost."""
import logging
import time
from dataclasses import dataclass
from datetime import timedelta
from functools import lru_cache
from typing import TypeVar

from google import genai
from google.genai import errors, types
from pydantic import BaseModel
from sqlalchemy import func, select

from . import config
from .db import LLMCall, now, session

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    """The model could not give a usable result."""


class BudgetExceeded(LLMError):
    pass


@dataclass(frozen=True)
class Trace:
    """Says which conversation and question a model call belongs to."""
    conversation_id: str | None = None
    query_id: int | None = None


def cost_of(model: str, input_tokens: int, output_tokens: int) -> float:
    price_in, price_out = config.PRICES.get(model, (0.0, 0.0))
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


def record(trace: Trace, stage: str, model: str, input_tokens: int, output_tokens: int) -> None:
    if model not in config.PRICES:
        log.warning("No price for %s: its cost is logged as 0", model)
    with session() as s:
        s.add(LLMCall(conversation_id=trace.conversation_id, query_id=trace.query_id, stage=stage, model=model,
                      input_tokens=input_tokens, output_tokens=output_tokens,
                      cost_usd=cost_of(model, input_tokens, output_tokens)))


def check_budget() -> None:
    with session() as s:
        spent = s.scalar(select(func.sum(LLMCall.cost_usd)).where(LLMCall.created_at > now() - timedelta(days=1)))
    if (spent or 0) >= config.DAILY_COST_LIMIT_USD:
        raise BudgetExceeded("Daily AI budget reached")


@lru_cache
def client() -> genai.Client:
    if not config.GEMINI_API_KEY:
        raise LLMError("GEMINI_API_KEY is not set")
    return genai.Client(api_key=config.GEMINI_API_KEY, http_options=types.HttpOptions(timeout=45_000))


def _with_retry(call, attempts: int = 3):
    for attempt in range(attempts):
        try:
            return call()
        except errors.APIError as e:
            if e.code not in (429, 500, 503) or attempt == attempts - 1:
                raise LLMError(f"Gemini error {e.code}") from e
            time.sleep(1.5 * 2 ** attempt)
        except LLMError:
            raise
        except Exception as e:  # network failure or timeout
            raise LLMError(f"Gemini request failed: {type(e).__name__}") from e


def generate(trace: Trace, stage: str, model: str, system: str, prompt: str, schema: type[T]) -> T:
    """Ask for JSON that matches `schema` and return it as a validated object."""
    check_budget()
    response = _with_retry(lambda: client().models.generate_content(
        model=model, contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system, response_mime_type="application/json", response_schema=schema,
            thinking_config=types.ThinkingConfig(thinking_level="low"))))
    usage = response.usage_metadata
    if usage:  # thinking tokens are billed as output tokens
        record(trace, stage, model, usage.prompt_token_count or 0,
               (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0))
    try:
        return schema.model_validate_json(response.text or "")
    except ValueError as e:
        raise LLMError(f"Unusable model output at stage {stage}") from e


def embed(trace: Trace, stage: str, texts: list[str], is_query: bool) -> list[list[float]]:
    response = _with_retry(lambda: client().models.embed_content(
        model=config.MODEL_EMBED, contents=texts,
        config=types.EmbedContentConfig(task_type="RETRIEVAL_QUERY" if is_query else "RETRIEVAL_DOCUMENT",
                                        output_dimensionality=768)))
    # The Gemini API does not return a token count for embeddings: about 4 characters per token.
    record(trace, stage, config.MODEL_EMBED, sum(len(t) for t in texts) // 4, 0)
    return [e.values for e in response.embeddings]
