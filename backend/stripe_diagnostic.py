"""
Diagnóstico Stripe de EXECUÇÃO ÚNICA, sem cobrança, sem abrir vendas e sem nova rota.

Prova, no serviço existente e com a chave que já está no ambiente (nunca lida para logs/respostas/BD):
  1. cria UMA sessão Checkout de teste operacional em modo ``payment`` (50 cêntimos, sem customer, sem e-mail, sem método de pagamento);
  2. NUNCA abre, lê, guarda nem devolve a ``url`` da sessão;
  3. expira-a de imediato (``expires_at`` a 30 min é só rede de segurança);
  4. confirma ``status=expired`` / ``payment_status=unpaid`` / modo coerente com ``STRIPE_MODE``;
  5. espera pela entrega ASSINADA de ``checkout.session.expired`` no webhook existente (assinatura e ``livemode`` já validados lá) e regista-a;
  6. prova que nenhum plano, reserva ou tentativa de checkout mudou (resumo SHA-256 antes/depois).

Como correr (uma vez; sem shell no Render Free ⇒ por arranque):
  • definir no serviço  STRIPE_DIAGNOSTIC_RUN_ID=<identificador novo, a-z0-9- , 8 a 40>  e
                         STRIPE_DIAGNOSTIC_MODE_CONFIRM=<igual ao STRIPE_MODE: test|live>  e reiniciar/fazer deploy;
  • ou, com shell:  python -m stripe_diagnostic --run-id <id> --confirm-mode <test|live>
Cada run_id corre NO MÁXIMO UMA vez (marca gravada antes de qualquer chamada ao Stripe). Remover as variáveis depois.
NÃO usa nem altera CHECKOUT_ENABLED: as vendas continuam fechadas. O resultado fica em ``stripe_diagnostics`` (só metadados) e em logs ``STRIPE_DIAG``.
"""
import asyncio
import hashlib
import json
import logging
import os
import re
import sys
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import stripe
from pymongo.errors import DuplicateKeyError

import stripe_config as cfg

logger = logging.getLogger("domos.stripe_diagnostic")

RUN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{6,38}[a-z0-9]$")
AMOUNT_CENTS = 50                      # mínimo do Stripe em EUR; nunca é cobrado (a sessão nunca é aberta)
SAFETY_EXPIRES_S = 30 * 60             # mínimo permitido pelo Stripe: rede de segurança se a expiração imediata falhasse
WEBHOOK_WAIT_S = 120
WEBHOOK_POLL_S = 3
COLLECTION = "stripe_diagnostics"
_WEBHOOK_WAIT_S = WEBHOOK_WAIT_S       # injetável em testes


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _mask(sid: Optional[str]) -> Optional[str]:
    if not sid:
        return None
    return sid[:8] + "…" + sid[-6:]


def _log(run_id: str, step: str, **kv) -> None:
    safe = " ".join(f"{k}={v}" for k, v in kv.items())
    logger.info("STRIPE_DIAG run=%s step=%s %s", run_id, step, safe)


def _err_info(e: Exception) -> Dict[str, Any]:
    """Só metadados do erro (classe, estado HTTP, código e request-id): a mensagem do Stripe pode citar parte da chave."""
    return {"type": type(e).__name__, "http_status": getattr(e, "http_status", None), "code": getattr(e, "code", None),
            "request_id": getattr(e, "request_id", None)}


async def state_digest(raw_db) -> str:
    """SHA-256 do estado que um pagamento poderia alterar: subscrições das empresas + reservas/tentativas de checkout."""
    comps = await raw_db.companies.find({}, {"_id": 0, "id": 1, "subscription": 1}).to_list(100000)
    comps = sorted(({"id": c.get("id"), "sub": c.get("subscription")} for c in comps), key=lambda x: str(x["id"]))
    locks = await raw_db.checkout_locks.find({}, {"_id": 0}).to_list(100000)
    n_att = await raw_db.checkout_attempts.count_documents({})
    blob = json.dumps({"companies": comps, "locks": sorted(locks, key=lambda x: json.dumps(x, sort_keys=True, default=str)), "attempts": n_att},
                      sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


def preconditions(run_id: str, confirm_mode: str, frontend_url: str) -> Optional[str]:
    """Motivo (sem segredos) para NÃO correr, ou None. Falha fechada."""
    if not RUN_ID_RE.match(run_id or ""):
        return "run_id inválido (a-z, 0-9 e hífens, 8 a 40 caracteres)"
    if not cfg.config_valid():
        return "configuração Stripe incompleta/incoerente (STRIPE_MODE, chave e STRIPE_WEBHOOK_SECRET têm de coincidir)"
    if (confirm_mode or "").strip().lower() != cfg.configured_mode():
        return "confirmação de modo em falta ou diferente do STRIPE_MODE"
    if not frontend_url.startswith("http"):
        return "FRONTEND_URL não configurado"
    return None


async def run_once(raw_db, run_id: str, confirm_mode: str, frontend_url: Optional[str] = None) -> Dict[str, Any]:
    """Executa o diagnóstico uma única vez para este run_id. Devolve o resumo (sem url nem segredos). Nunca lança."""
    base = (frontend_url if frontend_url is not None else (os.environ.get("FRONTEND_URL") or "")).split(",")[0].strip().rstrip("/")
    why = preconditions(run_id, confirm_mode, base)
    if why:
        _log(run_id or "?", "refused", reason=why.replace(" ", "_"))
        return {"run_id": run_id, "state": "refused", "reason": why}
    mode = cfg.configured_mode()
    try:                                                # marca ANTES de qualquer chamada ao Stripe: cada run_id corre no máximo uma vez
        await raw_db[COLLECTION].insert_one({"_id": run_id, "run_id": run_id, "mode": mode, "state": "started", "started_at": _now(),
                                             "amount_cents": AMOUNT_CENTS, "currency": "eur"})
    except DuplicateKeyError:
        _log(run_id, "already_ran")
        return {"run_id": run_id, "state": "already_ran"}

    async def upd(**fields):
        await raw_db[COLLECTION].update_one({"_id": run_id}, {"$set": fields})

    try:
        digest_before = await state_digest(raw_db)
        await upd(digest_before=digest_before)
        key = cfg.stripe_key()
        params = {
            "mode": "payment",
            "line_items": [{"quantity": 1, "price_data": {"currency": "eur", "unit_amount": AMOUNT_CENTS,
                                                          "product_data": {"name": "DOMOS diagnóstico (nunca cobrado)"}}}],
            "metadata": {"domos_diagnostic": "true", "run_id": run_id},        # SEM company_id/plan: o webhook nunca altera planos por esta sessão
            "client_reference_id": f"diag-{run_id}",
            "expires_at": int(datetime.now(timezone.utc).timestamp()) + SAFETY_EXPIRES_S,
            "success_url": f"{base}/?checkout=diagnostic",
            "cancel_url": f"{base}/?checkout=diagnostic",
        }                                               # sem customer, customer_email, payment_method_types nem dados de cartão
        try:
            created = await asyncio.to_thread(lambda: stripe.checkout.Session.create(api_key=key, idempotency_key=f"domos-diag-{run_id}", **params))
        except Exception as e:
            info = _err_info(e)
            await upd(state="failed", step="create", error=info, finished_at=_now())
            _log(run_id, "create_failed", **{k: v for k, v in info.items() if v is not None})
            return await _summary(raw_db, run_id)
        sid = created["id"]                              # só o id; a «url» nunca é lida
        if not cfg.livemode_ok(created):
            await upd(state="failed", step="create", error={"type": "mode_mismatch"}, session=_mask(sid), finished_at=_now())
            await _expire(sid, key)                      # melhor esforço: não deixar a sessão aberta
            _log(run_id, "mode_mismatch")
            return await _summary(raw_db, run_id)
        await upd(state="session_created", session=_mask(sid), session_id_full_hash=hashlib.sha256(sid.encode()).hexdigest()[:16], created_at=_now())
        await raw_db[COLLECTION].update_one({"_id": run_id}, {"$set": {"_sid": sid}})   # só para o webhook associar o evento; removido no fim
        _log(run_id, "session_created", session=_mask(sid), mode=mode)

        expired = await _expire(sid, key)
        if expired is not True:
            await upd(state="failed", step="expire", error=expired, finished_at=_now(),
                      note="a sessão NÃO foi expirada; expira sozinha em ≤ 30 min e a url nunca foi aberta nem guardada")
            _log(run_id, "expire_failed")
            return await _summary(raw_db, run_id)
        try:
            got = await asyncio.to_thread(lambda: stripe.checkout.Session.retrieve(sid, api_key=key))
            check = {"status": got.get("status"), "payment_status": got.get("payment_status"), "livemode": got.get("livemode"),
                     "mode": got.get("mode"), "amount_total": got.get("amount_total"), "has_customer": bool(got.get("customer")),
                     "has_payment_intent": bool(got.get("payment_intent"))}
        except Exception as e:
            check = {"retrieve_error": _err_info(e)}
        ok_session = (check.get("status") == "expired" and check.get("payment_status") == "unpaid" and check.get("mode") == "payment"
                      and cfg.livemode_ok({"livemode": check.get("livemode")}) and not check.get("has_customer") and not check.get("has_payment_intent"))
        await upd(state="expired" if ok_session else "failed", session_check=check, expired_at=_now(), **({} if ok_session else {"step": "verify"}))
        _log(run_id, "expired", ok=ok_session)

        delivered = await _wait_for_event(raw_db, run_id)
        digest_after = await state_digest(raw_db)
        unchanged = digest_after == digest_before
        final = "passed" if (ok_session and delivered and unchanged) else ("completed_without_webhook" if (ok_session and unchanged and not delivered) else "failed")
        await upd(digest_after=digest_after, state_unchanged=unchanged, expired_event_received=bool(delivered), state=final, finished_at=_now())
        await raw_db[COLLECTION].update_one({"_id": run_id}, {"$unset": {"_sid": ""}})
        _log(run_id, "finished", state=final, webhook=bool(delivered), unchanged=unchanged)
    except Exception as e:                              # nunca propaga: um diagnóstico não pode derrubar o serviço
        try:
            await upd(state="failed", step="internal", error=_err_info(e), finished_at=_now())
        except Exception:
            pass
        _log(run_id, "internal_error", type=type(e).__name__)
    return await _summary(raw_db, run_id)


async def _expire(sid: str, key: str):
    """True se expirou (tenta duas vezes); senão dicionário de erro seguro."""
    last = None
    for _ in range(2):
        try:
            res = await asyncio.to_thread(lambda: stripe.checkout.Session.expire(sid, api_key=key))
            if res.get("status") == "expired":
                return True
            last = {"type": "not_expired", "status": res.get("status")}
        except Exception as e:
            last = _err_info(e)
        await asyncio.sleep(0.2)
    return last


async def _wait_for_event(raw_db, run_id: str):
    waited = 0.0
    step = WEBHOOK_POLL_S if _WEBHOOK_WAIT_S >= 10 else 0.05
    while True:
        doc = await raw_db[COLLECTION].find_one({"_id": run_id}, {"expired_event": 1})
        if doc and doc.get("expired_event"):
            return doc["expired_event"]
        if waited >= _WEBHOOK_WAIT_S:
            return None
        await asyncio.sleep(step)
        waited += step


async def _summary(raw_db, run_id: str) -> Dict[str, Any]:
    doc = await raw_db[COLLECTION].find_one({"_id": run_id}, {"_id": 0, "_sid": 0}) or {}
    return json.loads(json.dumps(doc, default=str))


async def record_expired_event(raw_db, event: Dict[str, Any]) -> bool:
    """Chamado SÓ pelo webhook existente, depois de assinatura e ``livemode`` validados, para sessões de diagnóstico.
    Associa o evento ao run (id da sessão tem de coincidir); não toca em empresas, planos nem reservas."""
    obj = (event.get("data") or {}).get("object") or {}
    md = obj.get("metadata") or {}
    run_id, sid = md.get("run_id"), obj.get("id")
    if md.get("domos_diagnostic") != "true" or not run_id or not sid or not RUN_ID_RE.match(str(run_id)):
        return False
    res = await raw_db[COLLECTION].update_one(
        {"_id": run_id, "_sid": sid, "expired_event": {"$exists": False}},
        {"$set": {"expired_event": {"event_id": event.get("id"), "received_at": _now(), "signature_verified": True,
                                     "livemode": event.get("livemode"), "session_status": obj.get("status")}}})
    return bool(res.matched_count)


def schedule_if_requested(raw_db) -> Optional["asyncio.Task"]:
    """Chamado no arranque do servidor: sem STRIPE_DIAGNOSTIC_RUN_ID não faz NADA (nem importa estado)."""
    run_id = (os.environ.get("STRIPE_DIAGNOSTIC_RUN_ID") or "").strip()
    if not run_id:
        return None
    confirm = os.environ.get("STRIPE_DIAGNOSTIC_MODE_CONFIRM") or ""
    return asyncio.create_task(run_once(raw_db, run_id, confirm))


def _cli(argv) -> int:  # pragma: no cover - exercitado manualmente com shell
    import argparse
    from motor.motor_asyncio import AsyncIOMotorClient
    ap = argparse.ArgumentParser(description="Diagnóstico Stripe de execução única (sem cobrança)")
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--confirm-mode", required=True)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    raw = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    out = asyncio.run(run_once(raw, a.run_id, a.confirm_mode))
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0 if out.get("state") in ("passed", "completed_without_webhook") else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(_cli(sys.argv[1:]))
