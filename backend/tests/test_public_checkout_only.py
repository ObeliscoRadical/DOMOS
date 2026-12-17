"""Compra pública só por Stripe: sem fallback de pedido manual, pedidos antigos não bloqueiam «Comprar»,
Start 15,90 € e ativação apenas depois de o Stripe confirmar (webhook assinado, payment_status == paid)."""
import pathlib

from test_domus_plans_local import (  # noqa: F401
    client, owner, stripe_on, register, post_hook, paid_event, _db, LLMSpy,
)


def _sub(client, h):
    return client.get("/api/billing/subscription", headers=h).json()


def test_no_manual_activation_request_endpoint_and_closed_sales_register_nothing(client, owner):
    c = register(client, "closed1")
    h = c["headers"]
    assert client.get("/api/billing/plans").json()["online_payments_enabled"] is False
    for plan in ("start", "pro", "complete"):
        assert client.post("/api/billing/request-activation", json={"plan_id": plan}, headers=h).status_code in (404, 405)
        assert client.post("/api/billing/create-checkout-session", json={"plan_id": plan}, headers=h).status_code in (400, 503)
    sub = _db(lambda d: d.companies.find_one({"id": c["company_id"]}, {"_id": 0}))["subscription"]
    assert not sub.get("activation_requested_plan") and not sub.get("activation_requested_at")
    assert "activation_requested_plan" not in _sub(client, h)["subscription"]
    assert client.get("/api/billing/entitlements", headers=h).json()["activated"] is False


def test_old_manual_request_does_not_block_buying_start(client, owner, stripe_on):
    c = register(client, "oldreq")
    h, cid = c["headers"], c["company_id"]
    _db(lambda d: d.companies.update_one({"id": cid}, {"$set": {
        "subscription.activation_requested_plan": "start", "subscription.activation_requested_at": "2026-01-01T00:00:00+00:00"}}))
    assert "activation_requested_plan" not in _sub(client, h)["subscription"]
    r = client.post("/api/billing/create-checkout-session", json={"plan_id": "start"}, headers=h)
    assert r.status_code == 200 and r.json()["url"].startswith("https://checkout.stripe.test/")


def test_start_checkout_is_1590_and_activation_only_after_stripe_confirms(client, owner, stripe_on):
    c = register(client, "start1590")
    h, cid = c["headers"], c["company_id"]
    r = client.post("/api/billing/create-checkout-session", json={"plan_id": "start"}, headers=h)
    assert r.status_code == 200 and r.json()["url"]
    kw = stripe_on[-1]
    assert kw["mode"] == "payment" and kw["line_items"][0]["price_data"]["unit_amount"] == 1590
    assert kw["line_items"][0]["price_data"]["currency"] == "eur"
    # voltar do Stripe / abrir o link / ter checkout em aberto NÃO ativa nada
    assert client.get("/api/billing/entitlements", headers=h).json()["activated"] is False
    assert client.get("/api/billing/subscription?checkout=success", headers=h).json()["entitlements"]["activated"] is False
    # confirmação sem pagamento, de valor errado ou sem assinatura: nada se ativa
    assert post_hook(client, paid_event("cs_u", cid, "start", 1590, status="unpaid")).json().get("activated") is None
    assert post_hook(client, paid_event("cs_w", cid, "start", 100)).json().get("activated") is None
    assert client.post("/api/billing/webhook", json=paid_event("cs_n", cid, "start", 1590)).status_code in (400, 401, 403)
    assert client.get("/api/billing/entitlements", headers=h).json()["activated"] is False
    # só o webhook assinado com payment_status == paid ativa o Start
    assert post_hook(client, paid_event("cs_ok", cid, "start", 1590)).json().get("activated") == "start"
    ent = client.get("/api/billing/entitlements", headers=h).json()
    assert ent["activated"] and ent["plan"] == "start" and ent["ai_modules_allowed"] == []
    assert LLMSpy.calls == 0


def test_public_plans_page_has_no_manual_request_fallback():
    src = (pathlib.Path(__file__).resolve().parents[2] / "frontend/src/pages/PlanosPage.jsx").read_text()
    for forbidden in ("request-activation", "Pedido registado", "Pedir ativação", "Pedir renovação", "alreadyAsked", "activation_requested"):
        assert forbidden not in src, forbidden
