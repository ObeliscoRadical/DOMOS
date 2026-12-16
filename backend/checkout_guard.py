"""
Prevenção de cobrança duplicada (Stripe Checkout, pagamento único).

Regras (todas aplicadas no SERVIDOR; a interface só as reflete):
  • No máximo UMA compra em aberto por empresa e por grupo: «start» e «extra» (Pro/Complete são alternativas).
    A reserva é um documento com ``_id`` único em ``checkout_locks``: pedidos simultâneos retomam a mesma sessão.
  • IDENTIDADE ESTÁVEL DA TENTATIVA: antes de falar com o Stripe, grava-se em ``checkout_attempts`` a tentativa
    (``attempt_id``, ``idempotency_key`` e TODOS os parâmetros que serão enviados, incluindo ``expires_at``). A mesma
    chave e os mesmos parâmetros são usados em qualquer repetição, por isso o Stripe devolve a MESMA sessão.
  • RESULTADO INDETERMINADO (timeout, ligação perdida, 5xx, 409 de idempotência, falha a gravar o retorno, reinício
    do processo): a reserva e a tentativa ficam; «sem session_id» NÃO significa «sem compra». Nunca se abre uma 2.ª
    sessão até reconciliar a 1.ª:  (1) repetir o pedido com a mesma chave (só dentro da janela de idempotência);
    (2) procurar no Stripe a sessão com o nosso ``attempt_id``; (3) só quando o ``expires_at`` que enviámos (+ folga)
    já passou é que nenhuma sessão desta tentativa pode ser paga e a reserva é libertada.
  • REJEIÇÃO DEFINITIVA (400/401/403/404/422/429 do Stripe: pedido recusado, nada criado) liberta a reserva.
  • Cancelar fecha a sessão no Stripe e só liberta com confirmação. Reserva caducada → consulta o Stripe antes de
    abrir outra. Estado desconhecido → 409, nenhuma cobrança nova.
  • O webhook valida ainda: 2.º Start pago / extra de sessão sobreposta → ``needs_review`` sem ativar nada.
"""
import asyncio
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from pymongo.errors import DuplicateKeyError

logger = logging.getLogger(__name__)

GROUP = {"start": "start", "pro": "extra", "complete": "extra"}
IDEMPOTENCY_WINDOW = 23 * 3600     # o Stripe garante ≥ 24 h; usamos 23 h de margem
EXPIRY_GRACE = 300                 # folga após o expires_at enviado, antes de dar a tentativa por inexistente/inútil
YOUNG_CREATION = 10                # segundos: criação recente que pode estar a decorrer noutro processo
_INFLIGHT: set = set()             # tentativas a ser criadas NESTE processo agora

_company_locks: dict = {}


def company_lock(company_id: str) -> asyncio.Lock:
    return _company_locks.setdefault(company_id, asyncio.Lock())


def ttl_seconds() -> int:
    """TTL da compra: ≥ 30 min (mínimo do Stripe para expires_at) e ≤ 20 h (dentro da janela de idempotência)."""
    try:
        v = int(os.environ.get("CHECKOUT_TTL_SECONDS", "1800"))
    except ValueError:
        v = 1800
    return min(max(v, 1800), 20 * 3600)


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


def _age_seconds(iso: Optional[str]) -> float:
    try:
        return (now_dt() - datetime.fromisoformat(iso)).total_seconds()
    except Exception:
        return 1e9


def classify_error(exc: Exception) -> str:
    """'definitive' = o Stripe recusou o pedido e NADA foi criado; 'indeterminate' = pode ter sido criado."""
    import stripe
    if isinstance(exc, getattr(stripe, "IdempotencyError", ())):
        return "indeterminate"
    definitive = tuple(getattr(stripe, n) for n in ("InvalidRequestError", "AuthenticationError", "PermissionError", "RateLimitError") if hasattr(stripe, n))
    if isinstance(exc, definitive):
        status = getattr(exc, "http_status", None)
        if status is None or status in (400, 401, 402, 403, 404, 422, 429):
            return "definitive"
    return "indeterminate"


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
        try:
            s = await asyncio.to_thread(stripe.checkout.Session.retrieve, session_id, api_key=api_key)
            return "paid" if s["status"] == "complete" else ("closed" if s["status"] == "expired" else "unknown")
        except Exception:
            return "unknown"


async def release(raw_db, company_id: str, plan: str, session_id: Optional[str], status: str, attempt_id: Optional[str] = None):
    """Liberta a reserva (só se pertencer a esta sessão/tentativa) e regista o estado da tentativa."""
    if session_id or attempt_id:
        flt = {"session_id": session_id} if session_id else {"attempt_id": attempt_id}
        await raw_db.checkout_attempts.update_one(flt, {"$set": {"status": status, "closed_at": now_dt().isoformat()}})
    owners = []
    if session_id:
        owners.append({"session_id": session_id})
    if attempt_id:
        owners.append({"attempt_id": attempt_id})
    flt = {"_id": lock_id(company_id, plan)}
    if owners:
        flt["$or"] = owners
    await raw_db.checkout_locks.delete_one(flt)


async def save_session(raw_db, lock_id_: str, attempt_id: str, session) -> None:
    """Grava o retorno do Stripe (tentativa + reserva). Pode lançar: quem chama trata como 'não gravado'."""
    sid, url = session["id"], session["url"]
    await raw_db.checkout_attempts.update_one({"attempt_id": attempt_id}, {"$set": {"session_id": sid, "url": url, "status": "open"}})
    await raw_db.checkout_locks.update_one({"_id": lock_id_}, {"$set": {"state": "ready", "session_id": sid, "url": url}})


async def create_session(stripe, api_key: str, params: dict, idempotency_key: str):
    return await asyncio.to_thread(lambda: stripe.checkout.Session.create(api_key=api_key, idempotency_key=idempotency_key, **params))


async def _find_by_attempt(stripe, api_key: str, att: dict):
    """Procura no Stripe a sessão desta tentativa (metadata.attempt_id). Devolve (sessão|None, consulta_ok)."""
    created_ts = int(datetime.fromisoformat(att["created_at"]).timestamp()) - 120
    start_after = None
    try:
        for _ in range(5):
            kw = {"created": {"gte": created_ts}, "limit": 100, "api_key": api_key}
            if start_after:
                kw["starting_after"] = start_after
            page = await asyncio.to_thread(lambda: stripe.checkout.Session.list(**kw))
            data = page["data"]
            for s in data:
                try:
                    if s["metadata"]["attempt_id"] == att["attempt_id"]:
                        return s, True
                except (KeyError, TypeError):
                    continue
            if not page["has_more"] or not data:
                break
            start_after = data[-1]["id"]
        return None, True
    except Exception as e:
        logger.error("Stripe list falhou (%s): não reconciliado", type(e).__name__)
        return None, False


async def reconcile(raw_db, stripe, api_key: str, lock: dict):
    """
    Reconcilia uma tentativa cuja criação ficou sem resultado gravado. Devolve (resultado, lock):
    'ready' (sessão conhecida e aberta) | 'paid' | 'released' (provadamente inexistente/inutilizável) | 'unresolved'.
    Nunca liberta só por faltar session_id.
    """
    company_id, plan, attempt_id = lock["company_id"], lock["plan"], lock.get("attempt_id")
    att = await raw_db.checkout_attempts.find_one({"attempt_id": attempt_id}, {"_id": 0}) if attempt_id else None
    if not att:
        # a reserva foi tomada mas a tentativa nunca chegou a ser gravada → nenhum pedido foi enviado ao Stripe
        await raw_db.checkout_locks.delete_one({"_id": lock["_id"]})
        return "released", None
    if att.get("session_id"):                       # o retorno chegou a ser gravado na tentativa
        sess = {"id": att["session_id"], "url": att.get("url")}
        await raw_db.checkout_locks.update_one({"_id": lock["_id"]}, {"$set": {"state": "ready", "session_id": sess["id"], "url": sess["url"]}})
        return "ready", await raw_db.checkout_locks.find_one({"_id": lock["_id"]})
    exp = att.get("stripe_expires_at")
    now_ts = now_dt().timestamp()
    # 1) repetir com a MESMA chave e parâmetros: o Stripe devolve a sessão original (ou cria-a uma só vez)
    if exp and now_ts < exp and _age_seconds(att["created_at"]) < IDEMPOTENCY_WINDOW:
        _INFLIGHT.add(attempt_id)
        try:
            session = await create_session(stripe, api_key, att["params"], att["idempotency_key"])
            try:
                await save_session(raw_db, lock["_id"], attempt_id, session)
            except Exception as e:
                logger.error("Reconciliação: sessão obtida mas não gravada (%s)", type(e).__name__)
                return "unresolved", lock
            return "ready", await raw_db.checkout_locks.find_one({"_id": lock["_id"]})
        except Exception as e:
            if classify_error(e) == "definitive":
                await release(raw_db, company_id, plan, None, "rejected", attempt_id)
                return "released", None
            logger.error("Reconciliação: repetição sem resultado (%s)", type(e).__name__)
        finally:
            _INFLIGHT.discard(attempt_id)
    # 2) procurar a sessão no Stripe pelo nosso attempt_id
    found, ok = await _find_by_attempt(stripe, api_key, att)
    if found is not None:
        try:
            await save_session(raw_db, lock["_id"], attempt_id, found)
        except Exception:
            return "unresolved", lock
        st = found["status"]
        if st == "complete":
            await raw_db.checkout_locks.update_one({"_id": lock["_id"]}, {"$set": {"state": "paid_pending"}})
            return "paid", await raw_db.checkout_locks.find_one({"_id": lock["_id"]})
        if st == "expired":
            await release(raw_db, company_id, plan, found["id"], "expired", attempt_id)
            return "released", None
        return "ready", await raw_db.checkout_locks.find_one({"_id": lock["_id"]})
    # 3) nenhuma sessão desta tentativa pode estar paga depois do expires_at enviado (+ folga)
    if exp and now_ts > exp + EXPIRY_GRACE:
        await release(raw_db, company_id, plan, None, "abandoned_unconfirmed", attempt_id)
        return "released", None
    await raw_db.checkout_locks.update_one({"_id": lock["_id"]}, {"$set": {"state": "creating", "unresolved": True}})
    return "unresolved", lock


async def acquire(raw_db, stripe, api_key: str, company_id: str, plan: str):
    """
    ('own', lock) se o chamador pode criar a sessão; ('resume', lock) se existe sessão aberta do mesmo plano;
    ('block', {code, detail, pending}) quando NÃO se deve abrir outra cobrança.
    """
    lid = lock_id(company_id, plan)
    for _ in range(60):
        created = now_dt()
        doc = {"_id": lid, "company_id": company_id, "plan": plan, "group": GROUP[plan], "state": "creating",
               "attempt_id": uuid.uuid4().hex, "created_at": created.isoformat(),
               "expires_at": (created + timedelta(seconds=ttl_seconds())).isoformat()}
        try:
            await raw_db.checkout_locks.insert_one(dict(doc))
            return "own", doc
        except DuplicateKeyError:
            pass
        lock = await raw_db.checkout_locks.find_one({"_id": lid})
        if not lock:
            continue
        state = lock.get("state")
        if state == "creating":
            if lock.get("attempt_id") in _INFLIGHT or (_age_seconds(lock.get("created_at")) < YOUNG_CREATION and not lock.get("unresolved")):
                await asyncio.sleep(0.1)       # a criar agora (este ou outro processo): esperar e retomar
                continue
            outcome, new = await reconcile(raw_db, stripe, api_key, lock)
            if outcome in ("ready", "released"):
                continue
            if outcome == "paid":
                return "block", {"code": "payment_being_confirmed", "pending": _public(new),
                                 "detail": "O pagamento anterior já foi concluído e está a ser confirmado. Não foi iniciada nenhuma nova cobrança."}
            return "block", {"code": "checkout_creation_unconfirmed", "pending": _public({**lock, "state": "creating"}),
                             "detail": "Não foi possível confirmar se a compra anterior chegou a ser criada. Não foi iniciada nenhuma nova cobrança; volte a verificar daqui a pouco."}
        if lock.get("plan") != plan and not _is_stale(lock) and state != "uncertain":
            return "block", {"code": "other_checkout_open", "pending": _public(lock),
                             "detail": f"Tem uma compra do Domus {lock.get('plan', '').capitalize()} em aberto. Retome-a ou cancele-a antes de iniciar outra."}
        if not _is_stale(lock) and state == "ready":
            return "resume", lock
        # reserva caducada ou incerta: confirmar no Stripe ANTES de abrir outra (sem session_id nunca se assume fechada)
        sid = lock.get("session_id")
        if not sid:
            await raw_db.checkout_locks.update_one({"_id": lid}, {"$set": {"state": "creating", "unresolved": True}})
            continue
        outcome = await stripe_close(stripe, api_key, sid)
        if outcome == "closed":
            await release(raw_db, company_id, lock.get("plan", plan), sid, "expired", lock.get("attempt_id"))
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
