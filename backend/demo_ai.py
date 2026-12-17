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

import ai_limits
import ai_telemetry
import demo_core
import nvidia_demo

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
    if nvidia_demo.requested() and nvidia_demo.config() is None:
        return None          # modo NVIDIA pedido mas incompleto ⇒ IA real desligada (NUNCA recai noutro fornecedor)
    return {"max_calls": calls, "max_cost_eur": cost, "global_daily_calls": glob}


def status() -> Dict[str, Any]:
    """Estado público (sem segredos): útil para o painel."""
    cfg = config()
    nv = nvidia_demo.status()
    return {"real_ai_available": cfg is not None, **({"limits": cfg} if cfg else {}),
            "provider": "nvidia" if nv.get("requested") else "default", **({"nvidia": nv} if nv.get("requested") else {}),
            "hard_ceilings": {"calls_per_demo": HARD_MAX_CALLS_PER_DEMO, "cost_eur_per_demo": HARD_MAX_COST_EUR_PER_DEMO,
                              "global_daily_calls": HARD_MAX_GLOBAL_DAILY_CALLS}}


# Limites de ENTRADA por pedido (só demonstrações): corpo JSON e ficheiros. Sem Content-Length ⇒ recusado (falha fechada).
MAX_JSON_BYTES = 32 * 1024
MAX_UPLOAD_BYTES = 1024 * 1024
FILE_MODULES = {"despesas_ia", "faturas_ia", "analise_bancaria_ia", "importacao_propostas_ia", "importacao_faturas_stock_ia"}
# Pior caso CONSERVADOR (não medido) de tokens de entrada por chamada, dado o limite de tamanho; a saída é limitada pelo fornecedor.
WORST_PROMPT_TOKENS = {"text": 20_000, "file": 100_000}


def _check_input_size(module_key: str) -> None:
    info = demo_core.REQUEST_INFO.get() or {}
    size = info.get("bytes")
    cap = MAX_UPLOAD_BYTES if info.get("multipart") else MAX_JSON_BYTES
    if size is None:
        raise HTTPException(status_code=411, detail="Pedido sem tamanho declarado: não é aceite na demonstração.")
    if size > cap:
        raise HTTPException(status_code=413, detail=f"Entrada demasiado grande para a demonstração (máx. {cap // 1024} KB).")


# Chamadas ao fornecedor que UMA autorização pode fazer numa demonstração (superconjunto dos caminhos reais do código):
# (modelo, tipo de entrada). Qualquer chamada além deste número é recusada pela camada de IA (ver ai_limits / chat.py).
_MINI = ("gpt-4o-mini", "text")
CALL_PLAN = {
    "contabilista_ia": [("gemini-3.1-pro-preview", "text")],
    "despesas_ia": [("gemini-3.1-pro-preview", "file"), _MINI, _MINI],          # extrair (1 Gemini) OU categorizar em lotes (≤3 mini)
    "faturas_ia": [("gemini-3.1-pro-preview", "file")],
    "orcamentos_ia": [("gpt-5.2", "text")],
    "cfo_ia": [("gpt-5.4", "file")],       # contexto montado no servidor com os dados da demo: reserva o teto de 100 000 tokens
    "analise_bancaria_ia": [("gemini-3.1-pro-preview", "file"), _MINI, _MINI],   # PDF (1 Gemini) + categorização em lotes (≤2 mini)
    "importacao_propostas_ia": [("gemini-3.1-pro-preview", "file")],
    "importacao_faturas_stock_ia": [("gemini-3.1-pro-preview", "file")],
}


def _worst_case_eur(module_key: str) -> Optional[float]:
    """Custo máximo de uma autorização com os limites de entrada, saída e nº de chamadas (None ⇒ algum modelo sem tarifa ⇒ não delimitável)."""
    plan = CALL_PLAN.get(module_key)
    if not plan:
        return None
    if nvidia_demo.requested():       # modo NVIDIA: pior caso com a tarifa do operador; sem tarifa (créditos) ⇒ 0 € reservados, teto = nº de chamadas
        ncfg = nvidia_demo.config()
        if ncfg is None:
            return None
        if ncfg["basis"] != "tariff":
            return 0.0
        return round(sum(nvidia_demo.cost_eur(WORST_PROMPT_TOKENS[kind], ai_limits.DEMO_MAX_OUTPUT_TOKENS) or 0.0 for _m, kind in plan), 6)
    total = 0.0
    for model, kind in plan:
        c = ai_telemetry.compute_cost(model, WORST_PROMPT_TOKENS[kind], ai_limits.DEMO_MAX_OUTPUT_TOKENS, "estimated")["cost_eur"]
        if c is None:
            return None
        total += c
    return round(total, 6)


def _estimate_eur(module_key: str) -> Optional[float]:
    return _worst_case_eur(module_key)


async def reserve(raw_db, company_id: str, module_key: str) -> None:
    """Reserva atómica; lança HTTPException (503 desligada / 429 limite) se não houver autorização ou folga."""
    off = HTTPException(status_code=503, detail="A IA real não está ativa na demonstração (credenciais e custo de IA não validados para demonstrações).")
    cfg = config()
    if cfg is None:
        raise off
    reg = await raw_db.demo_tenants.find_one({"company_id": company_id}, {"_id": 1, "ai_real": 1})
    if not reg or reg.get("ai_real") is not True:
        raise off
    _check_input_size(module_key)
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
    # a partir daqui, qualquer chamada ao fornecedor neste pedido leva teto de saída e de duração
    ai_limits.DEMO_AI_CALL_LIMITS.set({"max_output_tokens": ai_limits.DEMO_MAX_OUTPUT_TOKENS, "timeout_s": ai_limits.DEMO_CALL_TIMEOUT_S, "max_input_chars": ai_limits.DEMO_MAX_INPUT_CHARS,
                                       "max_calls": len(CALL_PLAN[module_key]), "used": 0, "module": module_key,
                                       **({"provider": "nvidia"} if nvidia_demo.requested() else {})})
