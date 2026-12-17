"""
Telemetria de consumo de IA (só metadados) para o painel de Super Admin.

Regras:
  • Nunca se guarda conteúdo de prompts, respostas, ficheiros, nomes, e-mails nem texto livre; só
    empresa, módulo (funcionalidade), modelo declarado, dia UTC, plano efetivo, resultado e contagens.
  • Custo só existe com origem: ``measured`` (tokens reportados pelo fornecedor × tarifa versionada)
    ou ``estimated`` (perfil de tokens versionado × tarifa versionada). Sem tarifa para o modelo ou sem
    tokens/perfil ⇒ ``unknown`` e ``cost_eur`` fica ``None``: desconhecido NUNCA é somado como zero.
  • O registo nunca decide acesso: falhar aqui não bloqueia nem liberta nada.
"""
import logging
import uuid
from typing import Any, Dict, Optional

import demo_core

logger = logging.getLogger(__name__)

TARIFF_VERSION = "tarifa-2026-12-v2"
USD_TO_EUR = 0.92
# USD por 1.000 tokens. SÓ modelos com tarifa conhecida; modelo ausente ⇒ custo desconhecido (sem "default").
TARIFF_USD_PER_1K: Dict[str, Dict[str, float]] = {
    "gemini-3.1-pro-preview": {"input": 0.001250, "output": 0.005000},
    "gemini-2.5-pro": {"input": 0.001250, "output": 0.005000},
    "gemini-2.5-flash": {"input": 0.000075, "output": 0.000300},
    "gpt-4o-mini": {"input": 0.000150, "output": 0.000600},
    # Tarifa padrão (não «batch», «flex» nem «priority»; entrada ≤272 000 tokens) por 1M tokens: 5.2 = 1,75 $ / 14 $; 5.4 = 2,50 $ / 15 $.
    "gpt-5.2": {"input": 0.001750, "output": 0.014000},
    "gpt-5.4": {"input": 0.002500, "output": 0.015000},
}
# Proveniência das tarifas acrescentadas em 2026-12 (lidas nas páginas oficiais da OpenAI através de pesquisa; confirmar antes de ligar em produção).
TARIFF_SOURCES = {
    "gpt-5.2": "https://developers.openai.com/api/docs/models/gpt-5.2 · https://developers.openai.com/api/docs/pricing",
    "gpt-5.4": "https://developers.openai.com/api/docs/models/gpt-5.4 · https://developers.openai.com/api/docs/pricing",
}

ESTIMATE_PROFILE_VERSION = "perfil-tokens-2026-01-v1"
# Estimativa grosseira por chamada (tokens prompt, tokens resposta); sempre rotulada «estimado».
ESTIMATE_TOKENS: Dict[str, Dict[str, int]] = {
    "contabilista_ia": {"prompt": 900, "completion": 500},
    "despesas_ia": {"prompt": 1500, "completion": 300},
    "faturas_ia": {"prompt": 1800, "completion": 400},
    "orcamentos_ia": {"prompt": 800, "completion": 400},
    "cfo_ia": {"prompt": 6000, "completion": 1500},
    "analise_bancaria_ia": {"prompt": 5000, "completion": 1200},
    "importacao_propostas_ia": {"prompt": 6000, "completion": 1500},
    "importacao_faturas_stock_ia": {"prompt": 2500, "completion": 600},
}

# Modelo principal declarado por funcionalidade (espelha os pontos de chamada do servidor).
MODULE_MODELS: Dict[str, Dict[str, str]] = {
    "contabilista_ia": {"provider": "gemini", "model": "gemini-3.1-pro-preview"},
    "despesas_ia": {"provider": "gemini", "model": "gemini-3.1-pro-preview"},
    "faturas_ia": {"provider": "gemini", "model": "gemini-3.1-pro-preview"},
    "orcamentos_ia": {"provider": "openai", "model": "gpt-5.2"},
    "cfo_ia": {"provider": "openai", "model": "gpt-5.4"},
    "analise_bancaria_ia": {"provider": "gemini", "model": "gemini-3.1-pro-preview"},
    "importacao_propostas_ia": {"provider": "gemini", "model": "gemini-3.1-pro-preview"},
    "importacao_faturas_stock_ia": {"provider": "gemini", "model": "gemini-3.1-pro-preview"},
}

OUTCOMES = ("allowed", "denied_plan", "blocked_demo")


def compute_cost(model: str, prompt_tokens: Optional[int], completion_tokens: Optional[int], source: str) -> Dict[str, Any]:
    """Devolve {cost_status, cost_eur}. ``source``: measured | estimated | none."""
    tariff = TARIFF_USD_PER_1K.get(model)
    if source not in ("measured", "estimated") or tariff is None or prompt_tokens is None or completion_tokens is None:
        return {"cost_status": "unknown", "cost_eur": None}
    if prompt_tokens < 0 or completion_tokens < 0:
        return {"cost_status": "unknown", "cost_eur": None}
    usd = prompt_tokens * tariff["input"] / 1000 + completion_tokens * tariff["output"] / 1000
    return {"cost_status": source, "cost_eur": round(usd * USD_TO_EUR, 6)}


def build_event(company_id: str, module_key: str, outcome: str, plan: Optional[str], is_demo: bool) -> Dict[str, Any]:
    now = demo_core.now_utc()
    decl = MODULE_MODELS.get(module_key, {"provider": "desconhecido", "model": "desconhecido"})
    est = ESTIMATE_TOKENS.get(module_key)
    nvidia_cfg = None
    if True:    # demonstração OU conta autorizada do modo interno em modo NVIDIA: o fornecedor/modelo reais são os da NVIDIA (nunca os declarados para os fluxos pagos)
        import ai_limits, nvidia_demo
        _lim = ai_limits.DEMO_AI_CALL_LIMITS.get()
        if _lim is not None and _lim.get("provider") == "nvidia":
            nvidia_cfg = nvidia_demo.config()
            decl = {"provider": "nvidia", "model": (nvidia_cfg or {}).get("model", "desconhecido")}
    ev = {
        "id": str(uuid.uuid4()),
        "at": now.isoformat(),
        "day": now.strftime("%Y-%m-%d"),
        "company_id": company_id,
        "module": module_key,
        "provider": decl["provider"],
        "model": decl["model"],
        "plan": plan,
        "is_demo": bool(is_demo),
        "outcome": outcome if outcome in OUTCOMES else "allowed",
        "tokens_source": "none",
        "prompt_tokens": None,
        "completion_tokens": None,
        "tariff_version": TARIFF_VERSION,
    }
    # Só chamadas autorizadas consomem custo; negadas/bloqueadas não chegam ao fornecedor.
    if ev["outcome"] == "allowed" and est:
        ev.update(tokens_source="estimated", prompt_tokens=est["prompt"], completion_tokens=est["completion"],
                  estimate_profile=ESTIMATE_PROFILE_VERSION)
        if nvidia_cfg is not None or ev["provider"] == "nvidia":
            c = nvidia_demo.cost_eur(est["prompt"], est["completion"]) if nvidia_cfg else None
            ev.update(cost_status="estimated" if c is not None else "unknown", cost_eur=c)
        else:
            ev.update(compute_cost(ev["model"], est["prompt"], est["completion"], "estimated"))
    else:
        ev.update(cost_status="not_applicable" if ev["outcome"] != "allowed" else "unknown", cost_eur=None)
    return ev


async def record_call(raw_db, company_id: Optional[str], module_key: str, outcome: str,
                      plan: Optional[str] = None, is_demo: bool = False) -> Optional[str]:
    """Regista uma chamada (sem conteúdo). Nunca lança: a telemetria não decide acesso."""
    if raw_db is None or not company_id:
        return None
    try:
        ev = build_event(company_id, module_key, outcome, plan, is_demo)
        await raw_db.ai_usage_events.insert_one(dict(ev))
        return ev["id"]
    except Exception as e:  # noqa: BLE001
        logger.error("Telemetria de IA não gravada (%s)", type(e).__name__)
        return None


async def attach_measured_tokens(raw_db, event_id: str, prompt_tokens: int, completion_tokens: int) -> bool:
    """Quando o fornecedor devolve tokens reais, substitui a estimativa por custo ``measured``."""
    ev = await raw_db.ai_usage_events.find_one({"id": event_id}, {"_id": 0, "model": 1, "outcome": 1})
    if not ev or ev.get("outcome") != "allowed":
        return False
    cost = compute_cost(ev["model"], prompt_tokens, completion_tokens, "measured")
    await raw_db.ai_usage_events.update_one({"id": event_id}, {"$set": {
        "tokens_source": "measured", "prompt_tokens": int(prompt_tokens), "completion_tokens": int(completion_tokens), **cost}})
    return True


def _empty():
    return {"calls": 0, "cost_eur_known": 0.0, "calls_cost_measured": 0, "calls_cost_estimated": 0, "calls_cost_unknown": 0}


def _add(acc: Dict[str, Any], ev: Dict[str, Any]) -> None:
    acc["calls"] += 1
    st = ev.get("cost_status")
    if st == "measured":
        acc["calls_cost_measured"] += 1
    elif st == "estimated":
        acc["calls_cost_estimated"] += 1
    else:
        acc["calls_cost_unknown"] += 1
        return
    acc["cost_eur_known"] += float(ev.get("cost_eur") or 0.0)


def _finish(acc: Dict[str, Any]) -> Dict[str, Any]:
    known = acc["calls_cost_measured"] + acc["calls_cost_estimated"]
    out = dict(acc)
    # Sem nenhuma chamada com custo conhecido ⇒ None (nunca 0). Se há desconhecidas, o total é parcial.
    out["cost_eur_known"] = round(acc["cost_eur_known"], 6) if known else None
    out["cost_complete"] = acc["calls_cost_unknown"] == 0
    return out


def aggregate(events: list, with_models: bool = True) -> Dict[str, Any]:
    """Agrega eventos já filtrados (apenas outcome=allowed contam consumo; negados contam à parte)."""
    daily, by_model, by_feature, total = {}, {}, {}, _empty()
    denied = 0
    for ev in events:
        if ev.get("outcome") != "allowed":
            denied += 1
            continue
        _add(total, ev)
        _add(daily.setdefault(ev["day"], _empty()), ev)
        _add(by_model.setdefault((ev.get("provider"), ev.get("model")), _empty()), ev)
        _add(by_feature.setdefault(ev.get("module"), _empty()), ev)
    key = lambda kv: (-kv[1]["calls"], str(kv[0]))
    return {
        "total": _finish(total),
        "denied_or_blocked_calls": denied,
        "daily": [{"day": d, **_finish(v)} for d, v in sorted(daily.items())],
        "ranking_by_model": [{"provider": k[0], "model": k[1], "priced": k[1] in TARIFF_USD_PER_1K, **_finish(v)}
                             for k, v in sorted(by_model.items(), key=key)],
        "ranking_by_feature": [{"feature": k, **_finish(v)} for k, v in sorted(by_feature.items(), key=key)],
    }
