"""
Autorização no servidor para todos os pontos que chamam IA.

Qualquer rota que possa consumir um modelo de IA deve chamar ``await require_ai_module(...)``
ANTES de ler ficheiros, abrir ligações ao modelo ou gastar tokens.  O front-end apenas espelha
estes direitos (cadeados); a decisão final é sempre tomada aqui.

O direito vem do documento ``companies.subscription`` persistido (nunca do pedido do cliente) e
é avaliado no momento da chamada, pelo que a expiração dos 30 dias tem efeito imediato.
"""
from typing import Any, Dict, Optional

from fastapi import HTTPException

import demo_core
import ai_telemetry
import demo_ai
from entitlements import AI_MODULES, PLANS_METADATA, resolve_effective_plan, is_ai_module_allowed

_raw_db = None  # definido por init_ai_gate() no arranque


def init_ai_gate(raw_db) -> None:
    global _raw_db
    _raw_db = raw_db


async def get_company_effective_plan(raw_db, company_id: Optional[str]) -> Dict[str, Any]:
    if not company_id:
        return resolve_effective_plan(None)
    company = await raw_db.companies.find_one({"id": company_id}, {"_id": 0, "subscription": 1, "status": 1})
    if not company:
        return resolve_effective_plan(None)
    eff = resolve_effective_plan(company.get("subscription"))
    eff["company_status"] = company.get("status")
    return eff


async def has_ai_module(raw_db, company_id: Optional[str], module_key: str) -> bool:
    if module_key not in AI_MODULES:
        return False  # chave desconhecida nunca autoriza (falha fechada)
    eff = await get_company_effective_plan(raw_db, company_id)
    if eff.get("company_status") == "suspended":
        return False
    return is_ai_module_allowed(module_key, eff["plan"])


async def require_ai_module(user: Dict[str, Any], module_key: str, raw_db=None) -> None:
    """Lança 403 se a empresa do utilizador não tiver o módulo de IA no plano efetivo."""
    raw = raw_db if raw_db is not None else _raw_db
    if raw is None:
        raise HTTPException(status_code=503, detail="Autorização de IA indisponível")
    if module_key not in AI_MODULES:
        raise HTTPException(status_code=403, detail="Módulo de IA desconhecido")
    company_id = (user or {}).get("company_id")
    is_demo = bool((user or {}).get("is_demo"))
    if is_demo:
        try:
            await demo_ai.reserve(raw, company_id, module_key)      # desligada por omissão; tetos rígidos e reserva atómica
        except HTTPException:
            await ai_telemetry.record_call(raw, company_id, module_key, "blocked_demo", None, True)
            raise
    if not await has_ai_module(raw, company_id, module_key):
        eff = await get_company_effective_plan(raw, company_id)
        await ai_telemetry.record_call(raw, company_id, module_key, "denied_plan", eff.get("plan"), is_demo)
        needed = PLANS_METADATA[AI_MODULES[module_key]["min_plan"]]["name"]
        if eff.get("expired"):
            msg = (f"O período do seu plano terminou; o acesso voltou ao Domus Start (os seus dados mantêm-se). "
                   f"«{AI_MODULES[module_key]['name']}» requer {needed} ativo.")
        else:
            msg = (f"«{AI_MODULES[module_key]['name']}» não está incluído no seu plano atual "
                   f"({PLANS_METADATA[eff['plan']]['name']}). Requer {needed}.")
        raise HTTPException(status_code=403, detail=msg, headers={"X-Domus-Locked-Module": module_key})
    eff = await get_company_effective_plan(raw, company_id)
    await ai_telemetry.record_call(raw, company_id, module_key, "allowed", eff.get("plan"), is_demo)
