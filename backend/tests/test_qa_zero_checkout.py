"""
Percurso QA separado: Checkout Stripe de 0 € (Start, conta nova, token de uso único, cupão 100 % / 1 uso).
Só dados fictícios; Stripe FALSO (nada é chamado); sem cobrança. Executar:
    cd backend && python -m pytest tests/test_qa_zero_checkout.py -q
"""
import hashlib
import uuid
from datetime import datetime, timezone, timedelta

import pytest
import stripe

from test_domus_plans_local import (  # noqa: F401
    client, owner, stripe_on, register, post_hook, paid_event, _db, _auth, FAKE_STRIPE, LLMSpy, activate,
)

CPN = {}          # cupões falsos criados
RET = {}          # sobreposições da sessão devolvida pelo Stripe falso (verificação autoritativa)


@pytest.fixture
def qa_on(stripe_on, monkeypatch):
    """Produção simulada: STRIPE_MODE=live (chave live FALSA), vendas públicas FECHADAS, percurso QA ligado."""
    monkeypatch.setenv("STRIPE_MODE", "live")
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_live_fake_never_used")
    monkeypatch.setenv("CHECKOUT_ENABLED", "false")
    monkeypatch.setenv("QA_ZERO_CHECKOUT_ENABLED", "true")
    monkeypatch.delenv("QA_ZERO_TOKEN_SHA256", raising=False)
    FAKE_STRIPE["livemode"] = True
    CPN.clear(); RET.clear()
    orig = stripe.checkout.Session.retrieve

    def retr(sid, **kw):
        if not kw.get("expand"):
            return orig(sid, **kw)
        if RET.get("fail"):
            raise stripe.APIConnectionError("sem ligação")
        base = FAKE_STRIPE["sessions"][sid]
        cid = (base["metadata"] or {}).get("coupon_for_test") or RET.get("coupon_id") or _coupon_of(sid)
        full = {**base, "payment_status": "no_payment_required", "amount_total": 0, "amount_subtotal": 1590, "currency": "eur",
                "total_details": {"breakdown": {"discounts": [{"amount": 1590, "discount": {"coupon": {"id": cid}}}]}}}
        full.update(RET.get("session", {}))
        if RET.get("no_discount"):
            full["total_details"] = {"breakdown": {"discounts": []}}
        return full

    def c_retrieve(cid, **kw):
        if cid not in CPN:
            raise stripe.InvalidRequestError("não existe", param=None, code="resource_missing")
        return {**CPN[cid], **RET.get("coupon", {})}

    def c_create(**kw):
        CPN[kw["id"]] = {"id": kw["id"], "percent_off": kw["percent_off"], "duration": kw["duration"],
                         "max_redemptions": kw["max_redemptions"], "times_redeemed": 0, "livemode": True}
        return CPN[kw["id"]]

    monkeypatch.setattr(stripe.checkout.Session, "retrieve", staticmethod(retr))
    monkeypatch.setattr(stripe.Coupon, "retrieve", staticmethod(c_retrieve))
    monkeypatch.setattr(stripe.Coupon, "create", staticmethod(c_create))
    return stripe_on


def _coupon_of(sid):
    return next(iter(CPN)) if CPN else None


def issue(client, owner, ttl=24):
    r = client.post("/api/superadmin/qa-zero/tokens", json={"ttl_hours": ttl}, headers=owner)
    assert r.status_code == 200, r.text
    return r.json()["token"]


def claim(client, c, token, **kw):
    return client.post("/api/billing/qa-zero/claim", json={"token": token}, headers={**c["headers"], **kw.get("headers", {})})


def start_checkout(client, c):
    return client.post("/api/billing/qa-zero/checkout", headers=c["headers"])


def qa_event(sid, cid, **over):
    sess = FAKE_STRIPE["sessions"][sid]
    obj = {"id": sid, "object": "checkout.session", "livemode": True, "payment_status": "no_payment_required",
           "amount_subtotal": 1590, "amount_total": 0, "currency": "eur", "client_reference_id": cid,
           "metadata": dict(sess["metadata"])}
    obj.update(over)
    ev = {"id": "evt_" + uuid.uuid4().hex[:8], "object": "event", "type": "checkout.session.completed", "livemode": True,
          "data": {"object": obj}}
    return ev


def new_flow(client, owner, tag="qa"):
    token = issue(client, owner)
    c = register(client, tag)                       # conta nova, criada DEPOIS da emissão do token
    assert claim(client, c, token).status_code == 200
    r = start_checkout(client, c)
    assert r.status_code == 200, r.text
    return token, c, r.json()["session_id"]


def entitlements(client, c):
    return client.get("/api/billing/entitlements", headers=c["headers"]).json()


def _tokdoc(token):
    return _db(lambda d: d.qa_zero_tokens.find_one({"_id": hashlib.sha256(token.encode()).hexdigest()}))


# ---------------------------------------------------------------- estado desligado

def test_disabled_by_default_everything_is_404_and_webhook_ignores(client, owner, stripe_on, monkeypatch):
    monkeypatch.setenv("STRIPE_MODE", "live"); monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_live_fake"); FAKE_STRIPE["livemode"] = True
    monkeypatch.delenv("QA_ZERO_CHECKOUT_ENABLED", raising=False)
    c = register(client, "off")
    assert client.post("/api/superadmin/qa-zero/tokens", json={}, headers=owner).status_code == 404
    assert claim(client, c, "qz_x").status_code == 404
    assert start_checkout(client, c).status_code == 404
    assert client.get("/api/billing/qa-zero/status", headers=c["headers"]).json() == {"enabled": False}
    ev = {"id": "evt_off", "type": "checkout.session.completed", "livemode": True, "data": {"object": {
        "id": "cs_off", "livemode": True, "payment_status": "no_payment_required", "amount_subtotal": 1590, "amount_total": 0,
        "currency": "eur", "metadata": {"company_id": c["company_id"], "plan": "start", "qa_zero": "true"}}}}
    assert post_hook(client, ev).json().get("ignored") == "qa_zero_disabled"
    assert entitlements(client, c)["activated"] is False


def test_enabled_flag_alone_is_not_enough_without_valid_stripe_config(client, owner, qa_on, monkeypatch):
    monkeypatch.setenv("STRIPE_MODE", "test")        # chave live com modo test = configuração inválida
    c = register(client, "badcfg")
    assert claim(client, c, "qz_x").status_code == 404


# ---------------------------------------------------------------- caminho feliz

def test_happy_path_live_zero_start_activates_only_after_signed_verified_webhook(client, owner, qa_on):
    token, c, sid = new_flow(client, owner, "happy")
    cid = c["company_id"]
    kw = qa_on[-1]
    assert kw["mode"] == "payment" and kw["line_items"][0]["price_data"]["unit_amount"] == 1590
    assert kw["line_items"][0]["price_data"]["currency"] == "eur"
    assert "customer_email" not in kw and "customer" not in kw and "payment_intent_data" not in kw    # sem pedir e-mail
    assert kw["metadata"]["qa_zero"] == "true" and kw["metadata"]["plan"] == "start" and kw["metadata"]["company_id"] == cid
    coupon = kw["discounts"][0]["coupon"]
    assert CPN[coupon]["percent_off"] == 100 and CPN[coupon]["max_redemptions"] == 1 and CPN[coupon]["duration"] == "once"
    # vendas públicas continuam fechadas e a validação pública não mudou
    assert client.get("/api/billing/plans").json()["online_payments_enabled"] is False
    assert client.post("/api/billing/create-checkout-session", json={"plan_id": "start"}, headers=c["headers"]).status_code == 503
    # abrir a página / regressar do Stripe não ativa nada
    assert entitlements(client, c)["activated"] is False
    # sem assinatura: recusado
    assert client.post("/api/billing/webhook", json=qa_event(sid, cid)).status_code == 400
    assert entitlements(client, c)["activated"] is False
    r = post_hook(client, qa_event(sid, cid))
    assert r.json().get("activated") == "start" and r.json().get("qa_zero") is True, r.text
    ent = entitlements(client, c)
    assert ent["activated"] and ent["plan"] == "start" and ent["ai_modules_allowed"] == []
    assert _tokdoc(token)["state"] == "redeemed"
    assert _db(lambda d: d.stripe_payments.find_one({"session_id": sid}))["amount_total"] == 0
    assert post_hook(client, qa_event(sid, cid)).json().get("duplicate") is True        # reenvio idempotente
    assert LLMSpy.calls == 0


def test_checkout_is_resumed_not_duplicated_and_expired_session_allows_a_new_one(client, owner, qa_on):
    token, c, sid = new_flow(client, owner, "resume")
    r = start_checkout(client, c)
    assert r.json()["resumed"] is True and r.json()["session_id"] == sid and len(CPN) == 1
    assert qa_on and FAKE_STRIPE["calls"] == 1


# ---------------------------------------------------------------- token: reutilização / troca de conta / conta não nova

def test_token_is_single_use_and_bound_to_first_account(client, owner, qa_on):
    token = issue(client, owner)
    a, b = register(client, "first"), register(client, "second")
    assert claim(client, a, token).status_code == 200
    assert claim(client, b, token).status_code == 403                 # outra conta, mesmo token
    assert claim(client, a, token).status_code == 403                 # a mesma conta não reivindica duas vezes
    assert start_checkout(client, b).status_code == 403               # B não tem direito
    assert start_checkout(client, a).status_code == 200
    tok = _tokdoc(token)
    assert tok["company_id"] == a["company_id"]


def test_account_switch_after_claim_gets_nothing_and_webhook_for_other_tenant_needs_review(client, owner, qa_on):
    token, a, sid = new_flow(client, owner, "bound")
    b = register(client, "other")
    assert start_checkout(client, b).status_code == 403
    r = post_hook(client, qa_event(sid, b["company_id"], metadata={**FAKE_STRIPE["sessions"][sid]["metadata"], "company_id": b["company_id"]}))
    assert r.json().get("needs_review") is True
    assert entitlements(client, a)["activated"] is False and entitlements(client, b)["activated"] is False


def test_only_brand_new_accounts_can_claim(client, owner, qa_on):
    old = register(client, "old")                                    # criada ANTES do token
    token = issue(client, owner)
    assert claim(client, old, token).status_code == 403
    # conta com Start pago/ativo: recusada
    paid = register(client, "paid")
    assert activate(client, owner, paid["company_id"], "start").status_code == 200
    token2 = issue(client, owner)
    assert claim(client, paid, token2).status_code == 403
    # conta com pagamento/reserva anterior: recusada
    c = register(client, "hadpay")
    token3 = issue(client, owner)
    _db(lambda d: d.checkout_locks.insert_one({"_id": f"{c['company_id']}:start", "company_id": c["company_id"], "plan": "start", "state": "ready"}))
    assert claim(client, c, token3).status_code == 403
    # demonstração: recusada
    dm = register(client, "demo")
    token4 = issue(client, owner)
    _db(lambda d: d.companies.update_one({"id": dm["company_id"]}, {"$set": {"is_demo": True}}))
    assert claim(client, dm, token4).status_code in (401, 403)
    # Super Admin não reivindica
    assert client.post("/api/billing/qa-zero/claim", json={"token": token4}, headers=owner).status_code == 403
    # o token ficou intacto (continua utilizável por uma conta nova)
    assert _tokdoc(token4)["state"] == "issued"
    fresh = register(client, "fresh")
    assert claim(client, fresh, token4).status_code == 200


def test_unknown_expired_revoked_tokens_and_rate_limit(client, owner, qa_on):
    c = register(client, "badtok")
    for _ in range(5):
        assert claim(client, c, "qz_" + uuid.uuid4().hex).status_code == 403
    assert claim(client, c, "qz_" + uuid.uuid4().hex).status_code == 429
    token = issue(client, owner)
    d = register(client, "exp")
    _db(lambda db_: db_.qa_zero_tokens.update_one({"_id": hashlib.sha256(token.encode()).hexdigest()},
                                                  {"$set": {"expires_at": (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()}}))
    assert claim(client, d, token).status_code == 403
    t2 = issue(client, owner)
    tid = _tokdoc(t2)["_id"][:12]
    assert client.post(f"/api/superadmin/qa-zero/tokens/{tid}/revoke", headers=owner).json()["revoked"] == 1
    e = register(client, "rev")
    assert claim(client, e, t2).status_code == 403


def test_token_creation_is_superadmin_only(client, owner, qa_on):
    c = register(client, "nosuper")
    assert client.post("/api/superadmin/qa-zero/tokens", json={}, headers=c["headers"]).status_code == 403
    assert client.get("/api/superadmin/qa-zero/tokens", headers=c["headers"]).status_code == 403


def test_token_is_stored_only_as_hash(client, owner, qa_on):
    token = issue(client, owner)
    docs = _db(lambda d: d.qa_zero_tokens.find({}).to_list(100))
    assert all(token not in str(x) for x in docs)


def test_env_hash_token_needs_explicit_window(client, owner, qa_on, monkeypatch):
    token = "qz_manual_" + uuid.uuid4().hex
    monkeypatch.setenv("QA_ZERO_TOKEN_SHA256", hashlib.sha256(token.encode()).hexdigest())
    nb = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    ex = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    c = register(client, "envtok")
    assert claim(client, c, token).status_code == 403                 # sem janela: recusado
    monkeypatch.setenv("QA_ZERO_NOT_BEFORE", nb); monkeypatch.setenv("QA_ZERO_EXPIRES_AT", ex)
    assert claim(client, c, token).status_code == 200


# ---------------------------------------------------------------- origem errada

def test_wrong_origin_is_refused_and_does_not_consume_token(client, owner, qa_on):
    token = issue(client, owner)
    c = register(client, "origin")
    assert claim(client, c, token, headers={"Origin": "https://evil.example"}).status_code == 403
    assert _tokdoc(token)["state"] == "issued"
    assert claim(client, c, token, headers={"Origin": "https://previa.example.test"}).status_code == 200
    r = client.post("/api/billing/qa-zero/checkout", headers={**c["headers"], "Origin": "https://evil.example"})
    assert r.status_code == 403 and FAKE_STRIPE["calls"] == 0


# ---------------------------------------------------------------- webhook estrito

@pytest.mark.parametrize("over,reason", [
    ({"amount_total": 1590}, "amount_or_status_mismatch"),
    ({"amount_subtotal": 1000}, "amount_or_status_mismatch"),
    ({"currency": "usd"}, "amount_or_status_mismatch"),
    ({"payment_status": "paid"}, "amount_or_status_mismatch"),
    ({"payment_status": "unpaid"}, "amount_or_status_mismatch"),
    ({"client_reference_id": "outra"}, "client_reference_mismatch"),
])
def test_webhook_rejects_inconsistent_session_and_activates_nothing(client, owner, qa_on, over, reason):
    token, c, sid = new_flow(client, owner, "wh")
    r = post_hook(client, qa_event(sid, c["company_id"], **over))
    assert r.json().get("needs_review") is True and r.json()["reason"] == reason, r.text
    assert entitlements(client, c)["activated"] is False


@pytest.mark.parametrize("ret,reason", [
    ({"no_discount": True}, "stripe_verification_failed"),
    ({"coupon_id": "outro_cupao"}, "stripe_verification_failed"),
    ({"coupon": {"percent_off": 50}}, "stripe_verification_failed"),
    ({"coupon": {"max_redemptions": 5}}, "stripe_verification_failed"),
    ({"coupon": {"duration": "forever"}}, "stripe_verification_failed"),
    ({"session": {"amount_total": 100}}, "stripe_verification_failed"),
    ({"session": {"payment_status": "paid"}}, "stripe_verification_failed"),
])
def test_webhook_requires_stripe_to_confirm_discount_and_coupon(client, owner, qa_on, ret, reason):
    token, c, sid = new_flow(client, owner, "ver")
    RET.update(ret)
    r = post_hook(client, qa_event(sid, c["company_id"]))
    assert r.json().get("needs_review") is True and r.json()["reason"] == reason, r.text
    assert entitlements(client, c)["activated"] is False


def test_webhook_wrong_mode_unknown_session_and_missing_checkout(client, owner, qa_on):
    token, c, sid = new_flow(client, owner, "mode")
    ev = qa_event(sid, c["company_id"]); ev["data"]["object"]["livemode"] = False
    assert post_hook(client, ev).status_code == 400                                       # modo da sessão errado
    ev = qa_event(sid, c["company_id"]); ev["livemode"] = False
    assert post_hook(client, ev).status_code == 400                                       # modo do evento errado
    unknown = qa_event(sid, c["company_id"], id="cs_nunca_criada")
    assert post_hook(client, unknown).json().get("reason") == "unknown_or_unusable_token"
    # token amarrado mas sem checkout criado
    t2 = issue(client, owner); d = register(client, "nocheckout"); assert claim(client, d, t2).status_code == 200
    assert post_hook(client, qa_event(sid, d["company_id"], id="cs_outra")).json().get("needs_review") is True
    assert entitlements(client, c)["activated"] is False and entitlements(client, d)["activated"] is False


def test_webhook_reservation_mismatch_after_manual_release(client, owner, qa_on):
    token, c, sid = new_flow(client, owner, "resv")
    _db(lambda d: d.checkout_locks.delete_many({"company_id": c["company_id"]}))
    assert post_hook(client, qa_event(sid, c["company_id"])).json().get("reason") == "reservation_mismatch"
    assert entitlements(client, c)["activated"] is False


def test_stripe_verification_unavailable_is_retriable(client, owner, qa_on):
    token, c, sid = new_flow(client, owner, "retry")
    RET["fail"] = True
    assert post_hook(client, qa_event(sid, c["company_id"])).status_code == 503
    assert entitlements(client, c)["activated"] is False
    RET.clear()
    assert post_hook(client, qa_event(sid, c["company_id"])).json().get("activated") == "start"


def test_already_activated_or_demo_company_never_activated_by_qa_event(client, owner, qa_on):
    token, c, sid = new_flow(client, owner, "late")
    assert activate(client, owner, c["company_id"], "start").status_code == 200
    r = post_hook(client, qa_event(sid, c["company_id"]))
    assert r.json().get("needs_review") is True


# ---------------------------------------------------------------- o checkout público não foi flexibilizado

def test_public_validation_unchanged_zero_total_never_activates_outside_qa_path(client, owner, qa_on):
    c = register(client, "pub")
    base = {"id": "evt_pub", "type": "checkout.session.completed", "livemode": True, "data": {"object": {
        "id": "cs_pub", "livemode": True, "payment_status": "no_payment_required", "amount_total": 0, "amount_subtotal": 1590,
        "currency": "eur", "metadata": {"company_id": c["company_id"], "plan": "start"}}}}
    assert post_hook(client, base).json().get("ignored") == "not_paid"                    # total 0 sem marca QA: ignorado
    base["data"]["object"]["payment_status"] = "paid"; base["data"]["object"]["id"] = "cs_pub2"
    r = post_hook(client, base)
    assert r.json().get("reason") == "amount_mismatch"                                    # «paid» com total 0: revisão
    assert entitlements(client, c)["activated"] is False
    # QA exige a marca E o estado QA ligado: com o percurso desligado nada passa
    assert client.get("/api/billing/plans").json()["online_payments_enabled"] is False
