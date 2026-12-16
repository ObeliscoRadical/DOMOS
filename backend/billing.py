"""
Planos & Subscrição — Domus (2026).

Modelo: Start 15,90 € (uma única vez) · Pro 14,90 € / 30 dias · Complete 29,90 € / 30 dias.
Renovação MANUAL: não há renovação automática nem cobrança recorrente.

Pagamento com Stripe (Checkout, modo "payment", sem subscrições): cada compra/renovação é um
pagamento único que o webhook ASSINADO confirma. Só então o servidor ativa o plano (Start: sem
expiração; Pro/Complete: +30 dias). Os preços vêm sempre do servidor, nunca do cliente.
Sem STRIPE_SECRET_KEY o checkout fica indisponível (503) e a ativação manual pelo Super Admin continua.
"""
from datetime import datetime, timezone
from typing import Optional, Dict, Any
import asyncio
import json
import logging
import os
import uuid

import stripe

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

import checkout_guard as guard

logger = logging.getLogger(__name__)


def stripe_key() -> str:
    return os.environ.get("STRIPE_SECRET_KEY", "")


def webhook_secret() -> str:
    return os.environ.get("STRIPE_WEBHOOK_SECRET", "")


def payments_enabled() -> bool:
    return bool(stripe_key() and webhook_secret())


def expected_amount_cents(plan_id: str) -> int:
    return int(round(PLANS_METADATA[plan_id]["price"] * 100))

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


class CheckoutInput(BaseModel):
    plan_id: str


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
            "online_payments_enabled": payments_enabled(),
            "activation": "stripe" if payments_enabled() else "administrative",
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
            "online_payments_enabled": payments_enabled(),
            "pending_checkouts": await guard.pending_for_company(db.raw, company["id"]),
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
        if plan_id not in (PLAN_START, PLAN_PRO, PLAN_COMPLETE):
            raise HTTPException(status_code=400, detail="Plano inválido")
        company = await _company_for(user)
        eff = resolve_effective_plan(company.get("subscription"))
        if plan_id == PLAN_START and eff["activated"]:
            raise HTTPException(status_code=400, detail="O Domus Start já está ativo (pagamento único).")
        if plan_id != PLAN_START and not eff["activated"]:
            raise HTTPException(status_code=400, detail="Ative primeiro o Domus Start (pagamento único). Pro e Complete só podem ser pedidos depois.")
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
    async def create_checkout_session(input: CheckoutInput, user=Depends(get_current_user)):
        """Cria um Checkout Stripe de pagamento único para Start, Pro ou Complete (30 dias)."""
        if user.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Apenas o administrador da empresa pode comprar um plano")
        if not payments_enabled():
            raise HTTPException(status_code=503, detail="Os pagamentos online não estão disponíveis neste momento.")
        plan_id = normalize_plan_name(input.plan_id)
        if plan_id not in (PLAN_START, PLAN_PRO, PLAN_COMPLETE):
            raise HTTPException(status_code=400, detail="Plano inválido")
        company = await _company_for(user)
        eff = resolve_effective_plan(company.get("subscription"))
        if plan_id == PLAN_START and eff["activated"]:
            raise HTTPException(status_code=400, detail="O Domus Start já está ativo (pagamento único).")
        if plan_id != PLAN_START and not eff["activated"]:
            raise HTTPException(status_code=400, detail="Ative primeiro o Domus Start (pagamento único).")
        meta = PLANS_METADATA[plan_id]
        base = (os.environ.get("FRONTEND_URL") or "").split(",")[0].strip().rstrip("/")
        if not base.startswith("http"):
            raise HTTPException(status_code=503, detail="FRONTEND_URL não está configurado no servidor.")
        label = meta["name"] + ("" if plan_id == PLAN_START else " · 30 dias")
        # Reserva atómica: no máximo uma compra em aberto por empresa/grupo; pedidos repetidos retomam-na.
        mode, lock = await guard.acquire(db.raw, stripe, stripe_key(), company["id"], plan_id)
        if mode == "block":
            raise HTTPException(status_code=409, detail={"code": lock["code"], "message": lock["detail"], "pending": lock["pending"]})
        if mode == "resume":
            await _log_event(company["id"], user, "checkout_resumed", plan_id, None, {"session": lock.get("session_id")})
            return {"url": lock["url"], "session_id": lock["session_id"], "resumed": True}
        extra = {}
        if guard.ttl_seconds() >= 1800:
            extra["expires_at"] = int(guard.now_dt().timestamp()) + guard.ttl_seconds() + 60  # o Stripe exige ≥ 30 min
        try:
            session = await asyncio.to_thread(
                lambda: stripe.checkout.Session.create(
                    api_key=stripe_key(),
                    mode="payment",
                    client_reference_id=company["id"],
                    customer_email=user.get("email"),
                    line_items=[{"quantity": 1, "price_data": {
                        "currency": "eur", "unit_amount": expected_amount_cents(plan_id),
                        "product_data": {"name": label}}}],
                    metadata={"company_id": company["id"], "plan": plan_id},
                    payment_intent_data={"metadata": {"company_id": company["id"], "plan": plan_id}},
                    success_url=f"{base}/planos?checkout=success",
                    cancel_url=f"{base}/planos?checkout=cancel",
                    **extra,
                ))
        except Exception as e:  # erro do Stripe: não expor detalhes; nada foi cobrado, não se repete sozinho
            logger.error("Stripe checkout falhou: %s", type(e).__name__)
            await db.raw.checkout_locks.delete_one({"_id": lock["_id"], "state": "creating"})
            raise HTTPException(status_code=502, detail="Não foi possível iniciar o pagamento. Nada foi cobrado; tente novamente.")
        await db.raw.checkout_attempts.insert_one({
            "session_id": session["id"], "company_id": company["id"], "plan": plan_id,
            "status": "open", "created_at": lock["created_at"], "amount_cents": expected_amount_cents(plan_id)})
        await db.raw.checkout_locks.update_one({"_id": lock["_id"]}, {"$set": {"state": "ready", "session_id": session["id"], "url": session["url"]}})
        await _log_event(company["id"], user, "checkout_started", plan_id, None, {"session": session["id"]})
        return {"url": session["url"], "session_id": session["id"], "resumed": False}

    class CancelCheckoutInput(BaseModel):
        plan_id: Optional[str] = None

    @billing_router.post("/cancel-checkout")
    async def cancel_checkout(input: CancelCheckoutInput, user=Depends(get_current_user)):
        """Cancela a compra em aberto (fecha a sessão no Stripe). Só liberta quando o Stripe confirma."""
        if user.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Apenas o administrador da empresa pode cancelar uma compra")
        company = await _company_for(user)
        flt = {"company_id": company["id"]}
        if input.plan_id:
            flt["plan"] = normalize_plan_name(input.plan_id)
        locks = await db.raw.checkout_locks.find(flt).to_list(5)
        if not locks:
            return {"canceled": [], "pending": []}
        canceled, kept = [], []
        for lock in locks:
            sid = lock.get("session_id")
            outcome = await guard.stripe_close(stripe, stripe_key(), sid) if (sid and payments_enabled()) else ("closed" if not sid and lock.get("state") != "creating" else "unknown")
            if outcome == "closed":
                await guard.release(db.raw, company["id"], lock["plan"], sid, "canceled")
                canceled.append(lock["plan"])
            else:
                state = "paid_pending" if outcome == "paid" else "uncertain"
                await db.raw.checkout_locks.update_one({"_id": lock["_id"]}, {"$set": {"state": state}})
                kept.append(guard._public({**lock, "state": state}))
        if kept:
            raise HTTPException(status_code=409, detail={"code": "cancel_not_confirmed", "pending": kept, "canceled": canceled,
                                "message": "Não foi possível confirmar o cancelamento no Stripe (ou o pagamento já foi concluído). Nada foi cobrado de novo."})
        return {"canceled": canceled, "pending": []}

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

    async def _process_paid_session(session_id, company_id, plan_id, obj, record):
        # idempotência: o índice único em session_id impede dupla ativação em reenvios
        await db.raw.stripe_payments.create_index("session_id", unique=True)
        try:
            await db.raw.stripe_payments.insert_one({**record, "status": "processing"})
        except Exception:
            return {"received": True, "duplicate": True}

        async def review(reason: str, attempt_status: str = "needs_review"):
            await db.raw.stripe_payments.update_one({"session_id": session_id}, {"$set": {"status": "needs_review", "reason": reason}})
            await guard.release(db.raw, company_id, plan_id, session_id, attempt_status)
            logger.error("Webhook Stripe: pagamento %s requer revisão (%s) — nada foi ativado", session_id, reason)
            return {"received": True, "needs_review": True, "reason": reason}

        if obj.get("amount_total") != expected_amount_cents(plan_id) or (obj.get("currency") or "").lower() != "eur":
            return await review("amount_mismatch")
        attempt = await db.raw.checkout_attempts.find_one({"session_id": session_id}, {"_id": 0})
        company = await db.raw.companies.find_one({"id": company_id}, {"subscription": 1}) or {}
        eff = resolve_effective_plan(company.get("subscription"))
        claimed_start = False
        if plan_id == PLAN_START:
            # um só direito de Start por empresa: ativo, ou já reclamado por outra sessão paga
            if eff["activated"]:
                return await review("duplicate_start_payment", "paid_duplicate")
            try:
                await db.raw.entitlement_claims.insert_one({"_id": f"start:{company_id}", "session_id": session_id,
                                                            "at": record["at"]})
                claimed_start = True
            except Exception:
                return await review("duplicate_start_payment", "paid_duplicate")
        elif attempt:
            # extra pago por uma sessão que estava aberta ao mesmo tempo que outro pagamento de extra da mesma empresa
            overlap = await db.raw.stripe_payments.find_one({
                "company_id": company_id, "plan": {"$in": [PLAN_PRO, PLAN_COMPLETE]}, "status": "activated",
                "session_id": {"$ne": session_id}, "activated_at": {"$gt": attempt["created_at"]}})
            if overlap:
                return await review("overlapping_extra_payment", "paid_duplicate")
        from plan_activation import apply_plan_activation
        try:
            await apply_plan_activation(db.raw, company_id, plan_id, None, "stripe", "stripe",
                                        {"stripe_session": session_id})
        except HTTPException as e:
            if claimed_start:
                await db.raw.entitlement_claims.delete_one({"_id": f"start:{company_id}"})
            return await review(str(e.detail))
        await db.raw.stripe_payments.update_one({"session_id": session_id}, {"$set": {"status": "activated", "activated_at": datetime.now(timezone.utc).isoformat()}})
        await guard.release(db.raw, company_id, plan_id, session_id, "paid")
        return {"received": True, "activated": plan_id}

    @billing_router.post("/webhook")
    async def payment_webhook(request: Request, stripe_signature: Optional[str] = Header(None, alias="stripe-signature")):
        """
        Webhook Stripe. Exige SEMPRE assinatura válida (nunca aceita payloads não assinados).
        Ativa o plano só em pagamento confirmado, com valor e moeda iguais aos do servidor, e uma
        única vez por sessão (idempotente).
        """
        if not webhook_secret():
            raise HTTPException(status_code=503, detail="Webhook não configurado")
        payload = await request.body()
        if not stripe_signature:
            raise HTTPException(status_code=400, detail="Assinatura em falta")
        try:
            stripe.Webhook.construct_event(payload, stripe_signature, webhook_secret())  # verifica a assinatura
            event = json.loads(payload)  # o corpo já está autenticado: usar dicts simples
        except Exception:
            raise HTTPException(status_code=400, detail="Assinatura inválida")

        etype = event["type"]
        if etype == "checkout.session.expired":  # sessão fechada/expirada no Stripe: liberta a reserva
            obj = event["data"]["object"]
            md = obj.get("metadata") or {}
            cid, pl = md.get("company_id"), normalize_plan_name(md.get("plan") or "")
            if cid and obj.get("id") and md.get("plan"):
                await guard.release(db.raw, cid, pl, obj["id"], "expired")
            return {"received": True, "released": bool(cid)}
        if etype not in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
            return {"received": True, "ignored": etype}
        obj = event["data"]["object"]
        if obj.get("payment_status") != "paid":
            return {"received": True, "ignored": "not_paid"}
        session_id = obj.get("id")
        md = obj.get("metadata") or {}
        company_id, plan_id = md.get("company_id"), normalize_plan_name(md.get("plan") or "")
        if not session_id or not company_id or plan_id not in (PLAN_START, PLAN_PRO, PLAN_COMPLETE):
            logger.error("Webhook Stripe sem metadados válidos (sessão %s)", session_id)
            return {"received": True, "ignored": "bad_metadata"}
        record = {"session_id": session_id, "company_id": company_id, "plan": plan_id,
                  "amount_total": obj.get("amount_total"), "currency": obj.get("currency"),
                  "at": datetime.now(timezone.utc).isoformat()}
        async with guard.company_lock(company_id):
            return await _process_paid_session(session_id, company_id, plan_id, obj, record)

    @billing_router.post("/create-portal-session")
    async def create_portal_session(request: Request, user=Depends(get_current_user)):
        return {"url": "/planos", "simulated": True,
                "message": "Sem portal de pagamentos: a renovação é manual, feita pela equipa Domus."}

    return billing_router
