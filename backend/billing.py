"""
Planos & Subscrição — Domus (2026).

Modelo: Start 15,90 € (uma única vez) · Pro 14,90 € / 30 dias · Complete 29,90 € / 30 dias.
Renovação MANUAL: não há renovação automática nem cobrança recorrente.

Nesta versão NÃO há contacto com o Stripe nem qualquer cobrança: a ativação de um plano é feita
exclusivamente por um Super Administrador persistido (``PUT /api/superadmin/companies/{id}/plan``).
Os utilizadores apenas consultam o plano e podem registar um pedido de ativação (sem contactar
ninguém e sem custos).
"""
from datetime import datetime, timezone
from typing import Optional, Dict, Any
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Header
from pydantic import BaseModel

from entitlements import (
    AI_MODULES,
    PLANS_METADATA,
    PLAN_START,
    PLAN_PRO,
    PLAN_COMPLETE,
    PERIOD_DAYS,
    normalize_plan_name,
    get_plan_entitlements,
    resolve_effective_plan,
)

logger = logging.getLogger(__name__)

billing_router = APIRouter(prefix="/api/billing", tags=["billing"])


def public_plans() -> list:
    """Planos para a página de planos (mesmos dados do servidor que decide os direitos)."""
    plans = []
    for plan_id in (PLAN_START, PLAN_PRO, PLAN_COMPLETE):
        meta = PLANS_METADATA[plan_id]
        modules = [
            {"key": k, "name": AI_MODULES[k]["name"], "benefit": AI_MODULES[k]["benefit"]}
            for k in meta["ai_modules"]
        ]
        plans.append({**meta, "ai_module_details": modules, "ai_modules_count": len(modules)})
    return plans


class TrackEventInput(BaseModel):
    event_name: str
    target_plan: Optional[str] = None
    source_feature: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


class ActivationRequestInput(BaseModel):
    plan_id: str
    note: Optional[str] = None


class DowngradeInput(BaseModel):
    target_plan: str = PLAN_START
    reason: Optional[str] = None


def create_billing_router(db, get_current_user):

    async def _log_event(company_id: str, user: dict, event_name: str, target_plan: str = None,
                         source_feature: str = None, meta: dict = None):
        try:
            company = await db.raw.companies.find_one({"id": company_id}, {"_id": 0}) if company_id else {}
            eff = resolve_effective_plan((company or {}).get("subscription"))
            await db.raw.analytics_events.insert_one({
                "id": str(uuid.uuid4()),
                "company_id": company_id,
                "user_id": user.get("id"),
                "user_email": user.get("email"),
                "event_name": event_name,
                "current_plan": eff["plan"],
                "target_plan": normalize_plan_name(target_plan) if target_plan else None,
                "source_feature": source_feature,
                "metadata": meta or {},
                "timestamp": datetime.now(timezone.utc).isoformat(),
            })
        except Exception as e:  # analytics nunca bloqueia o fluxo
            logger.error("Erro ao registar analytics event: %s", str(e))

    async def _company_for(user) -> dict:
        company_id = user.get("company_id")
        if not company_id:
            raise HTTPException(status_code=400, detail="Empresa não identificada na sessão")
        company = await db.raw.companies.find_one({"id": company_id}, {"_id": 0})
        if not company:
            raise HTTPException(status_code=404, detail="Empresa não encontrada")
        return company

    @billing_router.get("/plans")
    async def get_available_plans():
        return {
            "plans": public_plans(),
            "currency": "EUR",
            "renewal": "manual",
            "online_payments_enabled": False,
            "activation": "administrative",
        }

    @billing_router.get("/subscription")
    async def get_company_subscription(user=Depends(get_current_user)):
        company = await _company_for(user)
        sub = company.get("subscription") or {}
        ent = get_plan_entitlements(sub)
        return {
            "subscription": {
                "plan": ent["plan"],
                "stored_plan": ent["stored_plan"],
                "status": sub.get("status") or "pending_plan",
                "activated": ent["activated"],
                "expired": ent["expired"],
                "current_period_end": ent["period_end"],
                "days_left": ent["days_left"],
                "auto_renew": False,
                "activation_requested_at": sub.get("activation_requested_at"),
                "activation_requested_plan": sub.get("activation_requested_plan"),
            },
            "plan": next(p for p in public_plans() if p["id"] == ent["plan"]),
            "plans": public_plans(),
            "entitlements": ent,
            "online_payments_enabled": False,
        }

    @billing_router.get("/entitlements")
    async def get_entitlements_endpoint(user=Depends(get_current_user)):
        company = await _company_for(user)
        return get_plan_entitlements(company.get("subscription"))

    @billing_router.post("/track")
    async def track_event(input: TrackEventInput, user=Depends(get_current_user)):
        await _log_event(user.get("company_id"), user, input.event_name[:60], input.target_plan,
                         input.source_feature, input.metadata)
        return {"success": True}

    @billing_router.post("/request-activation")
    async def request_activation(input: ActivationRequestInput, user=Depends(get_current_user)):
        """Regista (apenas) o pedido de ativação. Não cobra, não envia emails, não contacta ninguém."""
        if user.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Apenas o administrador da empresa pode pedir a ativação")
        plan_id = normalize_plan_name(input.plan_id)
        company = await _company_for(user)
        now = datetime.now(timezone.utc).isoformat()
        await db.raw.companies.update_one(
            {"id": company["id"]},
            {"$set": {"subscription.activation_requested_at": now,
                      "subscription.activation_requested_plan": plan_id}},
        )
        await _log_event(company["id"], user, "activation_requested", plan_id, None,
                         {"note": (input.note or "")[:300]})
        return {"success": True, "plan": plan_id,
                "message": "Pedido registado. A ativação é feita pela equipa Domus; não foi efetuada qualquer cobrança."}

    @billing_router.post("/create-checkout-session")
    async def create_checkout_session(user=Depends(get_current_user)):
        """Pagamentos online desativados nesta versão (sem Stripe)."""
        raise HTTPException(
            status_code=503,
            detail="Os pagamentos online não estão ativos. A ativação do plano é feita pela equipa Domus.",
        )

    @billing_router.post("/downgrade")
    async def request_downgrade(input: DowngradeInput, user=Depends(get_current_user)):
        """
        Passa a empresa de Pro/Complete para Start. Só administrador da empresa; só para Start;
        nunca ativa nada (um upgrade por este caminho é impossível). Os dados são sempre conservados.
        """
        if user.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Apenas o administrador da empresa pode alterar o plano")
        if normalize_plan_name(input.target_plan) != PLAN_START:
            raise HTTPException(status_code=403, detail="Só é possível voltar ao Domus Start por esta via")
        company = await _company_for(user)
        eff = resolve_effective_plan(company.get("subscription"))
        if not eff["activated"]:
            raise HTTPException(status_code=400, detail="A empresa ainda não tem um plano ativado")
        await _log_event(company["id"], user, "downgrade_requested", PLAN_START, None,
                         {"reason": (input.reason or "")[:300]})
        await db.raw.companies.update_one(
            {"id": company["id"]},
            {"$set": {"subscription.plan": PLAN_START,
                      "subscription.current_period_end": None,
                      "subscription.downgraded_at": datetime.now(timezone.utc).isoformat()}},
        )
        return {"success": True, "plan": PLAN_START,
                "message": "O acesso passou a Domus Start. Todos os seus dados foram preservados."}

    @billing_router.post("/webhook")
    async def payment_webhook(request: Request, stripe_signature: Optional[str] = Header(None, alias="stripe-signature")):
        """
        Mantido apenas por compatibilidade de URL. NÃO altera planos (a ativação é administrativa).
        Nunca aceita payloads não assinados.
        """
        raise HTTPException(status_code=410, detail="Webhook de pagamentos desativado: a ativação é administrativa.")

    @billing_router.post("/create-portal-session")
    async def create_portal_session(request: Request, user=Depends(get_current_user)):
        return {"url": "/planos", "simulated": True,
                "message": "Sem portal de pagamentos: a renovação é manual, feita pela equipa Domus."}

    return billing_router
