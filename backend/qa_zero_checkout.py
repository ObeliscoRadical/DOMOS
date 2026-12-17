"""
Percurso QA separado: Checkout Stripe de 0 € (cupão 100 %, um uso) para o plano Start, numa conta NOVA.

NÃO altera o checkout público nem a validação do webhook público: tem rotas, estado e ramo de webhook próprios
(sessões marcadas com ``metadata.qa_zero == "true"``). Fora deste percurso, um total 0 continua a não ativar nada.

Fluxo (tudo no servidor):
 1. Super Admin cria um token privado aleatório de uso único (``POST /api/superadmin/qa-zero/tokens``): só o SHA-256 fica
    guardado; o token em claro é devolvido uma única vez. Alternativa: hash temporário em ``QA_ZERO_TOKEN_SHA256`` + janela
    ``QA_ZERO_NOT_BEFORE`` / ``QA_ZERO_EXPIRES_AT`` (configuração manual, sem rota de criação).
 2. Diego cria a conta nova (registo normal), faz login e reivindica o token (``POST /api/billing/qa-zero/claim``). A troca
    ``issued -> claimed`` é atómica e fica amarrada a esse utilizador/empresa; só serve uma conta criada DEPOIS da emissão do
    token, sem plano, sem pagamentos, sem reservas e sem demo.
 3. ``POST /api/billing/qa-zero/checkout`` (só a empresa amarrada) cria no servidor o cupão Stripe 100 % / 1 uso / ``once`` e uma
    sessão ``payment`` de 15,90 € com esse cupão, sem e-mail pré-preenchido (o Stripe pede-o na página).
 4. O webhook (já com assinatura + livemode validados) só ativa o Start se tudo coincidir: sessão/tentativa/reserva/cupão/tenant
    gravados, EUR, subtotal 1590, total 0, ``payment_status == no_payment_required`` e desconto verificado no Stripe.
Desligado por omissão: ``QA_ZERO_CHECKOUT_ENABLED`` + configuração Stripe válida (``STRIPE_MODE`` explícito) são necessários.
"""
from datetime import datetime, timezone, timedelta
from typing import Optional
import asyncio
import hashlib
import logging
import os
import re
import secrets
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

import checkout_guard as guard
from entitlements import PLANS_METADATA, PLAN_START, resolve_effective_plan
from stripe_config import stripe_key, config_valid, livemode_ok, TRUE_VALUES

logger = logging.getLogger(__name__)

START_CENTS = 1590
MAX_TTL_HOURS = 72
DEFAULT_TTL_HOURS = 24
MAX_FAILED_CLAIMS_PER_HOUR = 5
HEX64 = re.compile(r"^[0-9a-f]{64}$")


PROCESSOR = None      # definido por create_qa_zero_routers; usado pelo ramo QA do webhook


def enabled() -> bool:
    return (os.environ.get("QA_ZERO_CHECKOUT_ENABLED") or "").strip().lower() in TRUE_VALUES and config_valid()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def hash_token(token: str) -> str:
    return hashlib.sha256((token or "").strip().encode()).hexdigest()


def _env_hashes() -> set:
    raw = os.environ.get("QA_ZERO_TOKEN_SHA256") or ""
    return {h for h in (x.strip().lower() for x in raw.split(",")) if HEX64.match(h)}


def coupon_id_for(token_hash: str) -> str:
    return f"domos-qa-{token_hash[:20]}"


def _off():
    # estado desligado: as rotas fingem não existir (sem pistas sobre o percurso)
    raise HTTPException(status_code=404, detail="Not Found")


def _origin_ok(request: Request) -> bool:
    origin = request.headers.get("origin")
    if origin is None:
        return True        # chamadas sem Origin (curl/servidor) dependem só da sessão autenticada
    allowed = [u.strip().rstrip("/") for u in (os.environ.get("FRONTEND_URL") or "").split(",") if u.strip()]
    return origin.strip().rstrip("/") in allowed


class ClaimInput(BaseModel):
    token: str


class IssueInput(BaseModel):
    ttl_hours: int = DEFAULT_TTL_HOURS
    note: Optional[str] = None


def create_qa_zero_routers(db, get_current_user, stripe):
    raw = db.raw
    router = APIRouter(prefix="/api/billing/qa-zero", tags=["qa-zero"])
    admin_router = APIRouter(prefix="/api/superadmin/qa-zero", tags=["qa-zero-admin"])

    def _user_ok(user):
        if user.get("is_demo"):
            raise HTTPException(status_code=403, detail={"code": "demo_no_purchase", "message": "Uma demonstração não tem compras."})
        if user.get("role") != "admin" or user.get("is_superadmin"):
            raise HTTPException(status_code=403, detail="Apenas o administrador de uma empresa nova pode usar este percurso")

    def _generic_refusal():
        return HTTPException(status_code=403, detail={"code": "qa_zero_refused", "message": "Token inválido, usado ou expirado."})

    # ---------- Super Admin ----------
    async def _require_superadmin(user=Depends(get_current_user)):
        from superadmin import is_superadmin_user
        if not is_superadmin_user(user):
            raise HTTPException(status_code=403, detail="Acesso negado: Requer privilégios de Super Administrador")
        return user

    @admin_router.post("/tokens")
    async def issue_token(input: IssueInput, request: Request, user=Depends(_require_superadmin)):
        if not enabled():
            _off()
        if not _origin_ok(request):
            raise HTTPException(status_code=403, detail="Origem não permitida")
        ttl = max(1, min(int(input.ttl_hours), MAX_TTL_HOURS))
        token = "qz_" + secrets.token_urlsafe(32)
        h = hash_token(token)
        now = _now()
        await raw.qa_zero_tokens.insert_one({
            "_id": h, "state": "issued", "plan": PLAN_START, "source": "superadmin", "issued_at": now.isoformat(),
            "expires_at": (now + timedelta(hours=ttl)).isoformat(), "issued_by": user.get("id"),
            "note": (input.note or "")[:200]})
        logger.info("QA zero: token emitido (id %s…) por Super Admin", h[:8])
        return {"token": token, "token_id": h[:12], "expires_at": (now + timedelta(hours=ttl)).isoformat(),
                "note": "Guarde-o agora: não volta a ser mostrado. Uso único, só para o Start de uma conta nova."}

    @admin_router.post("/tokens/{token_id}/revoke")
    async def revoke_token(token_id: str, user=Depends(_require_superadmin)):
        if not enabled():
            _off()
        res = await raw.qa_zero_tokens.update_many(
            {"_id": {"$regex": f"^{re.escape(token_id)}"}, "state": {"$in": ["issued", "claimed", "session_created"]}},
            {"$set": {"state": "revoked", "revoked_at": _now().isoformat(), "revoked_by": user.get("id")}})
        return {"revoked": res.modified_count}

    @admin_router.get("/tokens")
    async def list_tokens(user=Depends(_require_superadmin)):
        if not enabled():
            _off()
        docs = await raw.qa_zero_tokens.find({}).sort("issued_at", -1).to_list(50)
        return {"tokens": [{"token_id": d["_id"][:12], "state": d.get("state"), "issued_at": d.get("issued_at"),
                            "expires_at": d.get("expires_at"), "company_id": d.get("company_id"),
                            "session_id": d.get("session_id")} for d in docs]}

    # ---------- cliente (conta nova) ----------
    async def _token_doc(h: str) -> Optional[dict]:
        doc = await raw.qa_zero_tokens.find_one({"_id": h})
        if doc or h not in _env_hashes():
            return doc
        nb, ex = os.environ.get("QA_ZERO_NOT_BEFORE"), os.environ.get("QA_ZERO_EXPIRES_AT")
        try:
            datetime.fromisoformat(nb); datetime.fromisoformat(ex)
        except Exception:
            return None            # token por configuração exige janela explícita
        try:
            await raw.qa_zero_tokens.insert_one({"_id": h, "state": "issued", "plan": PLAN_START, "source": "env",
                                                  "issued_at": datetime.fromisoformat(nb).astimezone(timezone.utc).isoformat(),
                                                  "expires_at": datetime.fromisoformat(ex).astimezone(timezone.utc).isoformat()})
        except Exception:
            pass
        return await raw.qa_zero_tokens.find_one({"_id": h})

    async def _failed_recently(user_id: str) -> int:
        since = (_now() - timedelta(hours=1)).isoformat()
        return await raw.qa_zero_failures.count_documents({"user_id": user_id, "at": {"$gt": since}})

    async def _fail(user_id: str):
        await raw.qa_zero_failures.insert_one({"user_id": user_id, "at": _now().isoformat()})
        raise _generic_refusal()

    @router.get("/status")
    async def status(user=Depends(get_current_user)):
        if not enabled():
            return {"enabled": False}
        tok = await raw.qa_zero_tokens.find_one({"company_id": user.get("company_id"), "user_id": user.get("id"),
                                                  "state": {"$in": ["claimed", "session_created", "redeemed"]}})
        return {"enabled": True, "bound": bool(tok), "state": (tok or {}).get("state")}

    @router.post("/claim")
    async def claim(input: ClaimInput, request: Request, user=Depends(get_current_user)):
        if not enabled():
            _off()
        if not _origin_ok(request):
            raise HTTPException(status_code=403, detail="Origem não permitida")
        _user_ok(user)
        uid, cid = user["id"], user.get("company_id")
        if await _failed_recently(uid) >= MAX_FAILED_CLAIMS_PER_HOUR:
            raise HTTPException(status_code=429, detail="Demasiadas tentativas. Tente mais tarde.")
        h = hash_token(input.token)
        tok = await _token_doc(h) if input.token and len(input.token) < 200 else None
        now = _now()
        if not tok or tok.get("state") != "issued" or tok.get("expires_at", "") <= now.isoformat():
            await _fail(uid)
        company = await raw.companies.find_one({"id": cid}, {"_id": 0}) or {}
        udoc = await raw.users.find_one({"email": user.get("email")}, {"_id": 0}) or {}
        eff = resolve_effective_plan(company.get("subscription"))
        brand_new = (
            company and not company.get("is_demo") and not company.get("demo") and not eff["activated"]
            and (company.get("created_at") or "") >= tok["issued_at"] and (udoc.get("created_at") or "") >= tok["issued_at"]
            and (udoc.get("company_access_ids") or [cid]) == [cid]
            and not await raw.stripe_payments.find_one({"company_id": cid})
            and not await raw.checkout_locks.find_one({"company_id": cid})
            and not await raw.checkout_attempts.find_one({"company_id": cid})
            and not await raw.entitlement_claims.find_one({"_id": f"start:{cid}"})
        )
        if not brand_new:
            await _fail(uid)
        # amarração atómica: o primeiro a reivindicar fica com o token; uma empresa/utilizador só se amarra uma vez
        won = await raw.qa_zero_tokens.find_one_and_update(
            {"_id": h, "state": "issued", "expires_at": {"$gt": now.isoformat()}},
            {"$set": {"state": "claimed", "company_id": cid, "user_id": uid, "claimed_at": now.isoformat()}})
        if not won:
            await _fail(uid)
        try:
            await raw.qa_zero_bindings.insert_one({"_id": f"company:{cid}", "token": h})
            await raw.qa_zero_bindings.insert_one({"_id": f"user:{uid}", "token": h})
        except Exception:
            await raw.qa_zero_bindings.delete_many({"token": h})
            await raw.qa_zero_tokens.update_one({"_id": h, "user_id": uid}, {"$set": {"state": "issued"}, "$unset": {"company_id": "", "user_id": "", "claimed_at": ""}})
            await _fail(uid)
        logger.info("QA zero: token %s… amarrado à empresa %s", h[:8], cid)
        return {"claimed": True, "plan": PLAN_START, "next": "POST /api/billing/qa-zero/checkout"}

    async def _ensure_coupon(h: str) -> str:
        cid = coupon_id_for(h)
        key = stripe_key()
        cp = None
        try:
            cp = await asyncio.to_thread(lambda: stripe.Coupon.retrieve(cid, api_key=key))
        except Exception as e:
            if getattr(e, "code", None) != "resource_missing" and type(e).__name__ not in ("InvalidRequestError",):
                raise
        if cp is None:
            cp = await asyncio.to_thread(lambda: stripe.Coupon.create(
                api_key=key, idempotency_key=f"domos-qa-coupon-{h[:20]}", id=cid, percent_off=100, duration="once",
                max_redemptions=1, name="Domos QA Start",
                metadata={"qa_zero": "true", "token": h[:12]}))
        if not _coupon_ok(cp):
            raise RuntimeError("coupon_not_100_once_single_use")
        return cid

    def _coupon_ok(cp) -> bool:
        try:
            return (float(cp["percent_off"]) == 100.0 and cp["max_redemptions"] == 1 and cp["duration"] == "once"
                    and livemode_ok(cp) and int(cp.get("times_redeemed") or 0) <= 1)
        except Exception:
            return False

    @router.post("/checkout")
    async def checkout(request: Request, user=Depends(get_current_user)):
        if not enabled():
            _off()
        if not _origin_ok(request):
            raise HTTPException(status_code=403, detail="Origem não permitida")
        _user_ok(user)
        cid = user.get("company_id")
        now = _now().isoformat()
        tok = await raw.qa_zero_tokens.find_one({"company_id": cid, "user_id": user["id"], "state": {"$in": ["claimed", "session_created"]},
                                                  "expires_at": {"$gt": now}})
        bind = await raw.qa_zero_bindings.find_one({"_id": f"company:{cid}"})
        if not tok or not bind or bind.get("token") != tok["_id"]:
            raise _generic_refusal()
        company = await raw.companies.find_one({"id": cid}, {"_id": 0}) or {}
        if not company or company.get("is_demo") or company.get("demo"):
            raise HTTPException(status_code=403, detail={"code": "demo_no_purchase", "message": "Uma demonstração não tem compras."})
        if resolve_effective_plan(company.get("subscription"))["activated"]:
            raise HTTPException(status_code=400, detail="O Domus Start já está ativo (pagamento único).")
        base = (os.environ.get("FRONTEND_URL") or "").split(",")[0].strip().rstrip("/")
        if not base.startswith("http"):
            raise HTTPException(status_code=503, detail="FRONTEND_URL não está configurado no servidor.")
        h = tok["_id"]
        mode, lock = await guard.acquire(raw, stripe, stripe_key(), cid, PLAN_START)
        if mode == "block":
            raise HTTPException(status_code=409, detail={"code": lock["code"], "message": lock["detail"], "pending": lock["pending"]})
        if mode == "resume":
            return {"url": lock["url"], "session_id": lock["session_id"], "resumed": True}
        attempt_id = lock["attempt_id"]
        try:
            coupon_id = await _ensure_coupon(h)
        except Exception as e:
            logger.error("QA zero: cupão não preparado (%s)", type(e).__name__)
            await guard.release(raw, cid, PLAN_START, None, "rejected", attempt_id)
            raise HTTPException(status_code=502, detail="Não foi possível preparar o cupão. Nada foi cobrado.")
        meta = {"company_id": cid, "plan": PLAN_START, "attempt_id": attempt_id, "qa_zero": "true", "qa_token": h[:12]}
        params = {
            "mode": "payment",
            "client_reference_id": cid,
            "line_items": [{"quantity": 1, "price_data": {"currency": "eur", "unit_amount": START_CENTS,
                                                          "product_data": {"name": PLANS_METADATA[PLAN_START]["name"]}}}],
            "discounts": [{"coupon": coupon_id}],
            "metadata": meta,
            "success_url": f"{base}/?checkout=success",
            "cancel_url": f"{base}/?checkout=cancel",
        }
        idem = f"domos-qa-checkout-{attempt_id}"
        try:
            await raw.checkout_attempts.insert_one({"attempt_id": attempt_id, "session_id": None, "company_id": cid, "plan": PLAN_START,
                                                    "status": "creating", "created_at": lock["created_at"], "amount_cents": 0,
                                                    "subtotal_cents": START_CENTS, "qa_zero": True, "coupon_id": coupon_id,
                                                    "token_id": h, "idempotency_key": idem, "params": params})
        except Exception:
            await raw.checkout_locks.delete_one({"_id": lock["_id"], "attempt_id": attempt_id})
            raise HTTPException(status_code=503, detail="Não foi possível iniciar o pagamento. Nada foi cobrado; tente novamente.")
        guard._INFLIGHT.add(attempt_id)
        try:
            session = await guard.create_session(stripe, stripe_key(), params, idem)
        except Exception as e:
            kind = guard.classify_error(e)
            logger.error("QA zero: Stripe checkout falhou (%s, %s)", type(e).__name__, kind)
            if kind == "definitive":
                await guard.release(raw, cid, PLAN_START, None, "rejected", attempt_id)
                raise HTTPException(status_code=502, detail="O pagamento não pôde ser iniciado (pedido recusado). Nada foi cobrado.")
            await guard.mark(raw, lock, "creating", "create_indeterminate", user.get("email") or "qa", error=type(e).__name__)
            raise HTTPException(status_code=409, detail={"code": "checkout_creation_unconfirmed", "pending": guard._public({**lock, "state": "creating"}),
                                "message": "Não foi possível confirmar se a sessão chegou a ser criada. Volte a verificar daqui a pouco."})
        finally:
            guard._INFLIGHT.discard(attempt_id)
        try:
            await guard.save_session(raw, lock["_id"], attempt_id, session)
            await raw.qa_zero_tokens.update_one({"_id": h}, {"$set": {"state": "session_created", "session_id": session["id"],
                                                                      "coupon_id": coupon_id, "attempt_id": attempt_id}})
        except Exception as e:
            logger.error("QA zero: sessão criada mas retorno não gravado (%s)", type(e).__name__)
            try:
                await raw.checkout_locks.update_one({"_id": lock["_id"], "attempt_id": attempt_id}, {"$set": {"unresolved": True}})
            except Exception:
                pass
            raise HTTPException(status_code=503, detail={"code": "checkout_result_not_saved", "message": "A sessão foi preparada mas não ficou registada. Volte a verificar daqui a pouco."})
        return {"url": session["url"], "session_id": session["id"], "resumed": False}

    # ---------- webhook (ramo QA; chamado por billing.py depois de assinatura e livemode) ----------
    async def process_completed(event: dict) -> dict:
        obj = event["data"]["object"]
        sid = obj.get("id")
        md = obj.get("metadata") or {}
        if not enabled():
            logger.error("Webhook QA zero ignorado: percurso desligado (sessão %s)", sid)
            return {"received": True, "ignored": "qa_zero_disabled"}
        cid = md.get("company_id")
        if not sid or not cid:
            return {"received": True, "ignored": "bad_metadata"}
        async with guard.company_lock(cid):
            rec = {"session_id": sid, "company_id": cid, "plan": PLAN_START, "qa_zero": True,
                   "amount_total": obj.get("amount_total"), "currency": obj.get("currency"), "at": _now().isoformat()}
            await raw.stripe_payments.create_index("session_id", unique=True)
            try:
                await raw.stripe_payments.insert_one({**rec, "status": "processing"})
            except Exception:
                return {"received": True, "duplicate": True}
            tok = await raw.qa_zero_tokens.find_one({"session_id": sid})
            attempt = await raw.checkout_attempts.find_one({"session_id": sid}, {"_id": 0})

            async def review(reason: str):
                await raw.stripe_payments.update_one({"session_id": sid}, {"$set": {"status": "needs_review", "reason": reason}})
                if tok:
                    await raw.qa_zero_tokens.update_one({"_id": tok["_id"]}, {"$set": {"state": "needs_review", "reason": reason}})
                await guard.release(raw, cid, PLAN_START, sid, "needs_review", md.get("attempt_id"))
                logger.error("Webhook QA zero: sessão %s requer revisão (%s) — nada foi ativado", sid, reason)
                return {"received": True, "needs_review": True, "reason": reason}

            if not tok or tok.get("state") != "session_created":
                return await review("unknown_or_unusable_token")
            if tok.get("company_id") != cid or md.get("plan") != PLAN_START or md.get("qa_token") != tok["_id"][:12]:
                return await review("tenant_or_plan_mismatch")
            if not attempt or not attempt.get("qa_zero") or attempt.get("company_id") != cid or attempt.get("coupon_id") != tok.get("coupon_id") \
                    or md.get("attempt_id") != attempt.get("attempt_id"):
                return await review("attempt_mismatch")
            lock = await raw.checkout_locks.find_one({"_id": guard.lock_id(cid, PLAN_START)})
            if not lock or lock.get("session_id") != sid:
                return await review("reservation_mismatch")
            if obj.get("client_reference_id") != cid:
                return await review("client_reference_mismatch")
            if (obj.get("currency") or "").lower() != "eur" or obj.get("amount_subtotal") != START_CENTS or obj.get("amount_total") != 0 \
                    or obj.get("payment_status") != "no_payment_required":
                return await review("amount_or_status_mismatch")
            # prova no Stripe (fonte autoritativa): sessão, desconto aplicado e cupão 100 % / 1 uso
            try:
                s2 = await asyncio.to_thread(lambda: stripe.checkout.Session.retrieve(
                    sid, expand=["total_details.breakdown"], api_key=stripe_key()))
                cp = await asyncio.to_thread(lambda: stripe.Coupon.retrieve(tok["coupon_id"], api_key=stripe_key()))
            except Exception as e:
                await raw.stripe_payments.delete_one({"session_id": sid, "status": "processing"})   # permite novo envio do Stripe
                logger.error("Webhook QA zero: não foi possível verificar no Stripe (%s)", type(e).__name__)
                raise HTTPException(status_code=503, detail="Verificação no Stripe indisponível; será reenviado.")
            try:
                discs = ((s2.get("total_details") or {}).get("breakdown") or {}).get("discounts") or []
                applied = [d for d in discs if (((d.get("discount") or {}).get("coupon") or {}).get("id") == tok["coupon_id"])
                           and d.get("amount") == START_CENTS]
                s_ok = (livemode_ok(s2) and s2.get("payment_status") == "no_payment_required" and s2.get("amount_total") == 0
                        and s2.get("amount_subtotal") == START_CENTS and (s2.get("currency") or "").lower() == "eur"
                        and (s2.get("metadata") or {}).get("qa_zero") == "true")
            except Exception:
                applied, s_ok = [], False
            if not s_ok or len(applied) != 1 or not _coupon_ok(cp):
                return await review("stripe_verification_failed")
            company = await raw.companies.find_one({"id": cid}, {"subscription": 1, "is_demo": 1, "demo": 1}) or {}
            if company.get("is_demo") or company.get("demo"):
                return await review("demo_company")
            if resolve_effective_plan(company.get("subscription"))["activated"]:
                return await review("already_activated")
            try:
                await raw.entitlement_claims.insert_one({"_id": f"start:{cid}", "session_id": sid, "at": rec["at"]})
            except Exception:
                return await review("duplicate_start_payment")
            from plan_activation import apply_plan_activation
            try:
                await apply_plan_activation(raw, cid, PLAN_START, None, "stripe_qa_zero", "qa_zero_live",
                                            {"stripe_session": sid, "qa_token": tok["_id"][:12]})
            except HTTPException as e:
                await raw.entitlement_claims.delete_one({"_id": f"start:{cid}"})
                return await review(str(e.detail))
            await raw.stripe_payments.update_one({"session_id": sid}, {"$set": {"status": "activated", "activated_at": _now().isoformat()}})
            await raw.qa_zero_tokens.update_one({"_id": tok["_id"]}, {"$set": {"state": "redeemed", "redeemed_at": _now().isoformat()}})
            await guard.release(raw, cid, PLAN_START, sid, "paid", md.get("attempt_id"))
            return {"received": True, "activated": PLAN_START, "qa_zero": True}

    global PROCESSOR
    PROCESSOR = process_completed
    return router, admin_router
