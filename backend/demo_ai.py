"""
IA real nas demonstrações: opção CONTROLADA, desligada por omissão e com tetos rígidos.

Só funciona se TODAS estas condições se verificarem (qualquer falha ⇒ IA desligada, resposta 503 clara):
  1. ambiente: DEMO_AI_ENABLED=true  E  DEMO_AI_COST_AUTHORIZATION=<referência de quem autorizou o custo, não vazia>
     E limites explícitos DEMO_AI_MAX_CALLS_PER_DEMO, DEMO_AI_MAX_COST_EUR_PER_DEMO, DEMO_AI_GLOBAL_DAILY_CALLS
     (valores inválidos ou acima dos tetos do código ⇒ desligada; não há valores por omissão);
  2. a demonstração foi criada por um Super Admin com ``ai_real: true`` (opção por demonstração);
  3. a funcionalidade usa um modelo COM tarifa versionada (custo delimitável); modelo sem tarifa ⇒ recusada;
  4. a reserva atómica por demonstração (chamadas e custo estimado) e a global diária ainda têm folga.
A reserva é feita ANTES da chamada ao fornecedor e não é devolvida se este falhar (pior caso). Nenhuma outra integração externa
é permitida (Telegram/e-mail/push continuam bloqueados nas demos). Nunca se grava conteúdo.
"""
import os
from typing import Any, Dict, Optional

from fastapi import HTTPException

import ai_telemetry
import demo_core

HARD_MAX_CALLS_PER_DEMO = 30
HARD_MAX_COST_EUR_PER_DEMO = 1.00
HARD_MAX_GLOBAL_DAILY_CALLS = 200


def _num(name: str, cast, lo, hi):
    raw = (os.environ.get(name) or "").strip()
    try:
        v = cast(raw)
    except (TypeError, ValueError):
        return None
    return v if lo < v <= hi else None


def config() -> Optional[Dict[str, Any]]:
    """Configuração válida ou None (= IA real das demos desligada)."""
    if (os.environ.get("DEMO_AI_ENABLED") or "").strip().lower() not in ("true", "1"):
        return None
    auth = (os.environ.get("DEMO_AI_COST_AUTHORIZATION") or "").strip()
    calls = _num("DEMO_AI_MAX_CALLS_PER_DEMO", int, 0, HARD_MAX_CALLS_PER_DEMO)
    cost = _num("DEMO_AI_MAX_COST_EUR_PER_DEMO", float, 0, HARD_MAX_COST_EUR_PER_DEMO)
    glob = _num("DEMO_AI_GLOBAL_DAILY_CALLS", int, 0, HARD_MAX_GLOBAL_DAILY_CALLS)
    if not auth or calls is None or cost is None or glob is None:
        return None
    return {"max_calls": calls, "max_cost_eur": cost, "global_daily_calls": glob}


def status() -> Dict[str, Any]:
    """Estado público (sem segredos): útil para o painel."""
    cfg = config()
    return {"real_ai_available": cfg is not None, **({"limits": cfg} if cfg else {}),
            "hard_ceilings": {"calls_per_demo": HARD_MAX_CALLS_PER_DEMO, "cost_eur_per_demo": HARD_MAX_COST_EUR_PER_DEMO,
                              "global_daily_calls": HARD_MAX_GLOBAL_DAILY_CALLS}}


def _estimate_eur(module_key: str) -> Optional[float]:
    decl = ai_telemetry.MODULE_MODELS.get(module_key)
    est = ai_telemetry.ESTIMATE_TOKENS.get(module_key)
    if not decl or not est:
        return None
    c = ai_telemetry.compute_cost(decl["model"], est["prompt"], est["completion"], "estimated")
    return c["cost_eur"]


async def reserve(raw_db, company_id: str, module_key: str) -> None:
    """Reserva atómica; lança HTTPException (503 desligada / 429 limite) se não houver autorização ou folga."""
    off = HTTPException(status_code=503, detail="A IA real não está ativa na demonstração (credenciais e custo de IA não validados para demonstrações).")
    cfg = config()
    if cfg is None:
        raise off
    reg = await raw_db.demo_tenants.find_one({"company_id": company_id}, {"_id": 1, "ai_real": 1})
    if not reg or reg.get("ai_real") is not True:
        raise off
    est = _estimate_eur(module_key)
    if est is None:
        raise HTTPException(status_code=503, detail="Esta funcionalidade não tem tarifa validada: o custo na demonstração não é delimitável, por isso fica desligada.")
    # teto por demonstração (chamadas e custo estimado), atómico
    got = await raw_db.demo_tenants.find_one_and_update(
        {"_id": reg["_id"], "ai_real": True, "ai_calls": {"$lt": cfg["max_calls"]}, "ai_cost_est_eur": {"$lte": cfg["max_cost_eur"] - est}},
        {"$inc": {"ai_calls": 1, "ai_cost_est_eur": est}})
    if not got:
        raise HTTPException(status_code=429, detail="Limite de IA desta demonstração atingido.")
    day = demo_core.now_utc().strftime("%Y-%m-%d")
    await raw_db.demo_ai_budget.update_one({"_id": day}, {"$setOnInsert": {"calls": 0}}, upsert=True)
    g = await raw_db.demo_ai_budget.find_one_and_update({"_id": day, "calls": {"$lt": cfg["global_daily_calls"]}}, {"$inc": {"calls": 1}})
    if not g:
        await raw_db.demo_tenants.update_one({"_id": reg["_id"]}, {"$inc": {"ai_calls": -1, "ai_cost_est_eur": -est}})
        raise HTTPException(status_code=429, detail="Limite diário global de IA das demonstrações atingido.")
