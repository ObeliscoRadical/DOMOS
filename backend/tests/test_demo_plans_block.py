"""
Conta de demonstração na área de Planos: o servidor recusa qualquer compra/ativação/pedido/checkout, com CHECKOUT_ENABLED
ligado ou desligado; o cliente normal não é afetado. Só dados fictícios, Stripe falso, sem rede.
Executar:  cd backend && python -m pytest tests/test_demo_plans_block.py -q
"""
import pytest

from test_domus_plans_local import (  # noqa: F401
    client, owner, fake_llm, _cleanup_uploads, register, activate, company_with, _db, _auth, FAKE_STRIPE, server, stripe_on,
)
from test_demo_tenants import _make_demo, _login, _real_clock  # noqa: F401

ROUTES = [
    ("/api/billing/create-checkout-session", {"plan_id": "start"}),
    ("/api/billing/create-checkout-session", {"plan_id": "pro"}),
    ("/api/billing/create-checkout-session", {"plan_id": "complete"}),
    ("/api/billing/request-activation", {"plan_id": "start"}),
    ("/api/billing/request-activation", {"plan_id": "pro"}),
    ("/api/billing/cancel-checkout", {}),
    ("/api/billing/verify-checkout", {}),
    ("/api/billing/downgrade", {"target_plan": "start"}),
    ("/api/billing/create-portal-session", {}),
]


def _assert_all_refused(client, h, cid):
    sub_before = _db(lambda x: x.companies.find_one({"id": cid}))["subscription"]
    for url, body in ROUTES:
        r = client.post(url, json=body, headers=h)
        assert r.status_code == 403 and r.json()["detail"]["code"] == "demo_no_purchase", (url, r.status_code, r.text)
    assert _db(lambda x: x.companies.find_one({"id": cid}))["subscription"] == sub_before      # plano da demo intacto
    assert _db(lambda x: x.checkout_locks.count_documents({"company_id": cid})) == 0
    # a telemetria comercial também é ignorada
    n = _db(lambda x: x.billing_events.count_documents({"company_id": cid}))
    r = client.post("/api/billing/track", json={"event_name": "plan_viewed"}, headers=h)
    assert r.status_code == 200 and r.json().get("ignored") is True
    assert _db(lambda x: x.billing_events.count_documents({"company_id": cid})) == n


def test_demo_refused_when_checkout_flag_is_off(client, owner, monkeypatch):
    monkeypatch.delenv("CHECKOUT_ENABLED", raising=False)
    d = _make_demo(client, owner); h = _auth(_login(client, d).json()["access_token"])
    assert client.get("/api/billing/plans").json()["online_payments_enabled"] is False
    _assert_all_refused(client, h, d["company_id"])         # 403 do servidor (e não 503 «checkout desligado»)


def test_demo_refused_when_checkout_flag_is_on_and_stripe_never_contacted(client, owner, stripe_on):
    d = _make_demo(client, owner); h = _auth(_login(client, d).json()["access_token"])
    assert client.get("/api/billing/plans").json()["online_payments_enabled"] is True
    _assert_all_refused(client, h, d["company_id"])
    assert FAKE_STRIPE["calls"] == 0


def test_normal_customer_is_unaffected_simulated_payment(client, owner, stripe_on):
    c = register(client, "normal")
    r = client.post("/api/billing/create-checkout-session", json={"plan_id": "start"}, headers=c["headers"])
    assert r.status_code == 200 and r.json()["url"].startswith("https://checkout.stripe.test/") and FAKE_STRIPE["calls"] == 1
    r = client.post("/api/billing/request-activation", json={"plan_id": "start"}, headers=c["headers"])
    assert r.status_code != 403 or r.json().get("detail", {}).get("code") != "demo_no_purchase"
    assert client.post("/api/billing/track", json={"event_name": "plan_viewed"}, headers=c["headers"]).json().get("ignored") is None


def test_normal_customer_flag_off_keeps_the_old_message(client, owner, monkeypatch):
    monkeypatch.delenv("CHECKOUT_ENABLED", raising=False)
    c = register(client, "normal2")
    r = client.post("/api/billing/create-checkout-session", json={"plan_id": "start"}, headers=c["headers"])
    assert r.status_code == 503 and r.json()["detail"]["code"] == "new_checkouts_disabled"


def test_logout_does_not_revoke_the_demo_and_register_creates_nothing_automatically(client, owner):
    d = _make_demo(client, owner)
    me = _login(client, d).json(); h = _auth(me["access_token"])
    n_companies = _db(lambda x: x.companies.count_documents({}))
    assert client.post("/api/auth/logout", headers=h).status_code == 200
    client.cookies.clear()
    assert _db(lambda x: x.companies.count_documents({})) == n_companies                 # sair não cria conta nenhuma
    assert _db(lambda x: x.demo_tenants.find_one({"_id": d["demo_id"]}))["state"] == "active"
    assert _login(client, d).status_code == 200                                         # a demo continua válida até ao prazo
    # registo normal: empresa nova, sem dados da demo e sem marcas de demo
    c = register(client, "aderente")
    co = _db(lambda x: x.companies.find_one({"id": c["company_id"]}))
    assert co["id"] != d["company_id"] and not co.get("is_demo") and co.get("demo") is None
    assert _db(lambda x: x.users.find_one({"email": c["email"]}))["company_id"] == c["company_id"]
