"""
Planos & Subscrição — Domus (2026).

Modelo: Start 15,90 € (uma única vez) · Pro 14,90 € / 30 dias · Complete 29,90 € / 30 dias.
Renovação MANUAL: não há renovação automática nem cobrança recorrente.

Pagamento com Stripe (Checkout, modo "payment", sem subscrições): cada compra/renovação é um
pagamento único que o webhook ASSINADO confirma. Só então o servidor ativa o plano (Start: sem
expiração; Pro/Complete: +30 dias). Os preços vêm sempre do servidor, nunca do cliente.
Sem CHECKOUT_ENABLED (por omissão) ou sem STRIPE_MODE/chave/segredo coerentes, novas compras ficam indisponíveis (503) e a ativação manual pelo Super Admin continua.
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
import sandbox_coupons

logger = logging.getLogger(__name__)


from stripe_config import (  # noqa: E402
    stripe_key, webhook_secret, configured_mode, config_valid, new_checkouts_open, livemode_ok,
)


def payments_enabled() -> bool:
    """Capacidade de CONFIRMAR e RECONCILIAR pagamentos (chaves + modo explícito coerente). Não abre compras novas."""
    return config_valid()


def new_checkouts_enabled() -> bool:
    """Abre NOVAS compras: exige CHECKOUT_ENABLED explícito (desligado por omissão) e configuração válida."""
    return new_checkouts_open()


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
    coupon_code: Optional[str] = None      # SÓ sandbox local (sandbox_coupons.active()); em qualquer outro ambiente é recusado


class ActivationRequestInput(BaseModel):
    plan_id: str
    note: Optional[str] = None


class DowngradeInput(BaseModel):
    target_plan: str = PLAN_START
    reason: Optional[str] = None


def _refuse_demo(user):
    """Uma conta de demonstração nunca contrata, ativa, pede ativação, abre checkout nem altera plano: bloqueio do servidor,
    antes de qualquer outra regra e independente de CHECKOUT_ENABLED."""
    if (user or {}).get("is_demo"):
        raise HTTPException(status_code=403, detail={"code": "demo_no_purchase", "message": "Uma demonstração não tem compras."})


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
            "online_payments_enabled": new_checkouts_enabled(),      # há botão de compra nova
            "sandbox_coupons": sandbox_coupons.active(),              # SÓ sandbox local isolado; falso em qualquer outro ambiente
            "payments_reconciliation_enabled": payments_enabled(),    # verificar/cancelar compras já iniciadas
            "activation": "stripe" if new_checkouts_enabled() else "administrative",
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
            "online_payments_enabled": new_checkouts_enabled(),
            "payments_reconciliation_enabled": payments_enabled(),
            "pending_checkouts": await guard.pending_for_company(db.raw, company["id"]),
        }

    @billing_router.get("/entitlements")
    async def get_entitlements_endpoint(user=Depends(get_current_user)):
        company = await _company_for(user)
        return get_plan_entitlements(company.get("subscription"))

    @billing_router.post("/track")
    async def track_event(input: TrackEventInput, user=Depends(get_current_user)):
        if user.get("is_demo"):
            return {"success": True, "ignored": True}      # sem telemetria comercial de demonstrações
        await _log_event(user.get("company_id"), user, input.event_name[:60], input.target_plan,
                         input.source_feature, input.metadata)
        return {"success": True}

    @billing_router.post("/request-activation")
    async def request_activation(input: ActivationRequestInput, user=Depends(get_current_user)):
        """Regista (apenas) o pedido de ativação. Não cobra, não envia emails, não contacta ninguém."""
        _refuse_demo(user)
        if user.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Apenas o administrador da empresa pode pedir a ativação")
        plan_id = normalize_plan_name(input.plan_id)
        if plan_id not in (PLAN_START, PLAN_PRO, PLAN_COMPLETE):
            raise HTTPException(status_code=400, detail="Plano inválido")
        company = await _company_for(user)
        if company.get("is_demo"):
            raise HTTPException(status_code=403, detail={"code": "demo_no_purchase", "message": "Uma demonstração não tem compras."})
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
        _refuse_demo(user)
        if user.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Apenas o administrador da empresa pode comprar um plano")
        if not new_checkouts_enabled():
            raise HTTPException(status_code=503, detail={"code": "new_checkouts_disabled",
                                "message": "Os pagamentos online não estão disponíveis neste momento."})
        plan_id = normalize_plan_name(input.plan_id)
        if plan_id not in (PLAN_START, PLAN_PRO, PLAN_COMPLETE):
            raise HTTPException(status_code=400, detail="Plano inválido")
        company = await _company_for(user)
        if company.get("is_demo"):
            raise HTTPException(status_code=403, detail={"code": "demo_no_purchase", "message": "Uma demonstração não tem compras."})
        eff = resolve_effective_plan(company.get("subscription"))
        if plan_id == PLAN_START and eff["activated"]:
            raise HTTPException(status_code=400, detail="O Domus Start já está ativo (pagamento único).")
        if plan_id != PLAN_START and not eff["activated"]:
            raise HTTPException(status_code=400, detail="Ative primeiro o Domus Start (pagamento único).")
        coupon_code = (input.coupon_code or "").strip()
        if coupon_code and not sandbox_coupons.active():     # fora do sandbox local isolado não existem códigos: nada é reservado nem enviado ao Stripe
            raise HTTPException(status_code=400, detail={"code": "coupon_not_supported", "message": "Códigos promocionais não são aceites."})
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
        # Identidade estável da tentativa: chave de idempotência + parâmetros exatos, GRAVADOS antes de chamar o Stripe.
        attempt_id = lock["attempt_id"]
        coupon_doc, stripe_coupon_id = None, None
        if coupon_code:      # sandbox: código do plano certo, disponível, reservado atomicamente (uso único)
            coupon_doc = await sandbox_coupons.reserve(db.raw, coupon_code, plan_id, company["id"])
            if not coupon_doc:
                await guard.release(db.raw, company["id"], plan_id, None, "rejected", attempt_id)
                raise HTTPException(status_code=400, detail={"code": "coupon_invalid", "message": "Código inválido, já usado ou de outro plano."})
            try:
                cp = await asyncio.to_thread(lambda: stripe.Coupon.create(
                    api_key=stripe_key(), idempotency_key=f"domos-sbx-coupon-{attempt_id}", percent_off=100, duration="once", max_redemptions=1,
                    name=f"DOMOS sandbox {plan_id}", metadata={"sandbox": "true", "plan": plan_id}))
                stripe_coupon_id = cp["id"]
            except Exception as e:
                logger.error("Cupão sandbox não criado (%s)", type(e).__name__)
                await sandbox_coupons.give_back(db.raw, coupon_doc["_id"])
                await guard.release(db.raw, company["id"], plan_id, None, "rejected", attempt_id)
                raise HTTPException(status_code=502, detail="Não foi possível preparar o cupão de teste. Nada foi cobrado.")
        params = {
            "mode": "payment",
            "client_reference_id": company["id"],
            "customer_email": user.get("email"),
            "line_items": [{"quantity": 1, "price_data": {
                "currency": "eur", "unit_amount": expected_amount_cents(plan_id),
                "product_data": {"name": label}}}],
            "metadata": {"company_id": company["id"], "plan": plan_id, "attempt_id": attempt_id},
            "payment_intent_data": {"metadata": {"company_id": company["id"], "plan": plan_id, "attempt_id": attempt_id}},
            "success_url": f"{base}/?checkout=success",
            "cancel_url": f"{base}/?checkout=cancel",
        }
        if coupon_doc:       # total zero só por cupão sandbox; sem payment_intent_data (não há PaymentIntent com total 0)
            params["discounts"] = [{"coupon": stripe_coupon_id}]
            params["metadata"]["sandbox_coupon"] = "true"
            params.pop("payment_intent_data", None)
        idem_key = f"domus-checkout-{attempt_id}"
        try:
            await db.raw.checkout_attempts.insert_one({
                "attempt_id": attempt_id, "session_id": None, "company_id": company["id"], "plan": plan_id,
                "status": "creating", "created_at": lock["created_at"], "amount_cents": expected_amount_cents(plan_id),
                "idempotency_key": idem_key, "params": params})
        except Exception as e:  # nada foi enviado ao Stripe: pode libertar com segurança
            logger.error("Não foi possível gravar a tentativa de checkout (%s)", type(e).__name__)
            await db.raw.checkout_locks.delete_one({"_id": lock["_id"], "attempt_id": attempt_id})
            if coupon_doc:
                await sandbox_coupons.give_back(db.raw, coupon_doc["_id"])
            raise HTTPException(status_code=503, detail="Não foi possível iniciar o pagamento. Nada foi cobrado; tente novamente.")
        guard._INFLIGHT.add(attempt_id)
        try:
            session = await guard.create_session(stripe, stripe_key(), params, idem_key)
        except Exception as e:
            kind = guard.classify_error(e)
            logger.error("Stripe checkout falhou (%s, %s)", type(e).__name__, kind)
            if kind == "definitive":   # o Stripe recusou o pedido: nada foi criado
                if coupon_doc:
                    await sandbox_coupons.give_back(db.raw, coupon_doc["_id"])
                await guard.release(db.raw, company["id"], plan_id, None, "rejected", attempt_id)
                raise HTTPException(status_code=502, detail="O pagamento não pôde ser iniciado (pedido recusado). Nada foi cobrado.")
            # resultado indeterminado: a sessão pode existir. Reserva e tentativa ficam; nunca se abre outra sozinho.
            await guard.mark(db.raw, lock, "creating", "create_indeterminate", user.get("email") or "cliente", error=type(e).__name__)
            raise HTTPException(status_code=409, detail={"code": "checkout_creation_unconfirmed", "pending": guard._public({**lock, "state": "creating"}),
                                "message": "Não foi possível confirmar se o pagamento chegou a ser criado. Não foi iniciada nenhuma nova cobrança; volte a verificar daqui a pouco."})
        finally:
            guard._INFLIGHT.discard(attempt_id)
        if coupon_doc:       # liga o código à sessão criada (o webhook só aceita total zero para a sessão reservada)
            try:
                await sandbox_coupons.attach_session(db.raw, coupon_doc["_id"], session["id"], stripe_coupon_id)
            except Exception as e:
                logger.error("Cupão sandbox não ligado à sessão (%s)", type(e).__name__)
        try:
            await guard.save_session(db.raw, lock["_id"], attempt_id, session)
        except Exception as e:  # a sessão existe no Stripe mas o retorno não ficou gravado: reconciliar, não duplicar
            logger.error("Sessão criada mas retorno não gravado (%s)", type(e).__name__)
            try:   # marca já como a reconciliar (se a gravação continuar a falhar, a reserva e a tentativa ficam na mesma)
                await db.raw.checkout_locks.update_one({"_id": lock["_id"], "attempt_id": attempt_id}, {"$set": {"unresolved": True}})
            except Exception:
                pass
            raise HTTPException(status_code=503, detail={"code": "checkout_result_not_saved", "pending": guard._public({**lock, "state": "creating"}),
                                "message": "O pagamento foi preparado mas não ficou registado. Não foi iniciada nenhuma nova cobrança; volte a verificar daqui a pouco."})
        await _log_event(company["id"], user, "checkout_started", plan_id, None, {"session": session["id"]})
        return {"url": session["url"], "session_id": session["id"], "resumed": False}

    class CancelCheckoutInput(BaseModel):
        plan_id: Optional[str] = None

    async def _locks_for(user, plan_id):
        company = await _company_for(user)
        flt = {"company_id": company["id"]}
        if plan_id:
            flt["plan"] = normalize_plan_name(plan_id)
        return company, await db.raw.checkout_locks.find(flt).to_list(5)

    @billing_router.post("/cancel-checkout")
    async def cancel_checkout(input: CancelCheckoutInput, user=Depends(get_current_user)):
        """Cancela a compra em aberto. Só liberta com PROVA positiva (o Stripe confirma a sessão expirada/fechada)."""
        _refuse_demo(user)
        if user.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Apenas o administrador da empresa pode cancelar uma compra")
        company, locks = await _locks_for(user, input.plan_id)
        if not locks:
            return {"canceled": [], "pending": []}
        actor = user.get("email") or "cliente"
        canceled, kept = [], []
        for lock in locks:
            if lock.get("state") == "creating" and lock.get("attempt_id") in guard._INFLIGHT:
                kept.append(guard._public(lock)); continue          # a criar agora neste processo: não cancelar a meio
            if not payments_enabled():
                kept.append(guard._public(lock)); continue
            if lock.get("state") == "creating" or not lock.get("session_id"):
                # sem session_id NÃO é «fechada»: reconciliar primeiro (replay idempotente / procura)
                outcome, lock2 = await guard.reconcile(db.raw, stripe, stripe_key(), lock, actor)
                if outcome == "released":
                    canceled.append(lock["plan"]); continue
                if outcome in ("unresolved", "paid"):
                    kept.append(guard._public(lock2 or lock)); continue
                lock = lock2 or lock
            verdict, detail = await guard.check_session(stripe, stripe_key(), lock["session_id"], close=True)
            if verdict == "terminal_unpaid":
                await guard.release(db.raw, company["id"], lock["plan"], lock["session_id"], "canceled", lock.get("attempt_id"), actor)
                canceled.append(lock["plan"])
            else:
                await guard.mark(db.raw, lock, "paid_pending" if verdict == "paid_pending" else "uncertain", f"cancel_{verdict}", actor, **detail)
                kept.append(guard._public(await db.raw.checkout_locks.find_one({"_id": lock["_id"]}) or lock))
        if kept:
            raise HTTPException(status_code=409, detail={"code": "cancel_not_confirmed", "pending": kept, "canceled": canceled,
                                "message": "Não foi possível confirmar o cancelamento no Stripe (ou o pagamento já foi concluído). A compra continua reservada e nada foi cobrado de novo."})
        return {"canceled": canceled, "pending": []}

    @billing_router.post("/verify-checkout")
    async def verify_checkout(input: CancelCheckoutInput, user=Depends(get_current_user)):
        """
        «Verificar de novo»: reconcilia a compra em aberto SEM abrir outra. Cada verificação fica em
        ``checkout_audit`` e em ``last_check``. Só prova positiva (sessão expirada/rejeição definitiva) a liberta.
        """
        _refuse_demo(user)
        if user.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Apenas o administrador da empresa pode verificar uma compra")
        if not payments_enabled():
            raise HTTPException(status_code=503, detail="Os pagamentos online não estão disponíveis neste momento.")
        company, locks = await _locks_for(user, input.plan_id)
        actor = user.get("email") or "cliente"
        results = []
        for lock in locks:
            outcome, _ = await guard.verify(db.raw, stripe, stripe_key(), lock, actor)
            results.append({"plan": lock["plan"], "outcome": outcome})
        pending = await guard.pending_for_company(db.raw, company["id"])
        return {"results": results, "pending": pending, "can_buy": not pending}

    @billing_router.post("/downgrade")
    async def request_downgrade(input: DowngradeInput, user=Depends(get_current_user)):
        """
        Passa a empresa de Pro/Complete para Start. Só administrador da empresa; só para Start;
        nunca ativa nada (um upgrade por este caminho é impossível). Os dados são sempre conservados.
        """
        _refuse_demo(user)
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

    async def _process_paid_session(session_id, company_id, plan_id, obj, record, zero_total=False):
        # idempotência: o índice único em session_id impede dupla ativação em reenvios
        await db.raw.stripe_payments.create_index("session_id", unique=True)
        try:
            await db.raw.stripe_payments.insert_one({**record, "status": "processing"})
        except Exception:
            return {"received": True, "duplicate": True}

        attempt_id = (obj.get("metadata") or {}).get("attempt_id")

        async def review(reason: str, attempt_status: str = "needs_review"):
            await db.raw.stripe_payments.update_one({"session_id": session_id}, {"$set": {"status": "needs_review", "reason": reason}})
            await guard.release(db.raw, company_id, plan_id, session_id, attempt_status, attempt_id)
            logger.error("Webhook Stripe: pagamento %s requer revisão (%s) — nada foi ativado", session_id, reason)
            return {"received": True, "needs_review": True, "reason": reason}

        # total zero SÓ para cupão sandbox já confirmado (sandbox_coupons.confirm_zero_total); em qualquer outro caso o valor tem de ser o do plano
        expected_total = 0 if zero_total else expected_amount_cents(plan_id)
        if obj.get("amount_total") != expected_total or (obj.get("currency") or "").lower() != "eur":
            return await review("amount_mismatch")
        attempt = await db.raw.checkout_attempts.find_one({"session_id": session_id}, {"_id": 0})
        if not attempt and attempt_id:   # o retorno da criação nunca foi gravado: o pagamento identifica a tentativa
            attempt = await db.raw.checkout_attempts.find_one({"attempt_id": attempt_id}, {"_id": 0})
            if attempt:
                await db.raw.checkout_attempts.update_one({"attempt_id": attempt_id}, {"$set": {"session_id": session_id}})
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
        await guard.release(db.raw, company_id, plan_id, session_id, "paid", attempt_id)
        return {"received": True, "activated": plan_id}

    @billing_router.post("/webhook")
    async def payment_webhook(request: Request, stripe_signature: Optional[str] = Header(None, alias="stripe-signature")):
        """
        Webhook Stripe. Exige SEMPRE assinatura válida (nunca aceita payloads não assinados).
        Ativa o plano só em pagamento confirmado, com valor e moeda iguais aos do servidor, e uma
        única vez por sessão (idempotente).
        """
        if not webhook_secret() or not config_valid():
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
        if not livemode_ok(event):   # evento de outro modo (ou sem modo): nada é processado
            logger.error("Webhook Stripe recusado: modo do evento não corresponde ao STRIPE_MODE configurado (%s)", etype)
            raise HTTPException(status_code=400, detail="Modo Stripe do evento não corresponde à configuração")
        if etype.startswith("checkout.session.") and not livemode_ok(event["data"]["object"]):
            logger.error("Webhook Stripe recusado: modo da sessão não corresponde ao STRIPE_MODE configurado (%s)", etype)
            raise HTTPException(status_code=400, detail="Modo Stripe da sessão não corresponde à configuração")
        if etype == "checkout.session.expired":  # sessão fechada/expirada no Stripe: liberta a reserva
            obj = event["data"]["object"]
            md = obj.get("metadata") or {}
            if md.get("domos_diagnostic") == "true":   # sessão do diagnóstico de execução única (stripe_diagnostic.py): só regista a entrega
                import stripe_diagnostic                # (sem company_id/plan: nunca toca em planos nem reservas)
                return {"received": True, "diagnostic": await stripe_diagnostic.record_expired_event(db.raw, event)}
            cid, pl = md.get("company_id"), normalize_plan_name(md.get("plan") or "")
            if cid and obj.get("id") and md.get("plan"):
                await guard.release(db.raw, cid, pl, obj["id"], "expired", md.get("attempt_id"), "webhook:checkout.session.expired")
            return {"received": True, "released": bool(cid)}
        if etype not in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
            return {"received": True, "ignored": etype}
        obj = event["data"]["object"]
        # cupão sandbox (100 %): só com a porta sandbox ativa; fora dela o total zero NUNCA é aceite (segue o caminho normal: não pago/valor errado)
        coupon_route = bool((obj.get("metadata") or {}).get("sandbox_coupon") == "true" and sandbox_coupons.active()
                            and obj.get("payment_status") in ("paid", "no_payment_required"))
        if obj.get("payment_status") != "paid" and not coupon_route:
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
        if coupon_route:
            if await db.raw.stripe_payments.find_one({"session_id": session_id}, {"_id": 1}):
                return {"received": True, "duplicate": True}
            if not await sandbox_coupons.confirm_zero_total(db.raw, obj, plan_id, company_id, expected_amount_cents(plan_id)):
                logger.error("Webhook Stripe: sessão com cupão sandbox não confirmada (%s) — nada foi ativado", session_id)
                return {"received": True, "ignored": "coupon_not_confirmed"}
            record["sandbox_coupon"] = True
        async with guard.company_lock(company_id):
            return await _process_paid_session(session_id, company_id, plan_id, obj, record, zero_total=coupon_route)

    @billing_router.post("/create-portal-session")
    async def create_portal_session(request: Request, user=Depends(get_current_user)):
        _refuse_demo(user)
        return {"url": "/planos", "simulated": True,
                "message": "Sem portal de pagamentos: a renovação é manual, feita pela equipa Domus."}

    return billing_router
