"""How much each person may spend on AI calls (settings.ai_budget_usd, in total, not per month).

Before every call to the model we reserve the most it could cost, and refuse the call if that would go over the
budget. Afterwards the reservation is replaced by the real cost. Reserving first is what keeps several requests at
once from overshooting. The database does the check and the update in one statement.
"""
import contextvars
import json
import logging
import re
import uuid
from decimal import Decimal

from langchain_core.callbacks import AsyncCallbackHandler
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.config import settings
from app.db import SessionLocal
from app.models import AIUsage

log = logging.getLogger(__name__)

# US dollars per million tokens: (input, output). Checked December 2026 on the providers' pricing pages.
PRICES = {"gpt-4o-mini": ("0.15", "0.60"), "gemini-2.5-flash": ("0.30", "2.50")}
UNKNOWN_PRICE = ("10", "50")  # a model that isn't listed counts as expensive, so the budget still holds

# Whose budget the current request uses. Background jobs and scripts have no person, and aren't limited.
current_user: contextvars.ContextVar[uuid.UUID | None] = contextvars.ContextVar("ai_user", default=None)
_web = False


class BudgetExceeded(Exception):
    def __init__(self):
        super().__init__(f"You've used all of your AI credit (${settings.ai_budget_usd:.2f} per person). "
                         "Job search and your application list still work.")


def require_user_for_ai(on: bool = True) -> None:
    """The web app calls this at startup: there, an AI call that can't be charged to anyone is refused."""
    global _web
    _web = on


def cost(model: str, tokens_in: int, tokens_out: int) -> Decimal:
    name = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", model.strip().removeprefix("models/"))
    if name not in PRICES:
        log.warning("no price for model %s: add it to PRICES in app/budget.py", name)
    price_in, price_out = (Decimal(p) for p in PRICES.get(name, UNKNOWN_PRICE))
    return (price_in * tokens_in + price_out * tokens_out) / 1_000_000


async def spent(session, user_id: uuid.UUID) -> Decimal:
    return await session.scalar(select(AIUsage.spent_usd).where(AIUsage.user_id == user_id)) or Decimal(0)


async def reserve(user_id: uuid.UUID, amount: Decimal) -> None:
    async with SessionLocal() as s:
        await s.execute(insert(AIUsage).values(user_id=user_id, spent_usd=0).on_conflict_do_nothing())
        ok = await s.scalar(
            update(AIUsage).where(AIUsage.user_id == user_id,
                                  AIUsage.spent_usd + amount <= Decimal(str(settings.ai_budget_usd)))
            .values(spent_usd=AIUsage.spent_usd + amount).returning(AIUsage.user_id))
        await s.commit()
    if ok is None:
        raise BudgetExceeded


async def settle(user_id: uuid.UUID, reserved: Decimal, actual: Decimal) -> None:
    async with SessionLocal() as s:
        await s.execute(update(AIUsage).where(AIUsage.user_id == user_id)
                        .values(spent_usd=func.greatest(AIUsage.spent_usd - reserved + actual, 0)))
        await s.commit()


class Meter(AsyncCallbackHandler):
    """Attached to every model in app/llm.py."""
    raise_error = True   # otherwise LangChain logs BudgetExceeded and makes the call anyway
    run_inline = True

    def __init__(self, model: str):
        self.model = model
        self._reserved: dict[uuid.UUID, tuple[uuid.UUID, Decimal]] = {}

    async def on_chat_model_start(self, serialized, messages, *, run_id, **kwargs):
        user_id = current_user.get()
        if user_id is None:
            if _web:
                raise RuntimeError("AI call without a signed-in person")
            return
        # A token is at least one byte, so this can't be too low. It includes the tool and output schemas.
        sent = "".join(m.model_dump_json() for batch in messages for m in batch)
        sent += json.dumps(kwargs.get("invocation_params") or {}, default=str)
        amount = cost(self.model, len(sent.encode()), settings.ai_max_output_tokens)
        await reserve(user_id, amount)
        self._reserved[run_id] = (user_id, amount)

    async def on_llm_end(self, response, *, run_id, **kwargs):
        if not (held := self._reserved.pop(run_id, None)):
            return
        try:
            usage = response.generations[0][0].message.usage_metadata
            actual = cost(self.model, usage["input_tokens"], usage["output_tokens"])
        except (AttributeError, IndexError, KeyError, TypeError):
            log.warning("no token counts from %s: charging the most it could have cost", self.model)
            return
        try:
            await settle(*held, actual)
        except Exception as e:  # noqa: BLE001  the full reservation stays charged; the answer is still good
            log.warning("could not record the real cost: %s", e)

    async def on_llm_error(self, error, *, run_id, **kwargs):
        held = self._reserved.pop(run_id, None)
        # An error status means the provider did no work. After a timeout it may have, so that stays charged.
        if held and getattr(error, "status_code", None):
            await settle(*held, Decimal(0))
