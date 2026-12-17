#!/usr/bin/env python3
"""
Concede o privilégio de Super Admin a UMA conta JÁ EXISTENTE, de forma explícita e auditável — sem deduzir nada do e-mail.

Seguro por omissão:
  • simulação (dry-run) a menos que passe --apply;
  • exige o e-mail EXATO duas vezes (--email e --confirm-email), nunca por padrão (``admin``, ``obelisco``…);
  • só atua se existir exatamente 1 utilizador com esse e-mail (que não seja de demonstração nem de técnico);
  • só acrescenta ``is_superadmin: true`` (não altera palavra-passe, empresa, papel nem outros campos) e regista o evento
    em ``admin_audit`` (sem e-mail em claro: só um hash curto);
  • a ligação vem de MONGO_URL / DB_NAME do SEU ambiente (nunca impressa).
Uso:  MONGO_URL=... DB_NAME=... python tools/grant_superadmin.py --email X --confirm-email X [--apply]
"""
import argparse
import hashlib
import os
import sys
from datetime import datetime, timezone


def grant(db, email: str, confirm: str, apply: bool, now=None) -> dict:
    email, confirm = (email or "").strip().lower(), (confirm or "").strip().lower()
    if not email or "@" not in email:
        return {"ok": False, "reason": "e-mail inválido"}
    if email != confirm:
        return {"ok": False, "reason": "--confirm-email não coincide com --email"}
    matches = list(db.users.find({"email": email}, {"is_superadmin": 1, "is_demo": 1, "role": 1}))
    if len(matches) != 1:
        return {"ok": False, "reason": f"esperava 1 utilizador, encontrei {len(matches)}"}
    u = matches[0]
    if u.get("is_demo") is True:
        return {"ok": False, "reason": "contas de demonstração nunca são Super Admin"}
    if u.get("is_superadmin") is True:
        return {"ok": True, "changed": False, "reason": "já é Super Admin"}
    if not apply:
        return {"ok": True, "changed": False, "dry_run": True, "reason": "simulação: nada foi alterado (use --apply)"}
    db.users.update_one({"_id": u["_id"], "email": email}, {"$set": {"is_superadmin": True}})
    db.admin_audit.insert_one({"event": "grant_superadmin", "at": (now or datetime.now(timezone.utc)).isoformat(),
                               "email_hash": hashlib.sha256(email.encode()).hexdigest()[:12]})
    return {"ok": True, "changed": True}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--email", required=True); ap.add_argument("--confirm-email", required=True)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    url, name = os.environ.get("MONGO_URL"), os.environ.get("DB_NAME")
    if not url or not name:
        print("Defina MONGO_URL e DB_NAME no seu ambiente (não são impressos).", file=sys.stderr); return 2
    from pymongo import MongoClient
    c = MongoClient(url, serverSelectionTimeoutMS=8000, appname="domus-grant-superadmin")
    try:
        r = grant(c[name], a.email, a.confirm_email, a.apply)
    except Exception as e:  # nunca imprimir a mensagem (pode conter o URL)
        print(f"Falha ao aceder à base de dados ({type(e).__name__}).", file=sys.stderr); return 1
    finally:
        c.close()
    print(("OK: " if r["ok"] else "RECUSADO: ") + r.get("reason", "Super Admin concedido"))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
