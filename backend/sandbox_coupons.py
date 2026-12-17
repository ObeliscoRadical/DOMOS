"""
Cupões de 100 % SÓ PARA SANDBOX (QA local com o Stripe em modo de teste). Nunca existem em produção.

Porta fechada por omissão: ``active()`` exige TODAS estas condições em simultâneo, senão tudo abaixo recusa:
  • SANDBOX_COUPONS_ENABLED=true (opt-in explícito);
  • STRIPE_MODE=test, chave de TESTE (sk_/rk_test_) e segredo do webhook coerentes (config Stripe válida);
  • base de dados ISOLADA: DB_NAME começa por ``domus_preview`` ou ``domus_sandbox`` e MONGO_URL aponta para esta máquina;
  • FRONTEND_URL é local (http://127.0.0.1/localhost): nunca acontece num serviço público (Render).
Um código é: gerado localmente, guardado só como hash, **de um único plano** (allowlist por plano), **de uso único** e só aceite em
checkout AUTENTICADO (administrador da empresa). Cada código gera um cupão Stripe de 100 % com max_redemptions=1.
A confirmação paga NÃO é afrouxada: o total zero só é aceite quando a sessão corresponde a um código reservado para esse plano e empresa,
com desconto igual ao preço do plano, e nunca fora desta porta.
"""
import hashlib
import secrets
from datetime import datetime, timezone
from typing import Dict, List, Optional
from urllib.parse import urlparse

import os

import stripe_config as cfg

COLLECTION = "sandbox_coupons"
PLAN_TAG = {"start": "START", "pro": "PRO", "complete": "COMPLETE"}
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"        # sem 0/O/1/I
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1", "[::1]")


def _flag() -> bool:
    return (os.environ.get("SANDBOX_COUPONS_ENABLED") or "").strip().lower() in ("true", "1")


def _local_url(value: str) -> bool:
    try:
        return (urlparse(value.split(",")[0].strip()).hostname or "") in ("127.0.0.1", "localhost", "::1")
    except Exception:
        return False


def _isolated_db() -> bool:
    name = os.environ.get("DB_NAME") or ""
    mongo = os.environ.get("MONGO_URL") or ""
    host_ok = any(h in mongo for h in ("//localhost", "//127.0.0.1", "//[::1]"))
    return name.startswith(("domus_preview", "domus_sandbox")) and host_ok


def active() -> bool:
    """Só verdadeiro num ambiente de teste local isolado (ver cabeçalho). Qualquer dúvida ⇒ falso."""
    return bool(_flag() and cfg.configured_mode() == "test" and cfg.key_mode() == "test" and cfg.config_valid()
                and _isolated_db() and _local_url(os.environ.get("FRONTEND_URL") or ""))


def _hash(code: str) -> str:
    return hashlib.sha256((code or "").strip().upper().encode()).hexdigest()


def new_code(plan_id: str) -> str:
    return f"SBX-{PLAN_TAG[plan_id]}-" + "".join(secrets.choice(_ALPHABET) for _ in range(10))


async def generate(raw_db, plans=("start", "pro", "complete")) -> Dict[str, str]:
    """Gera UM código por plano (devolve-os em claro uma única vez; a BD só guarda o hash). Exige ``active()``."""
    if not active():
        raise RuntimeError("Cupões de sandbox indisponíveis neste ambiente.")
    out: Dict[str, str] = {}
    for p in plans:
        code = new_code(p)
        await raw_db[COLLECTION].insert_one({"code_hash": _hash(code), "plan": p, "status": "available",
                                             "created_at": datetime.now(timezone.utc).isoformat()})
        out[p] = code
    return out


async def reserve(raw_db, code: str, plan_id: str, company_id: str) -> Optional[Dict]:
    """Reserva atómica: o código tem de existir, ser DESTE plano e estar disponível. Devolve o documento ou None (mensagem única ao cliente)."""
    if not active() or not code:
        return None
    return await raw_db[COLLECTION].find_one_and_update(
        {"code_hash": _hash(code), "plan": plan_id, "status": "available"},
        {"$set": {"status": "reserved", "company_id": company_id, "reserved_at": datetime.now(timezone.utc).isoformat()}})


async def attach_session(raw_db, doc_id, session_id: str, stripe_coupon_id: str) -> None:
    await raw_db[COLLECTION].update_one({"_id": doc_id}, {"$set": {"session_id": session_id, "stripe_coupon_id": stripe_coupon_id}})


async def give_back(raw_db, doc_id) -> None:
    """Só quando NADA foi criado no Stripe: o código volta a estar disponível."""
    await raw_db[COLLECTION].update_one({"_id": doc_id, "status": "reserved"},
                                        {"$set": {"status": "available"}, "$unset": {"company_id": "", "reserved_at": "", "session_id": "", "stripe_coupon_id": ""}})


async def confirm_zero_total(raw_db, obj: dict, plan_id: str, company_id: str, expected_cents: int) -> bool:
    """Confirma uma sessão de total zero e marca o código como USADO (uma só vez). Qualquer incoerência ⇒ falso (nada é ativado)."""
    if not active():
        return False
    td = obj.get("total_details") or {}
    if (obj.get("livemode") is not False or obj.get("amount_total") != 0 or (obj.get("currency") or "").lower() != "eur"
            or obj.get("amount_subtotal") != expected_cents or td.get("amount_discount") != expected_cents
            or (obj.get("metadata") or {}).get("sandbox_coupon") != "true"):
        return False
    got = await raw_db[COLLECTION].find_one_and_update(
        {"session_id": obj.get("id"), "plan": plan_id, "company_id": company_id, "status": "reserved"},
        {"$set": {"status": "used", "used_at": datetime.now(timezone.utc).isoformat()}})
    return bool(got)


async def status(raw_db) -> List[Dict]:
    """Estado sem códigos: por plano, quantos disponíveis/reservados/usados."""
    rows = await raw_db[COLLECTION].find({}, {"_id": 0, "plan": 1, "status": 1}).to_list(100)
    return rows
