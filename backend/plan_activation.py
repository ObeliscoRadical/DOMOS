"""
Ativação de planos — lógica ÚNICA, partilhada pelo Super Admin (manual) e pelo webhook Stripe (pagamento).
Start: pagamento único, sem expiração. Pro/Complete: 30 dias, renovação manual, alternativas ao Start.
"""
from datetime import datetime, timezone, timedelta
from typing import Optional

from fastapi import HTTPException

from entitlements import (PLAN_START, PLAN_PRO, PLAN_COMPLETE, PERIOD_DAYS, MAX_ACTIVATION_DAYS,
                          resolve_effective_plan)


async def apply_plan_activation(raw_db, company_id: str, plan: str, days: Optional[int], by: str,
                                source: str, extra: Optional[dict] = None) -> dict:
    key = (plan or "").lower().strip()
    if key not in (PLAN_START, PLAN_PRO, PLAN_COMPLETE):
        raise HTTPException(status_code=400, detail="Plano inválido. Use: start, pro ou complete")
    company = await raw_db.companies.find_one({"id": company_id})
    if not company:
        raise HTTPException(status_code=404, detail="Empresa não encontrada")

    if company.get("is_demo") or company.get("demo"):
        raise HTTPException(status_code=403, detail="Uma demonstração não pode ser ativada, renovada nem convertida.")
    now = datetime.now(timezone.utc)
    sub = dict(company.get("subscription") or {})
    eff = resolve_effective_plan(sub, now)

    if key == PLAN_START:
        if not eff["activated"]:
            sub.update({"plan": PLAN_START, "status": "active", "current_period_end": None,
                        "start_activated_at": now.isoformat()})
    else:
        if not eff["activated"]:
            raise HTTPException(status_code=400, detail="Ative primeiro o Domus Start desta empresa (pagamento único).")
        d = days if days is not None else PERIOD_DAYS
        if d < 1 or d > MAX_ACTIVATION_DAYS:
            raise HTTPException(status_code=400, detail=f"Duração inválida (1 a {MAX_ACTIVATION_DAYS} dias)")
        base = now
        if eff["stored_plan"] == key and not eff["expired"] and eff["period_end"]:
            base = max(now, datetime.fromisoformat(eff["period_end"]))
        sub.update({"plan": key, "status": "active", "current_period_end": (base + timedelta(days=d)).isoformat()})

    sub.update({
        "interval": "30d" if key != PLAN_START else "one_time",
        "auto_renew": False,
        "activated_by": by,
        "activation_source": source,
        "updated_at": now.isoformat(),
        "activation_requested_at": None,
        "activation_requested_plan": None,
    })
    await raw_db.companies.update_one({"id": company_id}, {"$set": {"subscription": sub, "status": "active"}})
    # a ativação manual (Super Admin) fecha a reserva de compra em aberto do mesmo grupo; se a sessão ainda for
    # paga no Stripe, o webhook trata-a como duplicada (needs_review) em vez de ativar outra vez.
    if source != "stripe":
        await raw_db.checkout_locks.delete_many({"company_id": company_id, "group": "start" if key == PLAN_START else "extra"})
    await raw_db.plan_activations.insert_one({
        "company_id": company_id, "plan": key, "days": days, "by": by, "source": source,
        "at": now.isoformat(), "period_end": sub.get("current_period_end"), **(extra or {}),
    })
    return sub
