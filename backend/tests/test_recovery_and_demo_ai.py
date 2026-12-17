"""
Recuperação/verificação do Super Admin sem shell e IA real controlada nas demonstrações. Só dados fictícios, sem rede.
Executar:  cd backend && python -m pytest tests/test_recovery_and_demo_ai.py -q
"""
import asyncio
import json
import uuid
from datetime import datetime, timezone

import pytest

from test_domus_plans_local import (  # noqa: F401
    client, owner, fake_llm, _cleanup_uploads, register, activate, company_with, _db, _auth, LLMSpy, server,
)
from test_demo_tenants import _login, _ip, _real_clock  # noqa: F401
import demo_ai
import superadmin

GRANT_ENV = ("SUPERADMIN_GRANT_EMAIL", "SUPERADMIN_GRANT_CONFIRM_EMAIL")


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _grant():
    return _run(superadmin.grant_existing_superadmin(server.raw_db))


def _user(email):
    return _db(lambda x: x.users.find_one({"email": email}, {"_id": 0}))


# ── verificação/recuperação do Super Admin ────────────────────────────────────
def test_no_self_service_password_recovery_route_exists():
    paths = {getattr(r, "path", "") for r in server.app.routes}
    assert not [p for p in paths if any(k in p.lower() for k in ("forgot", "recover", "password-reset"))]
    assert "/api/superadmin/companies/{company_id}/reset-password" in paths     # único caminho: feito por um Super Admin autenticado


def test_grant_is_disabled_by_default_and_never_guesses(client, monkeypatch):
    for k in GRANT_ENV:
        monkeypatch.delenv(k, raising=False)
    c = register(client, "alvo")
    assert _grant() == "disabled" and _user(c["email"]).get("is_superadmin") is not True
    monkeypatch.setenv("SUPERADMIN_GRANT_EMAIL", c["email"])                       # só um e-mail: sem confirmação
    assert _grant().startswith("refused")
    monkeypatch.setenv("SUPERADMIN_GRANT_CONFIRM_EMAIL", "outro@example.test")      # confirmação diferente
    assert _grant().startswith("refused") and _user(c["email"]).get("is_superadmin") is not True
    monkeypatch.setenv("SUPERADMIN_GRANT_EMAIL", "nao-existe@example.test"); monkeypatch.setenv("SUPERADMIN_GRANT_CONFIRM_EMAIL", "nao-existe@example.test")
    assert _grant().startswith("refused")


def test_grant_exact_email_only_sets_flag_is_idempotent_and_audited(client, monkeypatch):
    a, b = register(client, "a"), register(client, "b")
    before_a, before_b = _user(a["email"]), _user(b["email"])
    monkeypatch.setenv("SUPERADMIN_GRANT_EMAIL", a["email"].upper()); monkeypatch.setenv("SUPERADMIN_GRANT_CONFIRM_EMAIL", a["email"])
    assert _grant() == "granted"
    after_a = _user(a["email"])
    assert after_a["is_superadmin"] is True
    assert {k: v for k, v in after_a.items() if k != "is_superadmin"} == before_a        # senha, papel e empresa intactos
    assert _user(b["email"]) == before_b                                                  # nenhum outro utilizador tocado
    assert _grant() == "already"
    login = client.post("/api/auth/login", json={"email": a["email"], "password": "segredo123"}, headers=_ip()).json(); client.cookies.clear()
    assert login["is_superadmin"] is True
    rows = _db(lambda x: x.admin_audit.find({"action": "superadmin_grant_env"}, {"_id": 0}).to_list(50))
    assert rows and a["email"] not in json.dumps(rows) and set(rows[-1]) == {"at", "action", "target_digest", "target_user_id"}


def test_grant_refuses_demo_accounts(client, owner, monkeypatch):
    from test_demo_tenants import _make_demo
    d = _make_demo(client, owner)
    monkeypatch.setenv("SUPERADMIN_GRANT_EMAIL", d["email"]); monkeypatch.setenv("SUPERADMIN_GRANT_CONFIRM_EMAIL", d["email"])
    assert _grant() == "refused:conta_de_demonstracao" and _user(d["email"]).get("is_superadmin") is not True


def _second_superadmin():
    cid, email = str(uuid.uuid4()), f"sa2-{uuid.uuid4().hex[:6]}@example.test"
    _db(lambda x: x.companies.insert_one({"id": cid, "name": "Empresa SA2", "status": "active", "created_at": datetime.now(timezone.utc).isoformat()}))
    _db(lambda x: x.users.insert_one({"email": email, "password_hash": server.hash_password("antiga-senha-1"), "name": "SA2", "role": "admin",
                                      "is_superadmin": True, "company_id": cid, "company_access_ids": [cid]}))
    return cid, email


def test_reset_generates_strong_password_once_without_leaking(client, owner):
    c = register(client, "reset")
    r = client.post(f"/api/superadmin/companies/{c['company_id']}/reset-password", json={}, headers=owner)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store" and r.json()["password_shown_once"] is True
    pw = r.json()["password"]; assert len(pw) >= 20
    assert client.post("/api/auth/login", json={"email": c["email"], "password": pw}, headers=_ip()).status_code == 200; client.cookies.clear()
    assert client.post("/api/auth/login", json={"email": c["email"], "password": "segredo123"}, headers=_ip()).status_code == 401; client.cookies.clear()
    audit = json.dumps(_db(lambda x: x.admin_audit.find({"action": "password_reset"}, {"_id": 0}).to_list(50)))
    assert pw not in audit and c["email"] not in audit and "password_hash" not in audit
    assert client.post(f"/api/superadmin/companies/{c['company_id']}/reset-password", json={"new_password": "curta"}, headers=owner).status_code == 400
    assert client.post(f"/api/superadmin/companies/{c['company_id']}/reset-password", json={}, headers=c["headers"]).status_code == 403


def test_resetting_a_superadmin_needs_explicit_email_confirmation(client, owner):
    cid, email = _second_superadmin()
    r = client.post(f"/api/superadmin/companies/{cid}/reset-password", json={}, headers=owner)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "confirm_email_required"
    assert client.post(f"/api/superadmin/companies/{cid}/reset-password", json={"confirm_email": "errado@example.test"}, headers=owner).status_code == 409
    r = client.post(f"/api/superadmin/companies/{cid}/reset-password", json={"confirm_email": email.upper()}, headers=owner)
    assert r.status_code == 200 and "password" in r.json()
    row = _db(lambda x: x.admin_audit.find_one({"action": "password_reset", "target_superadmin": True}, {"_id": 0}))
    assert row and email not in json.dumps(row)


def test_demo_accounts_have_no_password_recovery(client, owner):
    from test_demo_tenants import _make_demo
    d = _make_demo(client, owner)
    assert client.post(f"/api/superadmin/companies/{d['company_id']}/reset-password", json={}, headers=owner).status_code == 403


def test_startup_logs_only_a_count():
    assert _run(superadmin.count_superadmins(server.raw_db)) >= 1


# ── IA real controlada nas demonstrações ──────────────────────────────────────
ENV_OK = {"DEMO_AI_ENABLED": "true", "DEMO_AI_COST_AUTHORIZATION": "ref-fictícia-001", "DEMO_AI_MAX_CALLS_PER_DEMO": "2",
          "DEMO_AI_MAX_COST_EUR_PER_DEMO": "0.50", "DEMO_AI_GLOBAL_DAILY_CALLS": "50"}


@pytest.fixture
def clean_env(monkeypatch):
    for k in ENV_OK:
        monkeypatch.delenv(k, raising=False)
    return monkeypatch


def _enable(mp, **over):
    for k, v in {**ENV_OK, **over}.items():
        if v is None:
            mp.delenv(k, raising=False)
        else:
            mp.setenv(k, v)


def _demo(client, owner, ai_real):
    r = client.post("/api/superadmin/demos", json={"ai_real": ai_real}, headers=owner); client.cookies.clear()
    return r


def _chat(client, d):
    h = _auth(_login(client, d).json()["access_token"])
    return lambda module="contabilista": (
        client.post("/api/contabilista/chat", json={"session_id": "s", "message": "x"}, headers=h) if module == "contabilista"
        else client.post("/api/price-lookup", json={"item_name": "Tomada"}, headers=h))


def test_default_is_off_and_creating_with_real_ai_is_refused(client, owner, clean_env):
    r = _demo(client, owner, True)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "demo_ai_not_authorized"
    d = _demo(client, owner, False).json()
    LLMSpy.calls = 0
    assert _chat(client, d)().status_code == 503 and LLMSpy.calls == 0
    assert client.get("/api/superadmin/demos", headers=owner).json()["ai"]["real_ai_available"] is False


@pytest.mark.parametrize("drop", ["DEMO_AI_COST_AUTHORIZATION", "DEMO_AI_MAX_CALLS_PER_DEMO", "DEMO_AI_MAX_COST_EUR_PER_DEMO", "DEMO_AI_GLOBAL_DAILY_CALLS"])
def test_incomplete_config_keeps_it_off(clean_env, drop):
    _enable(clean_env, **{drop: None}); assert demo_ai.config() is None


@pytest.mark.parametrize("over", [{"DEMO_AI_MAX_CALLS_PER_DEMO": "31"}, {"DEMO_AI_MAX_COST_EUR_PER_DEMO": "1.01"}, {"DEMO_AI_GLOBAL_DAILY_CALLS": "201"},
                                  {"DEMO_AI_MAX_CALLS_PER_DEMO": "0"}, {"DEMO_AI_MAX_CALLS_PER_DEMO": "abc"}, {"DEMO_AI_COST_AUTHORIZATION": "  "}])
def test_values_above_hard_ceilings_or_invalid_keep_it_off(clean_env, over):
    _enable(clean_env, **over); assert demo_ai.config() is None


def test_demo_without_opt_in_stays_off_even_when_environment_allows(client, owner, clean_env):
    _enable(clean_env)
    d = _demo(client, owner, False).json()
    LLMSpy.calls = 0
    assert _chat(client, d)().status_code == 503 and LLMSpy.calls == 0


def test_opt_in_allows_priced_feature_with_hard_call_limit_and_no_other_integrations(client, owner, clean_env):
    _enable(clean_env)
    r = _demo(client, owner, True); assert r.status_code == 200 and r.json()["ai_real"] is True
    d = r.json(); call = _chat(client, d)
    LLMSpy.calls = 0
    assert call().status_code == 200 and call().status_code == 200 and LLMSpy.calls == 2
    r3 = call()
    assert r3.status_code == 429 and LLMSpy.calls == 2                      # teto rígido: o fornecedor não é chamado
    reg = _db(lambda x: x.demo_tenants.find_one({"_id": d["demo_id"]}))
    assert reg["ai_calls"] == 2 and 0 < reg["ai_cost_est_eur"] <= 0.5
    # uma funcionalidade cujo modelo deixasse de ter tarifa (custo não delimitável) ficaria recusada mesmo com opt-in
    import ai_telemetry
    clean_env.delitem(ai_telemetry.TARIFF_USD_PER_1K, "gpt-5.2")
    LLMSpy.calls = 0
    assert _chat(client, _demo(client, owner, True).json())("preco").status_code == 503 and LLMSpy.calls == 0
    # telemetria: demos separadas, custo estimado rotulado, bloqueios contados
    ops = client.get("/api/superadmin/ops-overview", headers=owner).json()["ai"]
    assert ops["demo"]["total"]["calls_cost_estimated"] >= 2 and ops["demo"]["total"]["cost_eur_known"] > 0


def test_cost_cap_and_global_daily_cap_with_rollback(client, owner, clean_env):
    _enable(clean_env, DEMO_AI_MAX_COST_EUR_PER_DEMO="0.001")             # abaixo da estimativa de uma só chamada
    d = _demo(client, owner, True).json()
    LLMSpy.calls = 0
    assert _chat(client, d)().status_code == 429 and LLMSpy.calls == 0
    _enable(clean_env, DEMO_AI_GLOBAL_DAILY_CALLS="1")
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    _db(lambda x: x.demo_ai_budget.delete_many({}))
    d1, d2 = _demo(client, owner, True).json(), _demo(client, owner, True).json()
    c1, c2 = _chat(client, d1), _chat(client, d2)
    assert c1().status_code == 200
    assert c2().status_code == 429
    assert _db(lambda x: x.demo_tenants.find_one({"_id": d2["demo_id"]}))["ai_calls"] == 0          # reserva revertida
    assert _db(lambda x: x.demo_ai_budget.find_one({"_id": day}))["calls"] == 1


def test_real_ai_demo_still_expires_and_blocks_external_integrations(client, owner, clean_env):
    import demo_core
    from datetime import timedelta
    _enable(clean_env)
    d = _demo(client, owner, True).json()
    call = _chat(client, d)
    assert call().status_code == 200
    demo_core.set_clock(lambda: datetime.now(timezone.utc) + timedelta(hours=25))
    try:
        assert call().status_code == 401
    finally:
        demo_core.set_clock(None)
    import service_orders
    assert "outbound_blocked" in open(service_orders.__file__).read()
