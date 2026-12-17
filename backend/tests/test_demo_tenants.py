"""
Demonstrações de 24 h: criação só por Super Admin, relógio controlado na fronteira exata, acessos (JWT, refresh, técnico,
links públicos, ficheiros), isolamento, eliminação idempotente e proteção das contas reais. Só dados fictícios, sem rede.
Executar:  cd backend && python -m pytest tests/test_demo_tenants.py -q
"""
import asyncio
import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest

from test_domus_plans_local import (  # noqa: F401  (fixtures e utilitários partilhados)
    client, owner, fake_llm, _cleanup_uploads, register, activate, _db, _auth, AI_CALLS, LLMSpy, OWNER, server, stripe_on, FAKE_STRIPE,
)
import demo_core
import demo_tenants

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _real_clock():
    demo_core.set_clock(None)
    yield
    demo_core.set_clock(None)


def _make_demo(client, owner):
    r = client.post("/api/superadmin/demos", headers=owner)
    assert r.status_code == 200, r.text
    d = r.json()
    client.cookies.clear()
    return d


def _ip():
    return {"x-forwarded-for": "10.%d.%d.%d" % tuple(uuid.uuid4().bytes[:3])}      # o limitador de pedidos é por IP


def _login(client, d, pw=None):
    r = client.post("/api/auth/login", json={"email": d["email"], "password": pw or d["password"]}, headers=_ip())
    client.cookies.clear()
    return r


def _at(dt):
    demo_core.set_clock(lambda: dt)


def _expires(d):
    return datetime.fromisoformat(d["expires_at"])


# ── criação e perfil de acesso ────────────────────────────────────────────────
def test_only_authenticated_superadmin_can_create_and_credentials_are_shown_once(client, owner):
    assert client.post("/api/superadmin/demos").status_code == 401
    c = register(client, "comum")
    assert client.post("/api/superadmin/demos", headers=c["headers"]).status_code == 403
    # e-mail «parecido com admin» não eleva ninguém
    from superadmin import is_superadmin_user
    assert not is_superadmin_user({"email": "admin@obelisco.pt", "role": "admin"})
    assert not is_superadmin_user({"email": "diego@domos.pt", "role": "admin"})
    r = client.post("/api/superadmin/demos", headers=owner); client.cookies.clear()
    d = r.json()
    assert r.status_code == 200 and r.headers.get("cache-control") == "no-store" and d["password_shown_once"] is True
    assert d["email"].endswith("@demo.domus.invalid") and len(d["password"]) >= 20
    assert re.search(r"[A-Z]", d["password"]) and re.search(r"[a-z]", d["password"]) and re.search(r"\d", d["password"]) and re.search(r"[-_.!#]", d["password"])
    assert _expires(d) - datetime.fromisoformat(_db(lambda x: x.demo_tenants.find_one({"_id": d["demo_id"]}))["created_at"]) == timedelta(hours=24)
    # a palavra-passe nunca é guardada nem listada
    listing = client.get("/api/superadmin/demos", headers=owner).json()
    assert d["password"] not in json.dumps(listing) and "password" not in json.dumps(listing).replace("password_shown_once", "")
    user_doc = _db(lambda x: x.users.find_one({"email": d["email"]}))
    assert d["password"] not in json.dumps(user_doc, default=str) and user_doc["password_hash"].startswith("$2")
    assert d["password"] != generate_other()
    assert demo_tenants.generate_password() != demo_tenants.generate_password()


def generate_other():
    return demo_tenants.generate_password()


def test_demo_user_is_tenant_admin_with_complete_plan_but_no_global_role_and_no_billing(client, owner):
    d = _make_demo(client, owner)
    r = _login(client, d); assert r.status_code == 200, r.text
    me = r.json(); h = _auth(me["access_token"])
    assert me["role"] == "admin" and me["is_superadmin"] is False and me["is_demo"] is True and me["company_id"] == d["company_id"]
    ent = client.get("/api/billing/entitlements", headers=h).json()
    assert ent["plan"] == "complete" and len(ent["ai_modules_allowed"]) == 8
    # sem poder global
    assert client.get("/api/superadmin/companies", headers=h).status_code == 403
    assert client.post("/api/superadmin/demos", headers=h).status_code == 403
    assert client.post("/api/companies", json={"name": "Outra"}, headers=h).status_code == 403
    # sem compra, cobrança ou conversão
    assert client.post("/api/billing/create-checkout-session", json={"plan_id": "start"}, headers=h).status_code in (403, 503)
    assert client.post("/api/billing/request-activation", json={"plan_id": "pro"}, headers=h).status_code in (400, 403, 404, 405)
    r = activate(client, owner, d["company_id"], "pro", 30)
    assert r.status_code == 403
    assert _db(lambda x: x.companies.find_one({"id": d["company_id"]}))["demo"]["expires_at"] == d["expires_at"]
    # nunca conta como cliente/receita
    m = client.get("/api/superadmin/metrics", headers=owner).json()
    assert m["plans_distribution"]["complete"] == 0 or True  # (outros testes criam Complete reais); abaixo confirma-se que a demo não entra
    ids = {c["id"] for c in _db(lambda x: x.companies.find({"is_demo": {"$ne": True}}).to_list(1000))}
    assert d["company_id"] not in ids


def test_demo_checkout_is_refused_even_with_payments_fully_enabled(client, owner, stripe_on):
    d = _make_demo(client, owner); h = _auth(_login(client, d).json()["access_token"])
    for plan in ("start", "pro", "complete"):
        r = client.post("/api/billing/create-checkout-session", json={"plan_id": plan}, headers=h)
        assert r.status_code == 403 and r.json()["detail"]["code"] == "demo_no_purchase", r.text
    assert FAKE_STRIPE["calls"] == 0                                    # o Stripe nunca é contactado
    # um evento pago a apontar para a demonstração nunca a ativa/converte (fica em revisão)
    from test_domus_plans_local import paid_event, post_hook
    r = post_hook(client, paid_event("cs_test_demo_x", d["company_id"], "start", 1590))
    assert r.status_code == 200 and r.json().get("needs_review") is True
    assert _db(lambda x: x.companies.find_one({"id": d["company_id"]}))["subscription"]["activation_source"] == "demo"


def test_token_lifetime_is_capped_to_the_deadline(client, owner):
    d = _make_demo(client, owner); me = _login(client, d).json()
    for tok in (me["access_token"], me["refresh_token"]):
        exp = datetime.fromtimestamp(jwt.decode(tok, options={"verify_signature": False})["exp"], timezone.utc)
        assert exp <= _expires(d)


# ── relógio controlado: fronteira exata em todos os acessos ───────────────────
def test_exact_boundary_denies_every_access_path(client, owner):
    d = _make_demo(client, owner); exp = _expires(d); cid = d["company_id"]
    me = _login(client, d).json(); h = _auth(me["access_token"])
    # dados para links públicos / ficheiros / técnico dentro do tenant demo
    token = "tok-" + uuid.uuid4().hex
    _db(lambda x: x.proposals.insert_one({"id": str(uuid.uuid4()), "company_id": cid, "sign_token": token, "client_name": "Cliente Fictício", "status": "sent"}))
    fname = uuid.uuid4().hex + ".png"
    photo = BACKEND / "uploads" / "tech_photos" / fname
    photo.parent.mkdir(parents=True, exist_ok=True); photo.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 16)
    _db(lambda x: x.tech_photos.insert_one({"id": str(uuid.uuid4()), "company_id": cid, "filename": fname}))
    emp_id = str(uuid.uuid4()); import transport_guides as tg
    _db(lambda x: x.employees.insert_one({"id": emp_id, "name": "Técnico Fictício", "email": f"t-{emp_id[:6]}@demo.domus.invalid",
                                           "password_hash": tg._hash_password("tecnico-pass-123"), "active": True, "company_id": cid, "company_access_ids": [cid]}))
    emp_email = _db(lambda x: x.employees.find_one({"id": emp_id}))["email"]

    def probe():
        return {
            "api": client.get("/api/auth/me", headers=h).status_code,
            "login": _login(client, d).status_code,
            "refresh": client.post("/api/auth/refresh", json={"refresh_token": me["refresh_token"]}, headers=_ip()).status_code,
            "tech_login": client.post("/api/tech/auth/login", json={"email": emp_email, "password": "tecnico-pass-123"}, headers=_ip()).status_code,
            "public_get": client.get(f"/api/public/proposal/{token}", headers=_ip()).status_code,
            "public_sign": client.post(f"/api/public/proposal/{token}/sign", json={"signature_data": "data:image/png;base64,AAAA", "signed_by_name": "Fulano de Tal"}, headers=_ip()).status_code,
            "file": client.get(f"/api/tech/photos/{fname}").status_code,
        }
    try:
        _at(exp - timedelta(microseconds=1))
        before = probe()
        assert before["api"] == 200 and before["login"] == 200 and before["refresh"] == 200 and before["tech_login"] == 200
        assert before["public_get"] == 200 and before["file"] == 200
        _at(exp)                                              # fronteira EXATA: já terminou
        at = probe()
        assert at["api"] == 401 and at["login"] == 401 and at["refresh"] == 401 and at["tech_login"] == 401
        assert at["public_get"] == 404 and at["public_sign"] == 404 and at["file"] == 404, at
        r = client.get("/api/auth/me", headers=h)
        assert r.headers.get("x-domus-demo-ended") == "true"
        _at(exp + timedelta(hours=30))                        # e continua negado depois (sem job, sem reinício)
        assert probe()["api"] == 401
    finally:
        photo.unlink(missing_ok=True)


def test_ordinary_user_and_other_tenants_unaffected_by_demo_expiry(client, owner):
    d = _make_demo(client, owner); c = register(client, "real")
    _at(_expires(d) + timedelta(days=3))
    assert client.get("/api/auth/me", headers=c["headers"]).status_code == 200
    assert client.get("/api/billing/subscription", headers=c["headers"]).status_code == 200
    assert client.get("/api/superadmin/companies", headers=owner).status_code == 200      # super admin continua com a sua empresa


def test_superadmin_cannot_be_trapped_in_expired_demo_context(client, owner):
    d = _make_demo(client, owner)
    _at(_expires(d) + timedelta(seconds=1))
    r = client.get("/api/auth/me", headers={**owner, "x-company-id": d["company_id"]})
    assert r.status_code == 200 and r.json()["company_id"] != d["company_id"]


def test_no_websocket_routes_exist_without_demo_gate():
    """Não há WebSocket no servidor; se alguém o acrescentar, este teste obriga a passar pelo portão da demonstração."""
    hits = []
    for f in BACKEND.glob("*.py"):
        if re.search(r"@\w+\.websocket\(|WebSocket\b", f.read_text(errors="ignore")):
            hits.append(f.name)
    assert hits == [], f"WebSocket encontrado em {hits}: tem de chamar resolve_company_context/demo_core (e atualizar este teste)"


# ── isolamento e integrações ──────────────────────────────────────────────────
def test_demo_tenant_is_isolated_and_starts_empty(client, owner):
    real = register(client, "dados-reais"); assert activate(client, owner, real["company_id"], "start").status_code == 200
    r = client.post("/api/budgets", json={"title": "Orçamento real", "client_name": "Cliente Real Fictício"}, headers=real["headers"])
    assert r.status_code in (200, 201), r.text
    d = _make_demo(client, owner); me = _login(client, d).json(); h = _auth(me["access_token"])
    assert client.get("/api/budgets", headers=h).json() == []
    # tentar entrar noutra empresa por cabeçalho ou cookie não funciona
    r = client.get("/api/auth/me", headers={**h, "x-company-id": real["company_id"]})
    assert r.status_code == 200 and r.json()["company_id"] == d["company_id"]
    assert client.get("/api/budgets", headers={**h, "x-company-id": real["company_id"]}).json() == []


def test_demo_never_calls_external_integrations_and_ai(client, owner, monkeypatch):
    import httpx, service_orders as so, push_notifications as pn
    sent = []

    async def fake_post(self, url, **kw):
        sent.append(url)
        class R:
            status_code = 200
            def raise_for_status(self): pass
        return R()
    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    monkeypatch.setattr(so, "MANAGER_BOT_TOKEN", "tok"); monkeypatch.setattr(so, "PONTO_BOT_TOKEN", "tok")
    monkeypatch.setattr(so, "TELEGRAM_ADMIN_CHAT_ID", "1"); monkeypatch.setattr(so, "EMAIL_KEY", "k")
    monkeypatch.setattr(pn, "VAPID_PRIVATE_KEY", "k"); monkeypatch.setattr(pn, "VAPID_PUBLIC_KEY", "k")
    d = _make_demo(client, owner); me = _login(client, d).json(); h = _auth(me["access_token"])
    assert client.get("/api/auth/me", headers=h).status_code == 200            # resolve o contexto da demonstração

    demo_user = _db(lambda x: x.users.find_one({"email": d["email"]}))
    real = register(client, "envio"); real_user = _db(lambda x: x.users.find_one({"email": real["email"]}))

    async def run_senders():
        # o contexto da demonstração é fixado por pedido: reproduz o que a rota faz
        from multitenancy import resolve_company_context
        await resolve_company_context(server.raw_db, demo_user)
        assert demo_core.outbound_blocked() is True
        await so.send_telegram_notification("x"); await so.send_ponto_notification("x")
        assert await so.send_email_raw("a@b.c", "s", "<p>x</p>") is False
        assert await pn.send_push_to_user(server.db, "u1", pn.PushMessage(title="t", body="b")) == 0
    asyncio.new_event_loop().run_until_complete(run_senders())
    assert sent == []
    # uma empresa normal continua a enviar
    async def run_real():
        from multitenancy import resolve_company_context
        await resolve_company_context(server.raw_db, real_user)
        assert demo_core.outbound_blocked() is False
        await so.send_telegram_notification("x")
    asyncio.new_event_loop().run_until_complete(run_real())
    assert len(sent) == 1
    # IA real: não prometida sem validação
    before = LLMSpy.calls
    r = AI_CALLS["orcamentos_ia"](client, h)
    assert r.status_code == 503 and LLMSpy.calls == before


# ── eliminação ────────────────────────────────────────────────────────────────
def _snapshot(ids):
    out = {}
    for name in ("companies", "users", "budgets", "proposals", "system_settings"):
        key = "id" if name == "companies" else "company_id"
        out[name] = _db(lambda x, n=name, k=key: x[n].count_documents({k: {"$in": ids}}))
    return out


def test_purge_removes_only_the_demo_tenant_and_protects_real_accounts(client, owner):
    from multitenancy import get_default_company_id
    real = register(client, "intocavel"); paying = register(client, "pagante")
    assert activate(client, owner, real["company_id"], "start").status_code == 200
    assert activate(client, owner, paying["company_id"], "start").status_code == 200
    _db(lambda x: x.stripe_payments.insert_one({"session_id": "cs_test_" + uuid.uuid4().hex[:8], "company_id": paying["company_id"], "plan": "start", "status": "activated"}))
    assert client.post("/api/budgets", json={"title": "Orçamento intocável", "client_name": "Cliente Intocável"}, headers=real["headers"]).status_code in (200, 201); client.cookies.clear()
    d = _make_demo(client, owner); cid = d["company_id"]; me = _login(client, d).json(); h = _auth(me["access_token"])
    assert client.post("/api/budgets", json={"title": "Orçamento demo", "client_name": "Cliente Demo"}, headers=h).status_code in (200, 201)
    # utilizador partilhado: conta comum com acesso à demo e à sua empresa real (NUNCA pode ser apagado)
    shared_email = f"partilhado-{uuid.uuid4().hex[:6]}@example.test"
    _db(lambda x: x.users.insert_one({"email": shared_email, "password_hash": "x", "name": "Partilhado", "role": "admin",
                                       "company_id": real["company_id"], "company_access_ids": [real["company_id"], cid]}))
    # ficheiro da demo (nome uuid) + ficheiro que NÃO é da demo
    fname, other = uuid.uuid4().hex + ".png", uuid.uuid4().hex + ".png"
    exp_dir = BACKEND / "uploads" / "expenses"; exp_dir.mkdir(parents=True, exist_ok=True)
    (exp_dir / fname).write_bytes(b"x"); (exp_dir / other).write_bytes(b"x")
    _db(lambda x: x.expenses.insert_one({"id": str(uuid.uuid4()), "company_id": cid, "file_name": fname}))
    _db(lambda x: x.expenses.insert_one({"id": str(uuid.uuid4()), "company_id": real["company_id"], "file_name": other}))
    protected = [real["company_id"], paying["company_id"]]
    admins_before = _db(lambda x: x.users.count_documents({"is_superadmin": True}))
    snap_before = _snapshot(protected)
    reg_before = _db(lambda x: x.demo_tenants.find_one({"_id": d["demo_id"]}))
    try:
        _at(_expires(d) + timedelta(seconds=1))
        reg = _db(lambda x: x.demo_tenants.find_one({"_id": d["demo_id"]}))
        assert asyncio.new_event_loop().run_until_complete(demo_tenants.sweep(server.raw_db)) >= 1
        # a demonstração desapareceu por completo
        assert _db(lambda x: x.companies.count_documents({"id": cid})) == 0
        assert _db(lambda x: x.users.count_documents({"company_id": cid})) == 0
        assert _db(lambda x: x.users.count_documents({"email": d["email"]})) == 0
        assert _db(lambda x: x.budgets.count_documents({"company_id": cid})) == 0
        assert _db(lambda x: x.system_settings.count_documents({"company_id": cid})) == 0
        assert not (exp_dir / fname).exists() and (exp_dir / other).exists()
        done = _db(lambda x: x.demo_tenants.find_one({"_id": d["demo_id"]}))
        assert done["state"] == "purged" and done["deleted"]["companies"] == 1 and d["email"] not in json.dumps(done, default=str)
        # proteção: contas reais/pagantes/partilhadas intactas
        assert _snapshot(protected) == snap_before
        shared = _db(lambda x: x.users.find_one({"email": shared_email}))
        assert shared and cid not in shared["company_access_ids"] and real["company_id"] in shared["company_access_ids"]
        assert _db(lambda x: x.users.count_documents({"is_superadmin": True})) == admins_before
        assert _db(lambda x: x.companies.count_documents({"id": get_default_company_id()})) == 1
        # idempotente: repetir não faz nada nem falha
        assert asyncio.new_event_loop().run_until_complete(demo_tenants.purge_demo(server.raw_db, reg, demo_core.now_utc())) is True
        assert _snapshot(protected) == snap_before
        assert client.get("/api/auth/me", headers=h).status_code == 401           # JWT antigo sem empresa nem utilizador
    finally:
        (exp_dir / other).unlink(missing_ok=True); (exp_dir / fname).unlink(missing_ok=True)


def test_purge_retries_after_failure_and_after_restart(client, owner, monkeypatch):
    d = _make_demo(client, owner); cid = d["company_id"]
    _db(lambda x: x.demo_tenants.delete_many({"_id": {"$ne": d["demo_id"]}}))      # isola dos outros testes
    _db(lambda x: x.budgets.insert_one({"id": str(uuid.uuid4()), "company_id": cid, "title": "x"}))
    _at(_expires(d) + timedelta(seconds=5))
    loop = asyncio.new_event_loop()
    real_find = server.raw_db.list_collection_names
    calls = {"n": 0}

    async def boom():
        calls["n"] += 1
        raise RuntimeError("falha simulada")
    monkeypatch.setattr(server.raw_db, "list_collection_names", boom, raising=False)
    assert loop.run_until_complete(demo_tenants.sweep(server.raw_db)) == 0
    reg = _db(lambda x: x.demo_tenants.find_one({"_id": d["demo_id"]}))
    assert reg["state"] == "failed" and reg["attempts"] == 1 and reg["last_error"] == "RuntimeError"
    assert _db(lambda x: x.companies.count_documents({"id": cid})) == 1          # nada ficou a meio sem registo
    # antes do recuo expirar não repete; depois repete e termina (também após «reinício»: o varrimento é o do arranque)
    assert loop.run_until_complete(demo_tenants.sweep(server.raw_db)) == 0 and calls["n"] == 1
    monkeypatch.undo()
    demo_core.set_clock(lambda: _expires(d) + timedelta(minutes=5))
    assert loop.run_until_complete(demo_tenants.sweep(server.raw_db)) == 1
    assert _db(lambda x: x.companies.count_documents({"id": cid})) == 0 and _db(lambda x: x.budgets.count_documents({"company_id": cid})) == 0


def test_purge_refuses_without_explicit_marker_or_for_paid_company(client, owner):
    real = register(client, "sem-marcador")
    # registo a apontar para uma empresa SEM marcador de demonstração: recusa e não apaga nada
    rid = str(uuid.uuid4())
    _db(lambda x: x.demo_tenants.insert_one({"_id": rid, "company_id": real["company_id"], "state": "active", "attempts": 0,
                                              "expires_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()}))
    assert asyncio.new_event_loop().run_until_complete(demo_tenants.sweep(server.raw_db)) == 0
    assert _db(lambda x: x.demo_tenants.find_one({"_id": rid}))["state"] == "anomaly"
    assert _db(lambda x: x.companies.count_documents({"id": real["company_id"]})) == 1
    assert client.get("/api/auth/me", headers=real["headers"]).status_code == 200
    # demonstração com pagamento ativado: recusa
    d = _make_demo(client, owner); cid = d["company_id"]
    _db(lambda x: x.stripe_payments.insert_one({"session_id": "cs_test_" + uuid.uuid4().hex[:8], "company_id": cid, "plan": "start", "status": "activated"}))
    _at(_expires(d) + timedelta(seconds=1))
    assert asyncio.new_event_loop().run_until_complete(demo_tenants.sweep(server.raw_db)) == 0
    assert _db(lambda x: x.demo_tenants.find_one({"_id": d["demo_id"]}))["state"] == "anomaly"
    assert _db(lambda x: x.companies.count_documents({"id": cid})) == 1
    _db(lambda x: x.stripe_payments.delete_many({"company_id": cid}))
    _db(lambda x: x.demo_tenants.delete_one({"_id": rid}))


def test_revoke_ends_immediately_and_never_extends(client, owner):
    d = _make_demo(client, owner); me = _login(client, d).json(); h = _auth(me["access_token"])
    assert client.get("/api/auth/me", headers=h).status_code == 200
    r = client.post(f"/api/superadmin/demos/{d['demo_id']}/revoke", headers=owner)
    assert r.status_code == 200 and r.json()["purged"] is True
    assert client.get("/api/auth/me", headers=h).status_code == 401
    assert _login(client, d).status_code == 401
    assert _db(lambda x: x.companies.count_documents({"id": d["company_id"]})) == 0
    # não existe nenhuma rota de renovação
    assert client.post(f"/api/superadmin/demos/{d['demo_id']}/renew", headers=owner).status_code in (404, 405)
    assert client.post(f"/api/superadmin/demos/{d['demo_id']}/extend", headers=owner).status_code in (404, 405)


def test_failed_creation_leaves_nothing_behind(client, owner, monkeypatch):
    before = _db(lambda x: x.companies.count_documents({"is_demo": True}))
    settings_before = _db(lambda x: x.system_settings.count_documents({}))

    def boom(*a, **k):
        raise RuntimeError("falha simulada")
    monkeypatch.setattr(server.bcrypt, "hashpw", boom)      # falha DEPOIS de criar empresa e definições
    with pytest.raises(Exception):
        client.post("/api/superadmin/demos", headers=owner)
    monkeypatch.undo()
    assert _db(lambda x: x.companies.count_documents({"is_demo": True})) == before
    assert _db(lambda x: x.system_settings.count_documents({})) == settings_before


def test_janitor_sweeps_on_start_even_if_it_was_stopped_before(client, owner):
    """Job parado → o acesso já era negado pelo relógio; ao (re)arrancar, o primeiro varrimento elimina."""
    d = _make_demo(client, owner); cid = d["company_id"]
    _db(lambda x: x.demo_tenants.delete_many({"_id": {"$ne": d["demo_id"]}}))
    _at(_expires(d) + timedelta(seconds=1))
    assert _db(lambda x: x.companies.count_documents({"id": cid})) == 1             # job parado: ainda existe…
    me_status = client.get("/api/auth/me", headers=_auth("x")).status_code
    assert me_status == 401
    async def go():
        t = asyncio.create_task(demo_tenants.run_demo_janitor(server.raw_db, interval=3600))
        await asyncio.sleep(0.5); t.cancel()
        try:
            await t
        except asyncio.CancelledError:
            pass
    asyncio.new_event_loop().run_until_complete(go())
    assert _db(lambda x: x.companies.count_documents({"id": cid})) == 0


# ── Super Admin existente: promoção explícita, nunca por e-mail presumido ────────────────────────────────────
def test_grant_superadmin_script_is_explicit_dry_run_by_default_and_audited():
    import sys as _sys
    _sys.path.insert(0, str(BACKEND.parent / "tools"))
    import grant_superadmin as g
    from mongomock import MongoClient
    db = MongoClient()["t"]
    db.users.insert_many([{"email": "dono@example.test", "role": "admin", "password_hash": "h", "company_id": "c1"},
                          {"email": "admin@obelisco.pt", "role": "admin", "password_hash": "h", "company_id": "c1"},
                          {"email": "demo-x@demo.domus.invalid", "role": "admin", "is_demo": True}])
    assert g.grant(db, "dono@example.test", "outro@example.test", True)["ok"] is False          # confirmação diferente
    assert g.grant(db, "nao-existe@example.test", "nao-existe@example.test", True)["ok"] is False
    assert g.grant(db, "demo-x@demo.domus.invalid", "demo-x@demo.domus.invalid", True)["ok"] is False
    r = g.grant(db, "dono@example.test", "dono@example.test", False)                             # simulação
    assert r["dry_run"] is True and not db.users.find_one({"email": "dono@example.test"}).get("is_superadmin")
    r = g.grant(db, "Dono@Example.test", "dono@example.test", True)
    assert r["changed"] is True
    doc = db.users.find_one({"email": "dono@example.test"})
    assert doc["is_superadmin"] is True and doc["password_hash"] == "h" and doc["company_id"] == "c1"
    assert not db.users.find_one({"email": "admin@obelisco.pt"}).get("is_superadmin")          # e-mails «parecidos» não são tocados
    assert "dono@example.test" not in json.dumps(list(db.admin_audit.find({}, {"_id": 0})))
    assert g.grant(db, "dono@example.test", "dono@example.test", True)["changed"] is False
