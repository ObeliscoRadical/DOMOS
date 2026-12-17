"""
Prevenção de cobrança duplicada (Stripe Checkout, pagamento único).

PRINCÍPIO: só se permite nova compra do mesmo grupo (start | extra) com PROVA POSITIVA de que a anterior não pode vir a
ser paga: (a) o Stripe mostra a sessão em estado terminal não pago («expired», ou fechada por nós com sucesso),
(b) rejeição DEFINITIVA da criação, (c) nunca chegou a ser enviada (a tentativa nem foi gravada) ou (d) resolução manual
auditada por um Super Admin. O PASSAR DO TEMPO não é prova: um prazo local ou a ausência de resposta, uma listagem vazia
ou incompleta, um timeout, um conflito de idempotência ou um pagamento por confirmar PRESERVAM a reserva.

Mecânica:
  • Reserva atómica por empresa+grupo (``checkout_locks``, ``_id`` único): pedidos repetidos/simultâneos retomam a sessão.
  • Identidade estável: antes de chamar o Stripe grava-se a tentativa (``attempt_id``, ``idempotency_key``, parâmetros exatos).
    Repetições usam a mesma chave e parâmetros (janela de idempotência 23 h). Sem ``expires_at`` no pedido: a repetição
    nunca fica impossível por um prazo nosso.
  • Reconciliação (``reconcile``/``verify``): repetir com a mesma chave → procurar por ``attempt_id`` → consultar a sessão.
    Só uma prova positiva liberta; caso contrário a reserva fica, com ``last_check`` e uma linha em ``checkout_audit``.
  • Conhecimento nunca regride: ``paid_pending`` não é rebaixado por uma consulta que falha; ``session_id`` conhecido
    não é apagado; um erro numa repetição não sobrescreve o que já se sabia da tentativa anterior.
  • Webhook: ``checkout.session.expired`` (assinado) é prova positiva; pagamento ativa uma só vez (2.º Start / extra
    sobreposto → ``needs_review``).
"""
import asyncio
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from pymongo.errors import DuplicateKeyError

from stripe_config import livemode_ok

logger = logging.getLogger(__name__)

GROUP = {"start": "start", "pro": "extra", "complete": "extra"}
IDEMPOTENCY_WINDOW = 23 * 3600     # o Stripe garante ≥ 24 h; usamos 23 h de margem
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
            "expires_at": lock.get("expires_at"), "session_id": lock.get("session_id"),
            "attempt_id": lock.get("attempt_id"), "last_check": lock.get("last_check"), "checks": lock.get("checks", 0)}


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


def classify_error(exc: Exception, replay: bool = False) -> str:
    """
    'definitive' = o Stripe recusou o pedido e NADA foi criado; 'indeterminate' = pode ter sido criado.
    Numa REPETIÇÃO (replay=True) só um 400/404/422 de pedido inválido conta: autenticação, permissões ou
    limite de pedidos na repetição nada dizem sobre o pedido original.
    """
    import stripe
    if isinstance(exc, getattr(stripe, "IdempotencyError", ())):
        return "indeterminate"
    if replay:
        if isinstance(exc, getattr(stripe, "InvalidRequestError", ())) and getattr(exc, "http_status", None) in (None, 400, 404, 422):
            return "definitive"
        return "indeterminate"
    definitive = tuple(getattr(stripe, n) for n in ("InvalidRequestError", "AuthenticationError", "PermissionError", "RateLimitError") if hasattr(stripe, n))
    if isinstance(exc, definitive):
        status = getattr(exc, "http_status", None)
        if status is None or status in (400, 401, 402, 403, 404, 422, 429):
            return "definitive"
    return "indeterminate"


async def check_session(stripe, api_key: str, session_id: str, close: bool = False):
    """
    Estado da sessão no Stripe. Devolve (veredicto, detalhe):
      'terminal_unpaid'  — expirada (ou fechada agora por nós, confirmado): PROVA de que não pode ser paga;
      'paid_pending'     — concluída (paga ou a aguardar liquidação): preservar, o webhook ativa;
      'open'             — ainda aberta;
      'unknown'          — qualquer erro/estado desconhecido: NÃO é prova de nada.
    """
    try:
        s = await asyncio.to_thread(stripe.checkout.Session.retrieve, session_id, api_key=api_key)
        if not livemode_ok(s):
            return "unknown", {"error": "stripe_mode_mismatch"}     # sessão de outro modo: nunca é prova
        status = s["status"]
    except Exception as e:
        logger.error("Stripe retrieve falhou (%s): estado incerto", type(e).__name__)
        return "unknown", {"error": type(e).__name__}
    if status == "expired":
        return "terminal_unpaid", {"status": status}
    if status == "complete":
        return "paid_pending", {"status": status}
    if status != "open":
        return "unknown", {"status": str(status)}
    if not close:
        return "open", {"status": status}
    try:
        r = await asyncio.to_thread(stripe.checkout.Session.expire, session_id, api_key=api_key)
        if livemode_ok(r) and r["status"] == "expired":
            return "terminal_unpaid", {"status": "expired", "closed_by": "us"}
    except Exception as e:
        logger.error("Stripe expire falhou (%s): estado incerto", type(e).__name__)
    try:   # o fecho pode ter falhado porque o pagamento entrou: reconsultar
        s = await asyncio.to_thread(stripe.checkout.Session.retrieve, session_id, api_key=api_key)
        if not livemode_ok(s):
            return "unknown", {"error": "stripe_mode_mismatch"}
        if s["status"] == "expired":
            return "terminal_unpaid", {"status": "expired"}
        if s["status"] == "complete":
            return "paid_pending", {"status": "complete"}
        return "unknown", {"status": str(s["status"])}
    except Exception as e:
        return "unknown", {"error": type(e).__name__}


async def audit(raw_db, ref: dict, action: str, outcome: str, actor: str = "sistema", **detail):
    """Linha de auditoria de cada verificação/decisão sobre uma compra (checkout_audit)."""
    try:
        await raw_db.checkout_audit.insert_one({
            "at": now_dt().isoformat(), "company_id": ref.get("company_id"), "plan": ref.get("plan"),
            "attempt_id": ref.get("attempt_id"), "session_id": ref.get("session_id"),
            "action": action, "outcome": outcome, "actor": actor, "detail": detail})
    except Exception as e:   # a auditoria nunca decide; falhar aqui não liberta nada
        logger.error("Auditoria de checkout não gravada (%s)", type(e).__name__)


async def mark(raw_db, lock: dict, state: str, outcome: str, actor: str = "sistema", **detail):
    """
    Regista a última verificação e o estado da reserva SEM regredir o conhecimento:
    ``paid_pending`` nunca é rebaixado por uma consulta que falha ou fica indeterminada.
    """
    lid = lock["_id"]
    await raw_db.checkout_locks.update_one({"_id": lid}, {
        "$set": {"last_check": {"at": now_dt().isoformat(), "outcome": outcome, "detail": detail}}, "$inc": {"checks": 1}})
    extra = {"unresolved": True} if state == "creating" else {}
    if state == "paid_pending":
        await raw_db.checkout_locks.update_one({"_id": lid}, {"$set": {"state": "paid_pending", **extra}})
    else:
        await raw_db.checkout_locks.update_one({"_id": lid, "state": {"$ne": "paid_pending"}}, {"$set": {"state": state, **extra}})
    await audit(raw_db, lock, "check", outcome, actor, state=state, **detail)


async def release(raw_db, company_id: str, plan: str, session_id: Optional[str], status: str, attempt_id: Optional[str] = None, actor: str = "sistema"):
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
    res = await raw_db.checkout_locks.delete_one(flt)
    if res.deleted_count:
        await audit(raw_db, {"company_id": company_id, "plan": plan, "attempt_id": attempt_id, "session_id": session_id},
                    "release", status, actor)


async def save_session(raw_db, lock_id_: str, attempt_id: str, session) -> None:
    """Grava o retorno do Stripe (tentativa + reserva). Pode lançar: quem chama trata como 'não gravado'."""
    sid, url = session["id"], session["url"]
    await raw_db.checkout_attempts.update_one({"attempt_id": attempt_id}, {"$set": {"session_id": sid, "url": url, "status": "open"}})
    await raw_db.checkout_locks.update_one({"_id": lock_id_}, {"$set": {"state": "ready", "session_id": sid, "url": url}})


class StripeModeMismatch(Exception):
    """A sessão devolvida pelo Stripe não está no modo configurado: resultado tratado como indeterminado."""


async def create_session(stripe, api_key: str, params: dict, idempotency_key: str):
    s = await asyncio.to_thread(lambda: stripe.checkout.Session.create(api_key=api_key, idempotency_key=idempotency_key, **params))
    if not livemode_ok(s):
        raise StripeModeMismatch("modo da sessão criada não corresponde ao STRIPE_MODE")
    return s


async def _find_by_attempt(stripe, api_key: str, att: dict):
    """
    Procura no Stripe a sessão desta tentativa (metadata.attempt_id). Devolve (sessão|None, completa).
    ``completa`` só é verdadeiro se TODAS as páginas foram lidas sem erro; mesmo assim «não encontrada» não prova nada.
    """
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
                        if not livemode_ok(s):
                            return None, False      # sessão de outro modo: não é prova, reconciliação incompleta
                        return s, True
                except (KeyError, TypeError):
                    continue
            if not page["has_more"] or not data:
                return None, not page["has_more"]
            start_after = data[-1]["id"]
        return None, False     # páginas a mais: incompleta
    except Exception as e:
        logger.error("Stripe list falhou (%s): não reconciliado", type(e).__name__)
        return None, False


async def _apply_verdict(raw_db, lock: dict, verdict: str, detail: dict, actor: str):
    """Traduz o veredicto sobre uma sessão CONHECIDA. Só 'terminal_unpaid' liberta."""
    sid, attempt_id = lock.get("session_id"), lock.get("attempt_id")
    if verdict == "terminal_unpaid":
        await release(raw_db, lock["company_id"], lock["plan"], sid, "expired", attempt_id, actor)
        return "released", None
    if verdict == "paid_pending":
        await mark(raw_db, lock, "paid_pending", "paid_pending", actor, **detail)
        return "paid", await raw_db.checkout_locks.find_one({"_id": lock["_id"]})
    if verdict == "open":
        await mark(raw_db, lock, "ready", "open", actor, **detail)
        return "ready", await raw_db.checkout_locks.find_one({"_id": lock["_id"]})
    await mark(raw_db, lock, "uncertain", "unknown", actor, **detail)     # não rebaixa paid_pending
    cur = await raw_db.checkout_locks.find_one({"_id": lock["_id"]})
    return ("paid" if cur and cur.get("state") == "paid_pending" else "unresolved"), cur


async def reconcile(raw_db, stripe, api_key: str, lock: dict, actor: str = "sistema"):
    """
    Reconcilia uma compra por esclarecer. Devolve (resultado, lock):
    'ready' | 'paid' (concluída/por confirmar) | 'released' (prova positiva) | 'unresolved' (NÃO liberta).
    """
    attempt_id = lock.get("attempt_id")
    att = await raw_db.checkout_attempts.find_one({"attempt_id": attempt_id}, {"_id": 0}) if attempt_id else None
    if not att:
        # a reserva foi tomada mas a tentativa nunca chegou a ser gravada → nenhum pedido foi enviado ao Stripe
        res = await raw_db.checkout_locks.delete_one({"_id": lock["_id"]})
        if res.deleted_count:
            await audit(raw_db, lock, "release", "never_sent", actor)
        return "released", None
    known_sid = att.get("session_id") or lock.get("session_id")
    if known_sid:                                   # já conhecemos a sessão: o que falta é o seu estado
        if not lock.get("session_id"):
            await raw_db.checkout_locks.update_one({"_id": lock["_id"]}, {"$set": {"session_id": known_sid, "url": att.get("url")}})
            lock = {**lock, "session_id": known_sid, "url": att.get("url")}
        verdict, detail = await check_session(stripe, api_key, known_sid, close=False)
        return await _apply_verdict(raw_db, lock, verdict, detail, actor)
    # 1) repetir com a MESMA chave e parâmetros (só dentro da janela de idempotência)
    replay_note = "fora_da_janela"
    if _age_seconds(att["created_at"]) < IDEMPOTENCY_WINDOW:
        _INFLIGHT.add(attempt_id)
        try:
            session = await create_session(stripe, api_key, att["params"], att["idempotency_key"])
            try:
                await save_session(raw_db, lock["_id"], attempt_id, session)
            except Exception as e:
                logger.error("Reconciliação: sessão obtida mas não gravada (%s)", type(e).__name__)
                await mark(raw_db, lock, "creating", "replay_ok_not_saved", actor, error=type(e).__name__)
                return "unresolved", lock
            await audit(raw_db, {**lock, "session_id": session["id"]}, "check", "replay_ok", actor)
            return "ready", await raw_db.checkout_locks.find_one({"_id": lock["_id"]})
        except Exception as e:
            if classify_error(e, replay=True) == "definitive":
                await release(raw_db, lock["company_id"], lock["plan"], None, "rejected", attempt_id, actor)
                return "released", None
            replay_note = f"indeterminada:{type(e).__name__}"
        finally:
            _INFLIGHT.discard(attempt_id)
    # 2) procurar a sessão pelo attempt_id. Encontrada → estado da sessão; NÃO encontrada/incompleta → nada se prova
    found, complete = await _find_by_attempt(stripe, api_key, att)
    if found is not None:
        try:
            await save_session(raw_db, lock["_id"], attempt_id, found)
        except Exception as e:
            await mark(raw_db, lock, "creating", "found_not_saved", actor, error=type(e).__name__)
            return "unresolved", lock
        lock = {**lock, "session_id": found["id"], "url": found.get("url")}
        verdict = {"complete": "paid_pending", "expired": "terminal_unpaid", "open": "open"}.get(found["status"], "unknown")
        return await _apply_verdict(raw_db, lock, verdict, {"via": "list", "status": found["status"]}, actor)
    await mark(raw_db, lock, "creating", "unresolved", actor, replay=replay_note, list_complete=complete, found=False)
    return "unresolved", await raw_db.checkout_locks.find_one({"_id": lock["_id"]})


async def verify(raw_db, stripe, api_key: str, lock: dict, actor: str):
    """«Verificar de novo» pedido pelo utilizador/Super Admin: reconcilia sem abrir nova compra."""
    if lock.get("state") == "creating" or not lock.get("session_id"):
        if lock.get("attempt_id") in _INFLIGHT:
            return "unresolved", lock
        return await reconcile(raw_db, stripe, api_key, lock, actor)
    verdict, detail = await check_session(stripe, api_key, lock["session_id"], close=False)
    return await _apply_verdict(raw_db, lock, verdict, detail, actor)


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
            return "block", {"code": "checkout_creation_unconfirmed", "pending": _public(new or lock),
                             "detail": "Não foi possível confirmar se a compra anterior chegou a ser criada. Não foi iniciada nenhuma nova cobrança; volte a verificar daqui a pouco."}
        if lock.get("plan") != plan and not _is_stale(lock) and state not in ("uncertain", "paid_pending"):
            return "block", {"code": "other_checkout_open", "pending": _public(lock),
                             "detail": f"Tem uma compra do Domus {lock.get('plan', '').capitalize()} em aberto. Retome-a ou cancele-a antes de iniciar outra."}
        if not _is_stale(lock) and state == "ready":
            return "resume", lock
        # reserva caducada/incerta/por confirmar: só prova POSITIVA liberta (o prazo local sozinho não prova nada)
        sid = lock.get("session_id")
        if not sid:
            await raw_db.checkout_locks.update_one({"_id": lid}, {"$set": {"state": "creating", "unresolved": True}})
            continue
        verdict, detail = await check_session(stripe, api_key, sid, close=True)
        if verdict == "terminal_unpaid":
            await release(raw_db, company_id, lock.get("plan", plan), sid, "expired", lock.get("attempt_id"))
            continue
        if verdict == "paid_pending" or lock.get("state") == "paid_pending":
            await mark(raw_db, lock, "paid_pending", "paid_pending" if verdict == "paid_pending" else "kept_paid_pending", **detail)
            cur = await raw_db.checkout_locks.find_one({"_id": lock["_id"]})
            return "block", {"code": "payment_being_confirmed", "pending": _public(cur),
                             "detail": "O pagamento anterior já foi concluído e está a ser confirmado. Não foi iniciada nenhuma nova cobrança."}
        await mark(raw_db, lock, "uncertain", "unknown", **detail)
        cur = await raw_db.checkout_locks.find_one({"_id": lock["_id"]})
        return "block", {"code": "checkout_state_uncertain", "pending": _public(cur),
                         "detail": "Não foi possível confirmar o estado da compra anterior. Não foi iniciada nenhuma nova cobrança; volte a verificar daqui a pouco."}
    return "block", {"code": "checkout_busy", "pending": None,
                     "detail": "Há uma compra a ser preparada. Aguarde um instante e tente de novo."}
