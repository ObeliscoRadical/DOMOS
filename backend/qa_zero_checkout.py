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
    gravados, EUR, subtotal 1590, total 0, estado gratuito confirmado e desconto verificado no Stripe.
Desligado por omissão: ``QA_ZERO_CHECKOUT_ENABLED`` + configuração Stripe válida (``STRIPE_MODE`` explícito) são necessários.
"""
from datetime import datetime, timezone, timedelta
from typing import Optional
import asyncio
import functools
import hashlib
import logging
import os
import re
import secrets
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from pymongo.errors import DuplicateKeyError, PyMongoError

import checkout_guard as guard
from entitlements import PLANS_METADATA, PLAN_START, resolve_effective_plan
from stripe_config import stripe_key, config_valid, livemode_ok, TRUE_VALUES

logger = logging.getLogger(__name__)

START_CENTS = 1590
MIN_SESSION_MINUTES = 30            # mínimo do Stripe para expires_at
MIN_TOKEN_REMAINING_MINUTES = 35    # abaixo disto não se abre checkout (a sessão tem de caber na validade do token)
MAX_SESSION_MINUTES = 120
STALE_PROCESSING_SECONDS = 120      # registo «processing» mais velho que isto é considerado interrompido
LIVE_STATES = ["issued", "claimed", "session_created"]     # estados em que revogar/expirar ainda trava tudo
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


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _parse(iso: str) -> datetime:
    return datetime.fromisoformat(iso).astimezone(timezone.utc)


def _db503(fn):
    """Falha transitória da base de dados → 503 (o cliente/Stripe repete); nunca é tratada como «duplicado» ou «recusado»."""
    @functools.wraps(fn)
    async def wrapper(*a, **k):
        try:
            return await fn(*a, **k)
        except PyMongoError as e:
            logger.error("QA zero: base de dados indisponível (%s)", type(e).__name__)
            raise HTTPException(status_code=503, detail="Serviço temporariamente indisponível. Tente novamente.")
    return wrapper


def _plain(x):
    """
    Converte (em profundidade) objetos do SDK stripe para dict/list puros ANTES de validar. SDK fixado 14.4.1: StripeObject é subclasse de dict
    (``.get`` existe mas está deprecado) e ``to_dict()`` NÃO converte os itens de listas (ficam ``Discount``); SDK ≥ 15/17: já não é dict (sem ``.get``).
    """
    if hasattr(x, "to_dict"):
        x = x.to_dict()
    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_plain(i) for i in x]
    return x


def _cid(x):
    """Id de um coupon dado como string (id) ou objeto expandido."""
    if isinstance(x, str):
        return x
    try:
        v = x["id"]
        return v if isinstance(v, str) else None
    except Exception:
        return None


def discount_coupon_id(disc):
    """
    Cupão de um objeto Discount. API atual (SDK ≥ 2025-09, p.ex. 2026-11-18): ``discount.source = {type: "coupon", coupon: <id|objeto>}``.
    API legada (eventos de endpoints com versão antiga): ``discount.coupon``. Aceita os dois; outro formato → None.
    """
    try:
        src = disc["source"]
        if src and src["type"] == "coupon":
            c = _cid(src["coupon"])
            if c:
                return c
    except Exception:
        pass
    try:
        return _cid(disc["coupon"])
    except Exception:
        return None


def _completed_zero_status(session: dict) -> bool:
    # Stripe's signed event and retrieved object may report "paid" for a
    # free Checkout; only accept that label on a complete payment session.
    status = session.get("payment_status")
    return status == "no_payment_required" or (
        status == "paid" and session.get("mode") == "payment" and session.get("status") == "complete"
    )


def session_zero_ok(sess, coupon_id: str, need_breakdown: bool) -> bool:
    """
    A sessão devolvida PELO STRIPE é de 0 € com o nosso cupão: EUR, subtotal 1590, total 0, desconto 1590 e (na verificação
    completa) ``total_details.breakdown.discounts`` com exatamente um desconto = o nosso cupão. ``discounts`` da sessão, se vier,
    tem de ser só o nosso cupão (sem código promocional).
    """
    try:
        if (sess.get("currency") or "").lower() != "eur" or sess.get("amount_subtotal") != START_CENTS or sess.get("amount_total") != 0:
            return False
        td = sess.get("total_details") or {}
        if td.get("amount_discount") != START_CENTS:
            return False
        sd = sess.get("discounts")
        if sd:
            if len(sd) != 1 or _cid(sd[0].get("coupon")) != coupon_id or sd[0].get("promotion_code"):
                return False
        if need_breakdown:
            discs = (td.get("breakdown") or {}).get("discounts") or []
            if len(discs) != 1 or discs[0].get("amount") != START_CENTS or discount_coupon_id(discs[0].get("discount")) != coupon_id:
                return False
        return True
    except Exception:
        return False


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

    async def _expire_session(sid: str) -> bool:
        """Expira a sessão no Stripe (nada a pagar depois de revogada/expirada). True se o Stripe confirmou."""
        try:
            await asyncio.to_thread(lambda: stripe.checkout.Session.expire(sid, api_key=stripe_key()))
            return True
        except Exception as e:      # o resultado é reportado; a ativação continua barrada pelo estado do token
            logger.error("QA zero: não foi possível expirar a sessão %s (%s)", sid, type(e).__name__)
            return False

    # ---------- Super Admin ----------
    async def _require_superadmin(user=Depends(get_current_user)):
        from superadmin import is_superadmin_user
        if not is_superadmin_user(user):
            raise HTTPException(status_code=403, detail="Acesso negado: Requer privilégios de Super Administrador")
        return user

    @admin_router.get("/state")
    async def admin_state(user=Depends(_require_superadmin)):
        return {"enabled": enabled()}

    @admin_router.post("/tokens")
    @_db503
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
            "_id": h, "state": "issued", "plan": PLAN_START, "source": "superadmin", "issued_at": _iso(now),
            "expires_at": _iso(now + timedelta(hours=ttl)), "issued_by": user.get("id"),
            "note": (input.note or "")[:200]})
        logger.info("QA zero: token emitido (id %s…) por Super Admin", h[:8])
        return {"token": token, "token_id": h[:12], "expires_at": _iso(now + timedelta(hours=ttl)),
                "note": "Guarde-o agora: não volta a ser mostrado. Uso único, só para o Start de uma conta nova."}

    @admin_router.post("/tokens/{token_id}/revoke")
    @_db503
    async def revoke_token(token_id: str, user=Depends(_require_superadmin)):
        """Revoga com transição condicional (só estados vivos) e expira a sessão Stripe; depois de «redeeming» já não se revoga."""
        if not enabled():
            _off()
        if len(token_id) < 8:
            raise HTTPException(status_code=400, detail="Identificador demasiado curto")
        docs = await raw.qa_zero_tokens.find({"_id": {"$regex": f"^{re.escape(token_id)}"}, "state": {"$in": LIVE_STATES}}).to_list(10)
        revoked, stripe_expired, kept = 0, 0, 0
        for d in docs:
            won = await raw.qa_zero_tokens.find_one_and_update(
                {"_id": d["_id"], "state": {"$in": LIVE_STATES}},
                {"$set": {"state": "revoked", "revoked_at": _iso(_now()), "revoked_by": user.get("id")}})
            if not won:
                kept += 1
                continue
            revoked += 1
            sid = won.get("session_id")
            if sid:
                if await _expire_session(sid):
                    stripe_expired += 1
                    await guard.release(raw, won.get("company_id"), PLAN_START, sid, "revoked", won.get("attempt_id"), "qa_zero_revoke")
        return {"revoked": revoked, "stripe_sessions_expired": stripe_expired, "not_revocable": kept}

    @admin_router.get("/tokens")
    @_db503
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
            nb_dt, ex_dt = _parse(nb), _parse(ex)
        except Exception:
            return None            # token por configuração exige janela explícita
        try:
            await raw.qa_zero_tokens.insert_one({"_id": h, "state": "issued", "plan": PLAN_START, "source": "env",
                                                  "issued_at": _iso(nb_dt), "expires_at": _iso(ex_dt)})
        except DuplicateKeyError:
            pass                   # outro pedido criou-o ao mesmo tempo
        return await raw.qa_zero_tokens.find_one({"_id": h})

    async def _failed_recently(user_id: str) -> int:
        since = _iso(_now() - timedelta(hours=1))
        return await raw.qa_zero_failures.count_documents({"user_id": user_id, "at": {"$gt": since}})

    async def _fail(user_id: str):
        await raw.qa_zero_failures.insert_one({"user_id": user_id, "at": _iso(_now())})
        raise _generic_refusal()

    @router.get("/status")
    @_db503
    async def status(user=Depends(get_current_user)):
        if not enabled():
            return {"enabled": False}
        tok = await raw.qa_zero_tokens.find_one({"company_id": user.get("company_id"), "user_id": user.get("id"),
                                                  "state": {"$in": ["claimed", "session_created", "redeeming", "redeemed"]}})
        return {"enabled": True, "bound": bool(tok), "state": (tok or {}).get("state")}

    @router.post("/claim")
    @_db503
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
        if not tok or tok.get("state") != "issued" or tok.get("expires_at", "") <= _iso(now):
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
            {"_id": h, "state": "issued", "expires_at": {"$gt": _iso(now)}},
            {"$set": {"state": "claimed", "company_id": cid, "user_id": uid, "claimed_at": _iso(now)}})
        if not won:
            await _fail(uid)

        async def rollback():
            await raw.qa_zero_bindings.delete_many({"token": h})
            await raw.qa_zero_tokens.update_one({"_id": h, "state": "claimed", "user_id": uid},
                                                {"$set": {"state": "issued"}, "$unset": {"company_id": "", "user_id": "", "claimed_at": ""}})
        try:
            await raw.qa_zero_bindings.insert_one({"_id": f"company:{cid}", "token": h})
            await raw.qa_zero_bindings.insert_one({"_id": f"user:{uid}", "token": h})
        except DuplicateKeyError:            # empresa/utilizador já amarrados a outro token
            await rollback()
            await _fail(uid)
        except PyMongoError:                  # transitório: desfaz o possível e devolve 503 (o token continua utilizável)
            try:
                await rollback()
            except PyMongoError:
                logger.error("QA zero: rollback da reivindicação falhou (token %s…)", h[:8])
            raise
        logger.info("QA zero: token %s… amarrado à empresa %s", h[:8], cid)
        return {"claimed": True, "plan": PLAN_START, "next": "POST /api/billing/qa-zero/checkout"}

    def _coupon_ok(cp) -> bool:
        try:
            cp = _plain(cp)
            return (float(cp["percent_off"]) == 100.0 and cp["max_redemptions"] == 1 and cp["duration"] == "once"
                    and livemode_ok(cp) and int(cp.get("times_redeemed") or 0) <= 1)
        except Exception:
            return False

    async def _ensure_coupon(h: str) -> str:
        cid = coupon_id_for(h)
        key = stripe_key()
        cp = None
        try:
            cp = await asyncio.to_thread(lambda: stripe.Coupon.retrieve(cid, api_key=key))
        except stripe.InvalidRequestError as e:
            if getattr(e, "code", None) != "resource_missing":
                raise
        if cp is None:
            cp = await asyncio.to_thread(lambda: stripe.Coupon.create(
                api_key=key, idempotency_key=f"domos-qa-coupon-{h[:20]}", id=cid, percent_off=100, duration="once",
                max_redemptions=1, name="Domos QA Start", metadata={"qa_zero": "true", "token": h[:12]}))
        if not _coupon_ok(cp):
            raise RuntimeError("coupon_not_100_once_single_use")
        return cid

    async def _resume(tok, lock, cid, uid, token_exp):
        """
        Retoma uma reserva aberta SEM confiar no URL guardado: só entrega o link depois de revalidar no Stripe (sessão aberta, EUR, subtotal 1590,
        total 0, desconto do NOSSO cupão 100 %/1 uso, metadados/tentativa/empresa, validade ≤ token) e de o token vivo estar associado a esta sessão.
        Reserva que não é deste percurso (p.ex. checkout público) nunca é devolvida.
        """
        sid, att_id, h = lock.get("session_id"), lock.get("attempt_id"), tok["_id"]
        attempt = await raw.checkout_attempts.find_one({"attempt_id": att_id}, {"_id": 0}) if att_id else None
        if (not sid or not lock.get("url") or lock.get("company_id") != cid or lock.get("plan") != PLAN_START or not attempt
                or not attempt.get("qa_zero") or attempt.get("company_id") != cid or attempt.get("token_id") != h
                or attempt.get("session_id") != sid or attempt.get("coupon_id") != coupon_id_for(h)):
            raise HTTPException(status_code=409, detail={"code": "qa_checkout_not_resumable",
                                "message": "Existe uma compra em aberto que não pertence a este percurso. Nada foi entregue nem cobrado."})
        try:
            s2 = _plain(await asyncio.to_thread(lambda: stripe.checkout.Session.retrieve(
                sid, expand=["total_details.breakdown"], api_key=stripe_key())))
            cp = _plain(await asyncio.to_thread(lambda: stripe.Coupon.retrieve(coupon_id_for(h), api_key=stripe_key())))
        except Exception as e:
            logger.error("QA zero: não foi possível revalidar a sessão %s (%s)", sid, type(e).__name__)
            raise HTTPException(status_code=503, detail="Não foi possível confirmar a sessão no Stripe agora. Tente novamente; nada foi entregue.")
        status_ = s2.get("status")
        if status_ == "complete":
            raise HTTPException(status_code=409, detail={"code": "payment_being_confirmed",
                                "message": "O checkout já foi concluído e está a ser confirmado. Nada foi entregue."})
        if status_ != "open":      # expirada/fechada no Stripe: liberta a reserva (prova positiva) e pede nova tentativa
            await guard.release(raw, cid, PLAN_START, sid, "expired", att_id, "qa_zero_resume")
            raise HTTPException(status_code=409, detail={"code": "qa_checkout_expired", "message": "O checkout anterior expirou. Tente novamente para abrir um novo."})
        md = s2.get("metadata") or {}
        try:
            valid = (livemode_ok(s2) and md.get("qa_zero") == "true" and md.get("company_id") == cid and md.get("plan") == PLAN_START
                     and md.get("attempt_id") == att_id and md.get("qa_token") == h[:12] and s2.get("client_reference_id") == cid
                     and session_zero_ok(s2, coupon_id_for(h), need_breakdown=True) and _coupon_ok(cp)
                     and int(s2["expires_at"]) <= int(token_exp.timestamp()) and int(s2["expires_at"]) > int(_now().timestamp())
                     and isinstance(s2.get("url"), str) and s2["url"] == lock["url"])
        except Exception:
            valid = False
        if not valid:
            logger.error("QA zero: a sessão %s falhou a revalidação — expirada, link não entregue", sid)
            if await _expire_session(sid):
                await guard.release(raw, cid, PLAN_START, sid, "rejected", att_id, "qa_zero_resume_invalid")
            raise HTTPException(status_code=409, detail={"code": "qa_checkout_revalidation_failed",
                                "message": "O checkout em aberto não passou a revalidação. Nada foi entregue nem cobrado; tente novamente."})
        # token vivo e associado a ESTA sessão (também repara o caso de recuperação em que a sessão existe mas o token ainda não a tinha)
        ok = await raw.qa_zero_tokens.update_one(
            {"_id": h, "company_id": cid, "user_id": uid, "state": {"$in": ["claimed", "session_created"]},
             "expires_at": {"$gt": _iso(_now())}, "$or": [{"session_id": {"$exists": False}}, {"session_id": None}, {"session_id": sid}]},
            {"$set": {"state": "session_created", "session_id": sid, "coupon_id": coupon_id_for(h), "attempt_id": att_id}})
        if ok.matched_count != 1:
            if await _expire_session(sid):
                await guard.release(raw, cid, PLAN_START, sid, "revoked", att_id, "qa_zero_resume_token")
            raise HTTPException(status_code=409, detail={"code": "qa_token_revoked", "message": "O token foi revogado, expirou ou está associado a outra sessão. Nada foi entregue."})
        return {"url": s2["url"], "session_id": sid, "resumed": True}

    @router.post("/checkout")
    @_db503
    async def checkout(request: Request, user=Depends(get_current_user)):
        if not enabled():
            _off()
        if not _origin_ok(request):
            raise HTTPException(status_code=403, detail="Origem não permitida")
        _user_ok(user)
        cid = user.get("company_id")
        now = _now()
        tok = await raw.qa_zero_tokens.find_one({"company_id": cid, "user_id": user["id"], "state": {"$in": ["claimed", "session_created"]},
                                                  "expires_at": {"$gt": _iso(now)}})
        bind = await raw.qa_zero_bindings.find_one({"_id": f"company:{cid}"})
        if not tok or not bind or bind.get("token") != tok["_id"]:
            raise _generic_refusal()
        token_exp = _parse(tok["expires_at"])
        if token_exp - now < timedelta(minutes=MIN_TOKEN_REMAINING_MINUTES):
            raise HTTPException(status_code=409, detail={"code": "qa_token_expiring",
                                "message": "O token expira em menos de 35 minutos: peça um novo ao Super Admin."})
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
            return await _resume(tok, lock, cid, user["id"], token_exp)
        attempt_id = lock["attempt_id"]
        try:
            coupon_id = await _ensure_coupon(h)
        except Exception as e:
            logger.error("QA zero: cupão não preparado (%s)", type(e).__name__)
            await guard.release(raw, cid, PLAN_START, None, "rejected", attempt_id)
            raise HTTPException(status_code=502, detail="Não foi possível preparar o cupão. Nada foi cobrado.")
        # a sessão nunca vive mais do que o token (nem menos do que o mínimo do Stripe)
        session_exp = min(token_exp - timedelta(minutes=1), now + timedelta(minutes=MAX_SESSION_MINUTES))
        meta = {"company_id": cid, "plan": PLAN_START, "attempt_id": attempt_id, "qa_zero": "true", "qa_token": h[:12]}
        params = {
            "mode": "payment",
            "adaptive_pricing": {"enabled": False},  # keep checkout in the catalog currency (EUR)
            "client_reference_id": cid,
            "line_items": [{"quantity": 1, "price_data": {"currency": "eur", "unit_amount": START_CENTS,
                                                          "product_data": {"name": PLANS_METADATA[PLAN_START]["name"]}}}],
            "discounts": [{"coupon": coupon_id}],
            "metadata": meta,
            "expires_at": int(session_exp.timestamp()),
            "success_url": f"{base}/?checkout=success",
            "cancel_url": f"{base}/?checkout=cancel",
        }
        idem = f"domos-qa-checkout-{attempt_id}"
        try:
            await raw.checkout_attempts.insert_one({"attempt_id": attempt_id, "session_id": None, "company_id": cid, "plan": PLAN_START,
                                                    "status": "creating", "created_at": lock["created_at"], "amount_cents": 0,
                                                    "subtotal_cents": START_CENTS, "qa_zero": True, "coupon_id": coupon_id,
                                                    "token_id": h, "idempotency_key": idem, "params": params})
        except PyMongoError:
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
        session = _plain(session)
        sid = session["id"]
        # 1) o total TEM de ser 0 € (sem cartão) e a sessão não pode viver mais do que o token — antes de entregar o URL
        try:
            exp_ok = int(session["expires_at"]) <= int(token_exp.timestamp())
        except Exception:
            exp_ok = False
        if not session_zero_ok(session, coupon_id, need_breakdown=False) or not exp_ok:
            logger.error("QA zero: a sessão %s não tem total 0 € com o cupão / validade do token — não entregue", sid)
            if await _expire_session(sid):
                await guard.release(raw, cid, PLAN_START, sid, "rejected", attempt_id, "qa_zero_create_check")
            else:
                await guard.mark(raw, {**lock, "session_id": sid}, "uncertain", "qa_zero_unverified_session", user.get("email") or "qa")
            raise HTTPException(status_code=502, detail="O Stripe não devolveu um checkout de 0 € válido. Nada foi cobrado; o link não foi entregue.")
        # 2) transição condicional: se o token foi revogado/expirou durante a criação, a sessão é expirada e nada é entregue
        ok = await raw.qa_zero_tokens.update_one(
            {"_id": h, "company_id": cid, "user_id": user["id"], "state": {"$in": ["claimed", "session_created"]},
             "expires_at": {"$gt": _iso(_now())}},
            {"$set": {"state": "session_created", "session_id": sid, "coupon_id": coupon_id, "attempt_id": attempt_id}})
        if ok.matched_count != 1:
            logger.error("QA zero: token revogado/expirado durante a criação da sessão %s", sid)
            if await _expire_session(sid):
                await guard.release(raw, cid, PLAN_START, sid, "revoked", attempt_id, "qa_zero_token_gone")
            raise HTTPException(status_code=409, detail={"code": "qa_token_revoked",
                                "message": "O token foi revogado ou expirou. Nada foi cobrado; o link não foi entregue."})
        try:
            await guard.save_session(raw, lock["_id"], attempt_id, session)
        except Exception as e:
            logger.error("QA zero: sessão criada mas retorno não gravado (%s)", type(e).__name__)
            try:
                await raw.checkout_locks.update_one({"_id": lock["_id"], "attempt_id": attempt_id}, {"$set": {"unresolved": True}})
            except PyMongoError:
                pass
            raise HTTPException(status_code=503, detail={"code": "checkout_result_not_saved", "message": "A sessão foi preparada mas não ficou registada. Volte a verificar daqui a pouco."})
        return {"url": session["url"], "session_id": sid, "resumed": False}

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
            try:
                return await _process_locked(event, obj, sid, cid, md)
            except HTTPException:
                raise
            except Exception as e:
                # falha transitória (DB, rede): nada de «duplicado». Marca o registo como interrompido (retomável) e devolve 503
                logger.error("Webhook QA zero: falha transitória (%s) na sessão %s — o Stripe vai reenviar", type(e).__name__, sid)
                try:
                    await raw.stripe_payments.update_one({"session_id": sid, "status": "processing"}, {"$set": {"status": "interrupted"}})
                except Exception:
                    pass
                raise HTTPException(status_code=503, detail="Processamento temporariamente indisponível; será reenviado.")

    async def _process_locked(event, obj, sid, cid, md):
        now_iso = _iso(_now())
        rec = {"session_id": sid, "company_id": cid, "plan": PLAN_START, "qa_zero": True,
               "amount_total": obj.get("amount_total"), "currency": obj.get("currency"), "at": now_iso}
        await raw.stripe_payments.create_index("session_id", unique=True)
        resumed = False
        try:
            await raw.stripe_payments.insert_one({**rec, "status": "processing"})
        except DuplicateKeyError:
            existing = await raw.stripe_payments.find_one({"session_id": sid})
            if not existing:
                raise HTTPException(status_code=503, detail="Processamento em curso; será reenviado.")
            st = existing.get("status")
            if st in ("activated", "needs_review"):
                return {"received": True, "duplicate": True}
            try:
                age = (_now() - _parse(existing.get("at"))).total_seconds()
            except Exception:
                age = STALE_PROCESSING_SECONDS + 1
            if not (st == "interrupted" or (st == "processing" and age > STALE_PROCESSING_SECONDS)):
                raise HTTPException(status_code=503, detail="Processamento em curso; será reenviado.")
            # registo interrompido: retoma-o com transição condicional (só um processo o consegue)
            taken = await raw.stripe_payments.update_one({"session_id": sid, "status": st, "at": existing.get("at")},
                                                         {"$set": {"status": "processing", "at": now_iso, "resumed": True}})
            if taken.modified_count != 1:
                raise HTTPException(status_code=503, detail="Processamento em curso; será reenviado.")
            resumed = True
        tok = await raw.qa_zero_tokens.find_one({"session_id": sid})
        attempt = await raw.checkout_attempts.find_one({"session_id": sid}, {"_id": 0})

        async def review(reason: str):
            await raw.stripe_payments.update_one({"session_id": sid}, {"$set": {"status": "needs_review", "reason": reason}})
            if tok:
                await raw.qa_zero_tokens.update_one({"_id": tok["_id"], "state": {"$ne": "revoked"}}, {"$set": {"state": "needs_review", "reason": reason}})
            await guard.release(raw, cid, PLAN_START, sid, "needs_review", md.get("attempt_id"))
            logger.error("Webhook QA zero: sessão %s requer revisão (%s) — nada foi ativado", sid, reason)
            return {"received": True, "needs_review": True, "reason": reason}

        if not tok:
            return await review("unknown_or_unusable_token")
        if tok.get("state") == "revoked":
            return await review("token_revoked")
        if tok.get("state") not in ("session_created", "redeeming"):
            return await review("unknown_or_unusable_token")
        if tok.get("company_id") != cid or md.get("plan") != PLAN_START or md.get("qa_token") != tok["_id"][:12]:
            return await review("tenant_or_plan_mismatch")
        if not attempt or not attempt.get("qa_zero") or attempt.get("company_id") != cid or attempt.get("coupon_id") != tok.get("coupon_id") \
                or md.get("attempt_id") != attempt.get("attempt_id"):
            return await review("attempt_mismatch")
        token_exp = _parse(tok["expires_at"])
        redeeming = tok.get("state") == "redeeming"      # já transitado (retoma de um processamento interrompido)
        if not redeeming:
            # validade NO MOMENTO do evento autenticado: relógio do servidor e hora do evento
            ev_created = event.get("created")
            if _now() >= token_exp or (isinstance(ev_created, (int, float)) and ev_created >= token_exp.timestamp()):
                return await review("token_expired")
            lock = await raw.checkout_locks.find_one({"_id": guard.lock_id(cid, PLAN_START)})
            if not lock or lock.get("session_id") != sid:
                return await review("reservation_mismatch")
        if obj.get("client_reference_id") != cid:
            return await review("client_reference_mismatch")
        if (obj.get("currency") or "").lower() != "eur" or obj.get("amount_subtotal") != START_CENTS or obj.get("amount_total") != 0 \
                or not _completed_zero_status(obj):
            return await review("amount_or_status_mismatch")
        # prova no Stripe (fonte autoritativa): sessão, desconto aplicado e cupão 100 % / 1 uso
        try:
            s2 = await asyncio.to_thread(lambda: stripe.checkout.Session.retrieve(
                sid, expand=["total_details.breakdown"], api_key=stripe_key()))
            cp = await asyncio.to_thread(lambda: stripe.Coupon.retrieve(tok["coupon_id"], api_key=stripe_key()))
        except Exception as e:
            logger.error("Webhook QA zero: não foi possível verificar no Stripe (%s)", type(e).__name__)
            await raw.stripe_payments.update_one({"session_id": sid, "status": "processing"}, {"$set": {"status": "interrupted"}})
            raise HTTPException(status_code=503, detail="Verificação no Stripe indisponível; será reenviado.")
        s2, cp = _plain(s2), _plain(cp)
        try:
            s_ok = (livemode_ok(s2) and _completed_zero_status(s2)
                    and (s2.get("metadata") or {}).get("qa_zero") == "true"
                    and session_zero_ok(s2, tok["coupon_id"], need_breakdown=True))
            outlives = int(s2.get("expires_at")) > int(token_exp.timestamp())       # sessão que sobrevive ao token: nunca
        except Exception:
            s_ok, outlives = False, True
        if not s_ok or outlives or not _coupon_ok(cp):
            return await review("stripe_verification_failed")
        if not redeeming:
            # transição condicional: só avança se o token AINDA estiver vivo (revogação/expiração concorrentes ganham)
            won = await raw.qa_zero_tokens.find_one_and_update(
                {"_id": tok["_id"], "state": "session_created", "session_id": sid, "expires_at": {"$gt": _iso(_now())}},
                {"$set": {"state": "redeeming", "redeeming_at": _iso(_now())}})
            if not won:
                return await review("token_revoked_or_expired")
        company = await raw.companies.find_one({"id": cid}, {"subscription": 1, "is_demo": 1, "demo": 1}) or {}
        if company.get("is_demo") or company.get("demo"):
            return await review("demo_company")
        already_ours = await raw.plan_activations.find_one({"company_id": cid, "stripe_session": sid})
        if not already_ours:
            if resolve_effective_plan(company.get("subscription"))["activated"]:
                return await review("already_activated")
            try:
                await raw.entitlement_claims.insert_one({"_id": f"start:{cid}", "session_id": sid, "at": now_iso})
            except DuplicateKeyError:
                claim_doc = await raw.entitlement_claims.find_one({"_id": f"start:{cid}"}) or {}
                if claim_doc.get("session_id") != sid:
                    return await review("duplicate_start_payment")
            from plan_activation import apply_plan_activation
            try:
                await apply_plan_activation(raw, cid, PLAN_START, None, "stripe_qa_zero", "qa_zero_live",
                                            {"stripe_session": sid, "qa_token": tok["_id"][:12]})
            except HTTPException as e:
                await raw.entitlement_claims.delete_one({"_id": f"start:{cid}", "session_id": sid})
                return await review(str(e.detail))
        await raw.stripe_payments.update_one({"session_id": sid}, {"$set": {"status": "activated", "activated_at": _iso(_now())}})
        await raw.qa_zero_tokens.update_one({"_id": tok["_id"], "state": "redeeming"}, {"$set": {"state": "redeemed", "redeemed_at": _iso(_now())}})
        await guard.release(raw, cid, PLAN_START, sid, "paid", md.get("attempt_id"))
        return {"received": True, "activated": PLAN_START, "qa_zero": True, "resumed": resumed}

    global PROCESSOR
    PROCESSOR = process_completed
    return router, admin_router
