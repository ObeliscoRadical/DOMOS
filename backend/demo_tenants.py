"""
Demonstrações de 24 horas (Super Admin): criação, listagem, revogação e eliminação automática.

• Criação só por Super Admin AUTENTICADO NO SERVIDOR (``is_superadmin`` persistido; nunca deduzido do e-mail).
• Empresa/tenant NOVO e vazio (sem dados de outros clientes), 1 utilizador ``role=admin`` DENTRO dessa empresa
  (nunca papel global), e-mail reservado ``.invalid`` e palavra-passe aleatória forte mostrada UMA só vez.
• Plano Complete concedido directamente (sem compra, sem cobrança, sem conversão); ``current_period_end == expires_at``.
• Prazo = criação + 24 h, não renovável; a recusa de acesso é feita pelo servidor a cada pedido (ver ``demo_core`` e
  ``multitenancy.resolve_company_context``), por isso vale mesmo com o job parado ou após um reinício.
• Eliminação: job idempotente com repetição; só apaga dados com ``company_id`` DESTE tenant e utilizadores locais a ele.
"""
import asyncio
import logging
import re
import secrets
import string
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

import demo_core
from demo_core import DEMO_MARKER, DEMO_MAX_HOURS, DEMO_EMAIL_DOMAIN, now_utc

logger = logging.getLogger(__name__)

MAX_ACTIVE_DEMOS = 25
UPLOAD_ROOTS = (Path(__file__).parent / "uploads", Path(__file__).parent / "bank_uploads")
_HEX_FILE = re.compile(r"^[0-9a-f]{32}\.[a-z0-9]{2,5}$")
_FILE_KEYS = ("file_name", "filename", "saved_name", "file_path")
_KEEP_COLLECTIONS = {"companies", "users", "demo_tenants"}


def generate_password(length: int = 20) -> str:
    """Aleatória (``secrets``), com maiúsculas, minúsculas, dígitos e símbolo; sem caracteres ambíguos."""
    upper, lower, digits, symbols = "ABCDEFGHJKLMNPQRSTUVWXYZ", "abcdefghijkmnpqrstuvwxyz", "23456789", "-_.!#"
    chars = [secrets.choice(upper), secrets.choice(lower), secrets.choice(digits), secrets.choice(symbols)]
    pool = upper + lower + digits + symbols
    chars += [secrets.choice(pool) for _ in range(length - len(chars))]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def _iso(dt):
    return dt.isoformat()


async def create_demo(raw_db, creator: dict, hash_password, default_settings: dict, default_modules: dict, base_url: str = "", ai_real: bool = False) -> dict:
    """Cria o tenant de demonstração. Devolve as credenciais (única vez)."""
    now = now_utc()
    if ai_real:
        import demo_ai
        if demo_ai.config() is None:
            raise HTTPException(status_code=409, detail={"code": "demo_ai_not_authorized",
                "message": "IA real nas demonstrações não está autorizada/configurada neste ambiente (limites e custo). A demonstração pode ser criada sem IA real."})
    rows = await raw_db.demo_tenants.find({"state": {"$in": ["active", "purging", "failed"]}}).to_list(1000)
    active = sum(1 for r in rows if (demo_core.parse_dt(r.get("expires_at")) or now) > now)
    if active >= MAX_ACTIVE_DEMOS:
        raise HTTPException(status_code=429, detail=f"Limite de {MAX_ACTIVE_DEMOS} demonstrações ativas.")
    demo_id, company_id = str(uuid.uuid4()), str(uuid.uuid4())
    tag = secrets.token_hex(4)
    expires = now + timedelta(hours=DEMO_MAX_HOURS)
    email = f"demo-{tag}-{secrets.token_hex(3)}@{DEMO_EMAIL_DOMAIN}"
    password = generate_password()
    name = f"Demonstração {tag.upper()}"
    company = {
        "id": company_id, "name": name, "slug": f"demo-{tag}", "subtitle": "", "phone": "", "email": email,
        "website": "", "address": "", "nif": "", "activities": ["eletricidade"], "status": "active", "is_default": False,
        "is_demo": True, "demo_marker": DEMO_MARKER,
        "demo": {"id": demo_id, "created_at": _iso(now), "expires_at": _iso(expires), "created_by": creator.get("id"), "renewable": False},
        # Complete sem compra: o fim do período coincide com o prazo da demonstração (e o servidor recusa tudo depois).
        "subscription": {"plan": "complete", "status": "active", "current_period_end": _iso(expires), "auto_renew": False,
                         "interval": "demo", "activation_source": "demo", "activated_by": creator.get("email"), "updated_at": _iso(now)},
        "created_at": _iso(now),
    }
    registry = {"_id": demo_id, "company_id": company_id, "created_at": _iso(now), "expires_at": _iso(expires),
                "created_by": creator.get("id"), "state": "active", "attempts": 0,
                "ai_real": bool(ai_real), "ai_calls": 0, "ai_cost_est_eur": 0.0, "next_attempt_at": _iso(expires),
                "events": [{"at": _iso(now), "event": "created"}]}
    await raw_db.demo_tenants.insert_one(registry)
    try:
        await raw_db.companies.insert_one(dict(company))
        await raw_db.system_settings.insert_one({
            **default_settings, "company_id": company_id, "activities": ["eletricidade"],
            "company_info": {**(default_settings.get("company_info") or {}), "name": name, "subtitle": "", "phone": "", "email": email,
                             "website": "", "address": "", "nif": ""}})
        await raw_db.users.insert_one({
            "email": email, "password_hash": hash_password(password), "name": "Utilizador de Demonstração", "role": "admin",
            "module_permissions": default_modules, "company_id": company_id, "company_access_ids": [company_id],
            "is_demo": True, "demo_id": demo_id, "created_at": _iso(now)})
    except Exception:
        await _purge_tenant(raw_db, registry, now)      # nada fica a meio
        raise
    logger.info("Demonstração %s criada (expira %s)", demo_id, _iso(expires))
    return {"demo_id": demo_id, "company_id": company_id, "email": email, "password": password, "expires_at": _iso(expires),
            "valid_hours": DEMO_MAX_HOURS, "login_url": (base_url.rstrip("/") + "/") if base_url else "/",
            "password_shown_once": True, "ai_real": bool(ai_real)}


def _upload_files_for(docs) -> set:
    names = set()
    for d in docs:
        for k in _FILE_KEYS:
            v = d.get(k)
            if isinstance(v, str):
                base = Path(v).name
                if _HEX_FILE.match(base):
                    names.add(base)
    return names


def _delete_files(names: set) -> int:
    n = 0
    for root in UPLOAD_ROOTS:
        if not root.exists():
            continue
        for sub in [root, *[p for p in root.iterdir() if p.is_dir()]]:
            for name in names:
                f = sub / name
                try:
                    if f.is_file() and f.resolve().is_relative_to(root.resolve()):
                        f.unlink(); n += 1
                except OSError:
                    pass
    return n


async def _purge_tenant(raw_db, registry: dict, now) -> dict:
    """Elimina só o tenant do registo. Idempotente. Lança ``DemoPurgeRefused`` perante qualquer dúvida de segurança."""
    cid = registry["company_id"]
    from multitenancy import get_default_company_id
    company = await raw_db.companies.find_one({"id": cid}, {"_id": 0})
    if company is not None:
        if not demo_core.is_demo_company(company) or (company.get("demo") or {}).get("id") != registry["_id"]:
            raise DemoPurgeRefused("empresa sem o marcador/registo de demonstração")
        if company.get("is_default") or cid == get_default_company_id():
            raise DemoPurgeRefused("empresa padrão")
    if await raw_db.stripe_payments.count_documents({"company_id": cid, "status": "activated"}):
        raise DemoPurgeRefused("empresa com pagamento ativado")
    counts, files = {}, set()
    for name in await raw_db.list_collection_names():
        if name in _KEEP_COLLECTIONS or name.startswith("system."):
            continue
        docs = await raw_db[name].find({"company_id": cid}).to_list(100000)
        if not docs:
            continue
        files |= _upload_files_for(docs)
        res = await raw_db[name].delete_many({"company_id": cid})
        counts[name] = res.deleted_count
    # utilizadores: só os LOCAIS a este tenant (nunca superadmin, nunca com acesso a outra empresa); os restantes só perdem o acesso
    users = await raw_db.users.find({"$or": [{"company_id": cid}, {"company_access_ids": cid}]}).to_list(10000)
    removed_users = 0
    for u in users:
        access = set(u.get("company_access_ids") or []) | ({u.get("company_id")} if u.get("company_id") else set())
        if u.get("company_id") == cid and access <= {cid} and u.get("is_superadmin") is not True and u.get("role") not in ("superadmin", "master", "founder"):
            await raw_db.users.delete_one({"_id": u["_id"], "company_id": cid})
            removed_users += 1
        else:
            await raw_db.users.update_one({"_id": u["_id"]}, {"$pull": {"company_access_ids": cid}})
    counts["users"] = removed_users
    deleted_files = _delete_files(files)
    res = await raw_db.companies.delete_one({"id": cid, "is_demo": True, "demo_marker": DEMO_MARKER})
    counts["companies"] = res.deleted_count
    counts["files"] = deleted_files
    return counts


class DemoPurgeRefused(Exception):
    pass


async def purge_demo(raw_db, registry: dict, now=None, reason: str = "expired") -> bool:
    """Um passo do job para uma demonstração. Nunca lança; regista tentativas e repete com recuo."""
    now = now or now_utc()
    rid = registry["_id"]
    try:
        await raw_db.demo_tenants.update_one({"_id": rid}, {"$set": {"state": "purging"}})
        counts = await _purge_tenant(raw_db, registry, now)
    except DemoPurgeRefused as e:
        await raw_db.demo_tenants.update_one({"_id": rid}, {"$set": {"state": "anomaly", "last_error": str(e)[:200]},
                                                              "$push": {"events": {"at": _iso(now), "event": "purge_refused", "reason": str(e)[:200]}}})
        logger.error("Eliminação da demonstração %s recusada: %s", rid, e)
        return False
    except Exception as e:  # noqa: BLE001 — repetir mais tarde
        attempts = int(registry.get("attempts") or 0) + 1
        delay = min(60 * (2 ** (attempts - 1)), 3600)
        await raw_db.demo_tenants.update_one({"_id": rid}, {"$set": {"state": "failed", "attempts": attempts, "last_error": type(e).__name__,
                                                                       "next_attempt_at": _iso(now + timedelta(seconds=delay))}})
        logger.error("Eliminação da demonstração %s falhou (%s); nova tentativa em %ss", rid, type(e).__name__, delay)
        return False
    await raw_db.demo_tenants.update_one({"_id": rid}, {"$set": {"state": "purged", "purged_at": _iso(now), "deleted": counts},
                                                          "$push": {"events": {"at": _iso(now), "event": f"purged:{reason}"}}})
    logger.info("Demonstração %s eliminada: %s", rid, counts)
    return True


async def sweep(raw_db, now=None) -> int:
    """Elimina tudo o que já terminou e está pendente. Seguro para correr em qualquer momento/vezes."""
    now = now or now_utc()
    n = 0
    for reg in await raw_db.demo_tenants.find({"state": {"$in": ["active", "purging", "failed"]}}).to_list(1000):
        exp = demo_core.parse_dt(reg.get("expires_at"))
        if exp is not None and exp > now:
            continue     # ainda a decorrer (um prazo ilegível conta como terminado)
        nxt = demo_core.parse_dt(reg.get("next_attempt_at"))
        if nxt and nxt > now and reg.get("state") == "failed":
            continue
        if await purge_demo(raw_db, reg, now):
            n += 1
    return n


async def run_demo_janitor(raw_db, interval: int = 60):
    """Tarefa de fundo: varre ao arrancar e depois periodicamente. Se parar, o acesso continua recusado pelo servidor."""
    while True:
        try:
            await sweep(raw_db)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            logger.error("Varrimento de demonstrações falhou (%s)", type(e).__name__)
        await asyncio.sleep(interval)


class CreateDemoInput(BaseModel):
    ai_real: bool = False      # IA real nesta demonstração: só com configuração e custo autorizados no ambiente (demo_ai)


def create_demo_router(get_current_user, raw_db, hash_password, default_settings, default_modules, base_url_fn):
    from superadmin import is_superadmin_user
    router = APIRouter(prefix="/api/superadmin/demos", tags=["superadmin-demos"])

    async def require_superadmin(user=Depends(get_current_user)):
        if not is_superadmin_user(user):
            raise HTTPException(status_code=403, detail="Acesso negado: Requer privilégios de Super Administrador")
        return user

    @router.post("")
    async def create(response: Response, body: CreateDemoInput = None, user=Depends(require_superadmin)):
        out = await create_demo(raw_db, user, hash_password, default_settings, default_modules, base_url_fn(), ai_real=bool(body and body.ai_real))
        response.headers["Cache-Control"] = "no-store"
        return out

    @router.get("")
    async def list_demos(user=Depends(require_superadmin)):
        now = now_utc()
        rows = await raw_db.demo_tenants.find({}).sort("created_at", -1).to_list(200)
        out = []
        for r in rows:
            exp = demo_core.parse_dt(r.get("expires_at"))
            ended = exp is None or now >= exp
            out.append({"demo_id": r["_id"], "created_at": r.get("created_at"), "expires_at": r.get("expires_at"),
                        "seconds_left": 0 if ended else int((exp - now).total_seconds()),
                        "status": r.get("state") if r.get("state") in ("purged", "anomaly") else ("terminada" if ended else "ativa"),
                        "purge_state": r.get("state"), "attempts": r.get("attempts", 0),
                        "ai_real": bool(r.get("ai_real")), "ai_calls": r.get("ai_calls", 0), "ai_cost_est_eur": round(r.get("ai_cost_est_eur", 0.0), 4)})
        import demo_ai
        return {"demos": out, "ai": demo_ai.status()}

    @router.post("/{demo_id}/revoke")
    async def revoke(demo_id: str, user=Depends(require_superadmin)):
        """Termina já (nunca prolonga). A empresa deixa de ter acesso de imediato; a eliminação segue o mesmo caminho."""
        reg = await raw_db.demo_tenants.find_one({"_id": demo_id})
        if not reg:
            raise HTTPException(status_code=404, detail="Demonstração não encontrada")
        now = now_utc()
        exp = demo_core.parse_dt(reg.get("expires_at"))
        if exp is None or exp > now:
            await raw_db.demo_tenants.update_one({"_id": demo_id}, {"$set": {"expires_at": _iso(now), "next_attempt_at": _iso(now)},
                                                                      "$push": {"events": {"at": _iso(now), "event": "revoked"}}})
            await raw_db.companies.update_one({"id": reg["company_id"], "is_demo": True, "demo_marker": DEMO_MARKER},
                                              {"$set": {"demo.expires_at": _iso(now)}})
            reg = await raw_db.demo_tenants.find_one({"_id": demo_id})
        ok = await purge_demo(raw_db, reg, now, reason="revoked") if reg.get("state") != "purged" else True
        return {"demo_id": demo_id, "revoked": True, "purged": bool(ok)}

    return router
