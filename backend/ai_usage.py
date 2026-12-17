"""
Módulo de Rastreio e Custos de Tokens de IA — DOMOS SaaS.
Calcula tokens de prompt/completion, custos em USD/EUR e consolida consumo por empresa.
"""
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, Any, List
import logging
import uuid

logger = logging.getLogger(__name__)

# Preços por 1.000 tokens (USD)
MODEL_PRICING = {
    "gemini-2.5-flash": {"input_per_1k": 0.000075, "output_per_1k": 0.000300},
    "gemini-1.5-flash": {"input_per_1k": 0.000075, "output_per_1k": 0.000300},
    "gemini-2.0-flash": {"input_per_1k": 0.000075, "output_per_1k": 0.000300},
    "gemini-3.1-pro-preview": {"input_per_1k": 0.001250, "output_per_1k": 0.005000},
    "gemini-2.5-pro": {"input_per_1k": 0.001250, "output_per_1k": 0.005000},
    "gemini-1.5-pro": {"input_per_1k": 0.001250, "output_per_1k": 0.005000},
    "gpt-4o-mini": {"input_per_1k": 0.000150, "output_per_1k": 0.000600},
    "default": {"input_per_1k": 0.000200, "output_per_1k": 0.000800},
}

USD_TO_EUR = 0.92


def calculate_token_cost(model: str, prompt_tokens: int, completion_tokens: int) -> Dict[str, float]:
    """Calcula o custo em USD e EUR com base no modelo e quantidade de tokens."""
    pricing = MODEL_PRICING.get(model, MODEL_PRICING["default"])
    cost_usd = (prompt_tokens * pricing["input_per_1k"] / 1000) + (completion_tokens * pricing["output_per_1k"] / 1000)
    cost_eur = cost_usd * USD_TO_EUR
    return {
        "cost_usd": round(cost_usd, 6),
        "cost_eur": round(cost_eur, 6),
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
    }


async def log_ai_usage(
    raw_db,
    company_id: str,
    module: str,
    model: str = "gemini-2.5-flash",
    prompt_tokens: int = 500,
    completion_tokens: int = 200,
    user_email: Optional[str] = None,
    details: Optional[str] = None,
):
    """Regista uma chamada de IA na coleção ai_usage_logs."""
    if raw_db is None or not company_id:
        return

    costs = calculate_token_cost(model, prompt_tokens, completion_tokens)
    log_doc = {
        "id": str(uuid.uuid4()),
        "company_id": company_id,
        "module": module,
        "model": model,
        "user_email": user_email or "system",
        "details": details or "",
        **costs,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }

    try:
        await raw_db.ai_usage_logs.insert_one(dict(log_doc))
    except Exception as e:
        logger.debug("Falha ao registar ai_usage_log: %s", e)
