"""
Prevenção de cobrança duplicada (Stripe Checkout, pagamento único).

Regras (todas aplicadas no SERVIDOR; a interface só reflete o estado):
  • Há no máximo UMA compra em aberto por empresa e por grupo: «start» e «extra» (Pro/Complete são
    alternativas entre si). A reserva é um documento com ``_id`` único em ``checkout_locks``, por isso
    dois pedidos simultâneos nunca criam duas sessões: o segundo retoma a sessão do primeiro.
  • Pedir de novo a mesma compra RETOMA a sessão aberta (mesmo URL). Pedir um extra diferente enquanto
    outro está aberto é recusado (409) e indica a compra em aberto.
  • Cancelar (ou o regresso do Stripe com ``checkout=cancel``) fecha a sessão no Stripe e liberta a reserva.
    Só se liberta quando o Stripe CONFIRMA que a sessão está fechada.
  • Reserva caducada (TTL): antes de abrir outra sessão, consulta-se o Stripe. Pago/«complete» → não se abre
    outra (a confirmar). Aberta → fecha-se e só então se abre outra. Estado desconhecido (erro/timeout) →
    estado «incerto»: NÃO se inicia outra cobrança automaticamente; o utilizador pode verificar de novo.
  • O webhook confirma ainda: um Start pago quando o Start já está ativo (ou reclamado por outra sessão) e um
    extra pago por uma sessão que estava aberta ao mesmo tempo que outro pagamento da mesma empresa não ativam
    nada: ficam ``needs_review`` (para reembolso/revisão), sem alterar direitos.
"""
import asyncio
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from pymongo.errors import DuplicateKeyError

logger = logging.getLogger(__name__)

GROUP = {"start": "start", "pro": "extra", "complete": "extra"}

# serializa o processamento de pagamentos por empresa (este processo); o Start tem ainda uma
# reivindicação única na base de dados, válida entre processos.
_company_locks: dict = {}


def company_lock(company_id: str) -> asyncio.Lock:
    return _company_locks.setdefault(company_id, asyncio.Lock())


def ttl_seconds() -> int:
    try:
        return max(1, int(os.environ.get("CHECKOUT_TTL_SECONDS", "1800")))
    except ValueError:
        return 1800


def now_dt() -> datetime:
    return datetime.now(timezone.utc)


def lock_id(company_id: str, plan: str) -> str:
    return f"{company_id}:{GROUP[plan]}"


def _public(lock: Optional[dict]) -> Optional[dict]:
    if not lock:
        return None
    return {"plan": lock.get("plan"), "state": lock.get("state"), "url": lock.get("url"),
            "expires_at": lock.get("expires_at"), "session_id": lock.get("session_id")}


async def pending_for_company(raw_db, company_id: str) -> list:
    docs = await raw_db.checkout_locks.find({"company_id": company_id}, {"_id": 0}).to_list(5)
    return [_public(d) for d in docs]


def _is_stale(lock: dict) -> bool:
    try:
        return datetime.fromisoformat(lock["expires_at"]) <= now_dt()
    except Exception:
        return True


async def stripe_close(stripe, api_key: str, session_id: str) -> str:
    """Fecha uma sessão no Stripe. Devolve 'closed' | 'paid' | 'unknown' (nunca assume)."""
    try:
        s = await asyncio.to_thread(stripe.checkout.Session.retrieve, session_id, api_key=api_key)
        status = s["status"]
    except Exception as e:
        logger.error("Stripe retrieve falhou (%s): estado incerto", type(e).__name__)
        return "unknown"
    if status == "expired":
        return "closed"
    if status == "complete":
        return "paid"
    if status != "open":
        return "unknown"
    try:
        await asyncio.to_thread(stripe.checkout.Session.expire, session_id, api_key=api_key)
        return "closed"
    except Exception as e:
        logger.error("Stripe expire falhou (%s): estado incerto", type(e).__name__)
        # pode ter sido pago entretanto: reconsultar uma vez
        try:
            s = await asyncio.to_thread(stripe.checkout.Session.retrieve, session_id, api_key=api_key)
            return "paid" if s["status"] == "complete" else ("closed" if s["status"] == "expired" else "unknown")
        except Exception:
            return "unknown"


async def release(raw_db, company_id: str, plan: str, session_id: Optional[str], status: str):
    """Liberta a reserva (só se pertencer a esta sessão) e regista o estado da tentativa."""
    if session_id:
        await raw_db.checkout_attempts.update_one({"session_id": session_id}, {"$set": {"status": status, "closed_at": now_dt().isoformat()}})
    flt = {"_id": lock_id(company_id, plan)}
    if session_id:
        flt["session_id"] = session_id
    await raw_db.checkout_locks.delete_one(flt)


async def acquire(raw_db, stripe, api_key: str, company_id: str, plan: str):
    """
    Devolve ('own', lock) se o chamador pode criar a sessão, ('resume', lock) se existe sessão aberta do
    mesmo plano, ou ('block', {code, detail, pending}) quando NÃO se deve abrir outra cobrança.
    """
    lid = lock_id(company_id, plan)
    created = now_dt()
    doc = {"_id": lid, "company_id": company_id, "plan": plan, "group": GROUP[plan], "state": "creating",
           "created_at": created.isoformat(),
           "expires_at": (created + timedelta(seconds=ttl_seconds())).isoformat()}
    for _ in range(60):
        try:
            await raw_db.checkout_locks.insert_one(dict(doc))
            return "own", doc
        except DuplicateKeyError:
            pass
        lock = await raw_db.checkout_locks.find_one({"_id": lid})
        if not lock:
            continue  # libertada entretanto: tentar de novo
        if lock.get("state") == "creating" and not _is_stale(lock):
            await asyncio.sleep(0.1)  # outro pedido está a criar a sessão: esperar e retomar
            continue
        if lock.get("plan") != plan and not _is_stale(lock) and lock.get("state") != "uncertain":
            return "block", {"code": "other_checkout_open", "pending": _public(lock),
                             "detail": f"Tem uma compra do Domus {lock.get('plan', '').capitalize()} em aberto. Retome-a ou cancele-a antes de iniciar outra."}
        if not _is_stale(lock) and lock.get("state") == "ready":
            return "resume", lock
        # reserva caducada, incerta ou de outro plano caducado: confirmar no Stripe antes de abrir outra
        sid = lock.get("session_id")
        outcome = await stripe_close(stripe, api_key, sid) if sid else "closed"
        if outcome == "closed":
            await release(raw_db, company_id, lock.get("plan", plan), sid, "expired")
            continue
        if outcome == "paid":
            await raw_db.checkout_locks.update_one({"_id": lock["_id"]}, {"$set": {"state": "paid_pending"}})
            return "block", {"code": "payment_being_confirmed", "pending": _public({**lock, "state": "paid_pending"}),
                             "detail": "O pagamento anterior já foi concluído e está a ser confirmado. Não foi iniciada nenhuma nova cobrança."}
        await raw_db.checkout_locks.update_one({"_id": lock["_id"]}, {"$set": {"state": "uncertain"}})
        return "block", {"code": "checkout_state_uncertain", "pending": _public({**lock, "state": "uncertain"}),
                         "detail": "Não foi possível confirmar o estado da compra anterior. Não foi iniciada nenhuma nova cobrança; volte a verificar daqui a pouco."}
    return "block", {"code": "checkout_busy", "pending": None,
                     "detail": "Há uma compra a ser preparada. Aguarde um instante e tente de novo."}
