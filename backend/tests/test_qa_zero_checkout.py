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
EXPIRED = []      # sessões expiradas via API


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
    orig_create = stripe.checkout.Session.create
    orig_expire = stripe.checkout.Session.expire
    EXPIRED.clear()

    def create(**kw):
        sess = orig_create(**kw)
        if kw.get("discounts"):          # forma da resposta do Stripe à criação (valores calculados pelo Stripe)
            cp = kw["discounts"][0]["coupon"]
            sess.update({"expires_at": kw.get("expires_at"), "client_reference_id": kw.get("client_reference_id"), "currency": "eur", "amount_subtotal": 1590, "amount_total": 0,
                         "total_details": {"amount_discount": 1590, "amount_tax": 0, "amount_shipping": 0},
                         "discounts": [{"coupon": cp, "promotion_code": None}]})
            sess.update(RET.get("create", {}))
        if RET.get("on_create"):
            RET.pop("on_create")()
        return stripe.checkout.Session.construct_from(dict(sess, object="checkout.session"), "sk_live_fake")   # objeto REAL do SDK instalado

    def expire(sid, **kw):
        EXPIRED.append(sid)
        return orig_expire(sid, **kw)

    def _discount(cid):
        fmt = RET.get("fmt", "source_str")
        if fmt == "source_str":
            return {"id": "di_1", "object": "discount", "source": {"type": "coupon", "coupon": cid}, "start": 1}
        if fmt == "source_obj":
            return {"id": "di_1", "object": "discount", "source": {"type": "coupon", "coupon": {"id": cid, "object": "coupon", "percent_off": 100.0}}, "start": 1}
        if fmt == "legacy":
            return {"id": "di_1", "object": "discount", "coupon": {"id": cid, "object": "coupon", "percent_off": 100.0}, "start": 1}
        if fmt == "legacy_str":
            return {"id": "di_1", "object": "discount", "coupon": cid, "start": 1}
        return {"id": "di_1", "object": "discount", "source": {"type": "other"}, "start": 1}      # forma desconhecida: recusar

    def retr(sid, **kw):
        if not kw.get("expand"):
            return orig(sid, **kw)
        if RET.get("fail"):
            raise stripe.APIConnectionError("sem ligação")
        if RET.get("on_retrieve"):
            RET.pop("on_retrieve")()          # simula uma revogação/expiração que chega a meio do processamento do webhook
        base = FAKE_STRIPE["sessions"][sid]
        cid = RET.get("coupon_id") or base["discounts"][0]["coupon"]
        full = {**base, "object": "checkout.session", "payment_status": "no_payment_required", "status": FAKE_STRIPE["status"][sid],
                "amount_total": 0, "amount_subtotal": 1590, "currency": "eur",
                "total_details": {"amount_discount": 1590, "amount_tax": 0, "amount_shipping": 0,
                                  "breakdown": {"discounts": [{"amount": 1590, "discount": _discount(cid)}], "taxes": []}}}
        full.update(RET.get("session", {}))
        if RET.get("no_discount"):
            full["total_details"] = {"amount_discount": 0, "breakdown": {"discounts": [], "taxes": []}}
        return stripe.checkout.Session.construct_from(full, "sk_live_fake")     # objeto do SDK (StripeObject), como em produção

    def c_retrieve(cid, **kw):
        if cid not in CPN:
            raise stripe.InvalidRequestError("não existe", param=None, code="resource_missing")
        return stripe.Coupon.construct_from({**CPN[cid], **RET.get("coupon", {})}, "sk_live_fake")

    def c_create(**kw):
        CPN[kw["id"]] = {"id": kw["id"], "object": "coupon", "percent_off": 100.0, "duration": kw["duration"],
                         "max_redemptions": kw["max_redemptions"], "times_redeemed": 0, "livemode": True}
        return stripe.Coupon.construct_from(CPN[kw["id"]], "sk_live_fake")

    monkeypatch.setattr(stripe.checkout.Session, "create", staticmethod(create))
    monkeypatch.setattr(stripe.checkout.Session, "retrieve", staticmethod(retr))
    monkeypatch.setattr(stripe.checkout.Session, "expire", staticmethod(expire))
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
    assert kw["adaptive_pricing"] == {"enabled": False}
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


@pytest.mark.parametrize("retrieved", [
    {},
    {"payment_status": "unpaid"},
    {"status": "open"},
    {"mode": "subscription"},
    {"amount_total": 1},
])
def test_completed_paid_label_requires_proven_free_payment_session(client, owner, qa_on, retrieved):
    _, c, sid = new_flow(client, owner, "actual-paid-label")
    complete = {"payment_status": "paid", "mode": "payment", "status": "complete"}
    RET["session"] = {**complete, **retrieved}
    r = post_hook(client, qa_event(sid, c["company_id"], **complete))
    if retrieved:
        assert r.json().get("reason") == "stripe_verification_failed", r.text
        assert not entitlements(client, c)["activated"]
    else:
        assert r.json().get("activated") == "start", r.text
        assert entitlements(client, c)["activated"]
        assert _db(lambda d: d.stripe_payments.find_one({"session_id": sid}))["amount_total"] == 0


def test_checkout_is_resumed_not_duplicated(client, owner, qa_on):
    token, c, sid = new_flow(client, owner, "resume")
    r = start_checkout(client, c)
    assert r.json()["resumed"] is True and r.json()["session_id"] == sid and len(CPN) == 1
    assert r.json()["url"] == FAKE_STRIPE["sessions"][sid]["url"] and FAKE_STRIPE["calls"] == 1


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
    ({"payment_status": "paid", "mode": "payment", "status": "open"}, "amount_or_status_mismatch"),
    ({"payment_status": "paid", "mode": "subscription", "status": "complete"}, "amount_or_status_mismatch"),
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
    ({"session": {"payment_status": "paid", "mode": "payment", "status": "open"}}, "stripe_verification_failed"),
    ({"session": {"payment_status": "unpaid", "mode": "payment", "status": "complete"}}, "stripe_verification_failed"),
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


# ======================================================================== correções da revisão de 868ca10

def _set_tok(token, **fields):
    h = hashlib.sha256(token.encode()).hexdigest()
    _db(lambda d: d.qa_zero_tokens.update_one({"_id": h}, {"$set": fields}))


def _iso(minutes):
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()


def test_session_never_outlives_token_and_total_zero_is_verified_before_url(client, owner, qa_on):
    token, c, sid = new_flow(client, owner, "life")
    kw = qa_on[-1]
    tok = _tokdoc(token)
    exp = datetime.fromisoformat(tok["expires_at"]).timestamp()
    assert 30 * 60 <= kw["expires_at"] - datetime.now(timezone.utc).timestamp() <= 121 * 60      # janela do Stripe (30 min–24 h) e ≤ 2 h
    assert kw["expires_at"] < exp                                                                   # nunca depois do token


def test_checkout_refused_when_token_has_less_than_35_minutes(client, owner, qa_on):
    token = issue(client, owner); c = register(client, "short")
    assert claim(client, c, token).status_code == 200
    _set_tok(token, expires_at=_iso(20))
    r = start_checkout(client, c)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "qa_token_expiring" and FAKE_STRIPE["calls"] == 0


@pytest.mark.parametrize("create_over", [
    {"amount_total": 1590}, {"amount_subtotal": 1000}, {"currency": "usd"},
    {"total_details": {"amount_discount": 0}}, {"discounts": [{"coupon": "outro", "promotion_code": None}]},
    {"expires_at": 4102444800},         # a sessão viveria mais do que o token
])
def test_url_is_not_delivered_if_stripe_session_is_not_a_valid_zero_total(client, owner, qa_on, create_over):
    token = issue(client, owner); c = register(client, "badcreate")
    assert claim(client, c, token).status_code == 200
    RET["create"] = create_over
    r = start_checkout(client, c)
    assert r.status_code == 502 and "url" not in r.text, r.text
    assert len(EXPIRED) == 1                                                                         # sessão expirada de imediato
    assert _db(lambda d: d.checkout_locks.find_one({"company_id": c["company_id"]})) is None        # reserva libertada
    assert entitlements(client, c)["activated"] is False


def test_revocation_during_session_creation_wins_and_session_is_expired(client, owner, qa_on):
    token = issue(client, owner); c = register(client, "racerev")
    assert claim(client, c, token).status_code == 200
    RET["on_create"] = lambda: _set_tok(token, state="revoked")                  # revogado enquanto o Stripe cria a sessão
    r = start_checkout(client, c)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "qa_token_revoked" and "url" not in r.text
    assert len(EXPIRED) == 1 and _tokdoc(token)["state"] == "revoked"                            # a gravação não sobrescreveu «revoked»
    assert _tokdoc(token).get("session_id") is None


def test_expiry_during_session_creation_wins(client, owner, qa_on):
    token = issue(client, owner); c = register(client, "raceexp")
    assert claim(client, c, token).status_code == 200
    RET["on_create"] = lambda: _set_tok(token, expires_at=_iso(-1))
    r = start_checkout(client, c)
    assert r.status_code == 409 and len(EXPIRED) == 1 and _tokdoc(token)["state"] == "claimed"


def test_revoke_after_session_created_expires_stripe_session_and_blocks_activation(client, owner, qa_on):
    token, c, sid = new_flow(client, owner, "revafter")
    tid = _tokdoc(token)["_id"][:12]
    out = client.post(f"/api/superadmin/qa-zero/tokens/{tid}/revoke", headers=owner).json()
    assert out == {"revoked": 1, "stripe_sessions_expired": 1, "not_revocable": 0} and EXPIRED == [sid]
    assert _db(lambda d: d.checkout_locks.find_one({"company_id": c["company_id"]})) is None
    r = post_hook(client, qa_event(sid, c["company_id"]))                      # um pagamento «tardio» já não ativa nada
    assert r.json().get("reason") == "token_revoked" and entitlements(client, c)["activated"] is False
    assert _tokdoc(token)["state"] == "revoked"                                # o webhook não ressuscitou o token


def test_webhook_checks_token_validity_at_event_time(client, owner, qa_on):
    token, c, sid = new_flow(client, owner, "evtexp")
    _set_tok(token, expires_at=_iso(-1))                                       # expirou antes de o evento ser processado
    assert post_hook(client, qa_event(sid, c["company_id"])).json().get("reason") == "token_expired"
    assert entitlements(client, c)["activated"] is False
    token2, c2, sid2 = new_flow(client, owner, "evtcreated")
    ev = qa_event(sid2, c2["company_id"])
    ev["created"] = int((datetime.now(timezone.utc) + timedelta(days=3)).timestamp())      # hora do evento depois de expirar o token
    assert post_hook(client, ev).json().get("reason") == "token_expired"
    assert entitlements(client, c2)["activated"] is False


def test_session_that_outlives_token_in_stripe_is_refused_at_webhook(client, owner, qa_on):
    token, c, sid = new_flow(client, owner, "outlive")
    RET["session"] = {"expires_at": 4102444800}
    assert post_hook(client, qa_event(sid, c["company_id"])).json().get("reason") == "stripe_verification_failed"
    assert entitlements(client, c)["activated"] is False


@pytest.mark.parametrize("fmt,ok", [("source_str", True), ("source_obj", True), ("legacy", True), ("legacy_str", True), ("unknown", False)])
def test_discount_formats_current_source_coupon_and_legacy_coupon(client, owner, qa_on, fmt, ok):
    token, c, sid = new_flow(client, owner, "fmt" + fmt[:3])
    RET["fmt"] = fmt
    r = post_hook(client, qa_event(sid, c["company_id"])).json()
    assert (r.get("activated") == "start") is ok, r
    assert entitlements(client, c)["activated"] is ok


class NoGetObject:
    """Fixture explícita do comportamento do SDK 17.x: NÃO é dict, `.get` não existe; só [] e to_dict() (como StripeObject 17)."""
    def __init__(self, d):
        self._d = d

    def __getitem__(self, k):
        v = self._d[k]
        return NoGetObject(v) if isinstance(v, dict) else ([NoGetObject(x) if isinstance(x, dict) else x for x in v] if isinstance(v, list) else v)

    def __getattr__(self, k):
        if k == "get":
            raise AttributeError("'get' is a dict method, but a Session is not a dict. Use .to_dict() to convert it.")
        raise AttributeError(k)

    def to_dict(self):
        return self._d


_SESSION_17 = {"id": "cs_x", "object": "checkout.session", "currency": "eur", "amount_subtotal": 1590, "amount_total": 0,
               "total_details": {"amount_discount": 1590, "breakdown": {"discounts": [{"amount": 1590, "discount": {
                   "id": "di_1", "object": "discount", "source": {"type": "coupon", "coupon": "domos-qa-x"}, "start": 1}}]}}}


def test_validation_works_on_explicit_non_dict_sdk17_objects_without_get():
    import qa_zero_checkout as qz
    s = NoGetObject(_SESSION_17)
    with pytest.raises(AttributeError):
        s.get("id")
    assert qz.session_zero_ok(qz._plain(s), "domos-qa-x", need_breakdown=True) is True
    assert qz.session_zero_ok(qz._plain(s), "outro", need_breakdown=True) is False


def _pinned():
    import pathlib, re
    req = (pathlib.Path(__file__).resolve().parents[1] / "requirements.txt").read_text()
    return re.search(r"^stripe==([\w.]+)", req, re.M).group(1)


def test_installed_sdk_objects_contract_with_requirements_pin():
    """Contrato com o SDK que está INSTALADO: objetos reais de Session/Coupon são convertidos para dict puro e validados.
    Com o SDK fixado (requirements.txt: 14.4.1, API 2026-02-25.clover) confirma também a versão e a forma do Discount."""
    import qa_zero_checkout as qz
    s = stripe.checkout.Session.construct_from(_SESSION_17, "sk_live_fake")
    d = qz._plain(s)
    assert type(d) is dict and type(d["total_details"]["breakdown"]["discounts"][0]["discount"]) is dict
    assert qz.session_zero_ok(d, "domos-qa-x", need_breakdown=True) is True
    cp = qz._plain(stripe.Coupon.construct_from({"id": "c", "object": "coupon", "percent_off": 100.0, "duration": "once",
                                                 "max_redemptions": 1, "times_redeemed": 0, "livemode": True}, "k"))
    assert type(cp) is dict and cp["percent_off"] == 100.0
    assert "source" in stripe.Discount.__annotations__            # forma atual (clover em diante): discount.source.coupon
    if stripe.VERSION != _pinned():
        pytest.skip(f"SDK instalado {stripe.VERSION} ≠ fixado {_pinned()} (contrato 14.4.1 corre com o SDK fixado)")
    assert stripe.VERSION == "14.4.1" and stripe.api_version == "2026-02-25.clover"
    assert isinstance(s, dict) and hasattr(s, "get")               # 14.x: StripeObject é dict (a validação não depende disso)


@pytest.mark.parametrize("api_version", ["2026-02-25.clover", "2026-04-22.dahlia"])
@pytest.mark.parametrize("fmt", ["source_str", "source_obj", "legacy"])
def test_clover_retrieve_and_dahlia_endpoint_events_activate(client, owner, qa_on, api_version, fmt):
    """Retrieve com a API fixada do SDK (clover) + evento entregue por um endpoint noutra versão (dahlia): o evento só
    identifica a sessão; a prova (desconto/cupão/totais) vem do retrieve. Nenhuma credencial."""
    token, c, sid = new_flow(client, owner, "api" + fmt[:3])
    RET["fmt"] = fmt
    ev = qa_event(sid, c["company_id"])
    ev["api_version"] = api_version
    r = post_hook(client, ev).json()
    assert r.get("activated") == "start", r
    assert entitlements(client, c)["activated"] is True


# ---------------------------------------------------------------- DB transitória, registo interrompido, duplicados

def _break_db(monkeypatch, collection, method, times=1):
    """Faz a próxima(s) chamada(s) à coleção falhar com um erro transitório do Mongo."""
    from pymongo.errors import AutoReconnect
    import server
    col = getattr(server.raw_db, collection)
    orig = getattr(type(col), method)
    state = {"n": times}

    async def boom(self, *a, **k):
        if self.name == collection and state["n"] > 0:
            state["n"] -= 1
            raise AutoReconnect("falha transitória simulada")
        return await orig(self, *a, **k)
    monkeypatch.setattr(type(col), method, boom)
    return state


def test_transient_db_error_on_payment_insert_is_503_not_duplicate_and_retry_activates(client, owner, qa_on, monkeypatch):
    token, c, sid = new_flow(client, owner, "db1")
    _break_db(monkeypatch, "stripe_payments", "insert_one")
    r = post_hook(client, qa_event(sid, c["company_id"]))
    assert r.status_code == 503 and entitlements(client, c)["activated"] is False
    assert _db(lambda d: d.stripe_payments.find_one({"session_id": sid})) is None             # nada ficou «processing»/«duplicate»
    assert post_hook(client, qa_event(sid, c["company_id"])).json().get("activated") == "start"


def test_transient_db_error_mid_processing_marks_interrupted_and_retry_resumes(client, owner, qa_on, monkeypatch):
    token, c, sid = new_flow(client, owner, "db2")
    _break_db(monkeypatch, "entitlement_claims", "insert_one")                                 # falha DEPOIS do token passar a «redeeming»
    assert post_hook(client, qa_event(sid, c["company_id"])).status_code == 503
    assert _db(lambda d: d.stripe_payments.find_one({"session_id": sid}))["status"] == "interrupted"
    assert _tokdoc(token)["state"] == "redeeming" and entitlements(client, c)["activated"] is False
    r = post_hook(client, qa_event(sid, c["company_id"]))                                     # o reenvio retoma e conclui
    assert r.json().get("activated") == "start" and r.json().get("resumed") is True
    assert _tokdoc(token)["state"] == "redeemed" and entitlements(client, c)["activated"] is True
    assert post_hook(client, qa_event(sid, c["company_id"])).json().get("duplicate") is True


def test_stale_processing_record_is_taken_over_but_fresh_one_waits(client, owner, qa_on):
    token, c, sid = new_flow(client, owner, "stale")
    now = datetime.now(timezone.utc)
    _db(lambda d: d.stripe_payments.insert_one({"session_id": sid, "company_id": c["company_id"], "status": "processing", "at": now.isoformat()}))
    assert post_hook(client, qa_event(sid, c["company_id"])).status_code == 503                # outro processo ainda a trabalhar
    _db(lambda d: d.stripe_payments.update_one({"session_id": sid}, {"$set": {"at": (now - timedelta(minutes=10)).isoformat()}}))
    assert post_hook(client, qa_event(sid, c["company_id"])).json().get("activated") == "start"   # interrompido: retomado


def test_crash_after_activation_before_finalize_is_completed_without_review(client, owner, qa_on, monkeypatch):
    token, c, sid = new_flow(client, owner, "crash")
    from pymongo.errors import AutoReconnect
    import server
    col = server.raw_db.stripe_payments
    orig = type(col).update_one
    state = {"n": 1}

    async def boom(self, flt, upd, *a, **k):
        if self.name == "stripe_payments" and (upd.get("$set") or {}).get("status") == "activated" and state["n"] > 0:
            state["n"] -= 1
            raise AutoReconnect("falha transitória simulada")
        return await orig(self, flt, upd, *a, **k)
    monkeypatch.setattr(type(col), "update_one", boom)
    assert post_hook(client, qa_event(sid, c["company_id"])).status_code == 503
    assert entitlements(client, c)["activated"] is True                                       # já ativado uma única vez
    r = post_hook(client, qa_event(sid, c["company_id"]))
    assert r.json().get("activated") == "start" and r.json().get("needs_review") is None      # concluído, não «already_activated»
    assert _db(lambda d: d.plan_activations.count_documents({"company_id": c["company_id"]})) == 1
    assert _tokdoc(token)["state"] == "redeemed"


def test_db_error_on_claim_is_503_and_token_stays_usable(client, owner, qa_on, monkeypatch):
    token = issue(client, owner); c = register(client, "dbclaim")
    _break_db(monkeypatch, "qa_zero_bindings", "insert_one")
    assert claim(client, c, token).status_code == 503
    assert _tokdoc(token)["state"] == "issued"                                                 # desfeito: continua reivindicável
    assert claim(client, c, token).status_code == 200


# ---------------------------------------------------------------- concorrência

def _parallel(fns):
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=len(fns)) as ex:
        return [f.result() for f in [ex.submit(fn) for fn in fns]]


def test_concurrent_claims_of_one_token_have_exactly_one_winner(client, owner, qa_on):
    token = issue(client, owner)
    accounts = [register(client, f"par{i}") for i in range(8)]
    codes = sorted(r.status_code for r in _parallel([lambda c=c: claim(client, c, token) for c in accounts]))
    assert codes.count(200) == 1 and codes.count(403) == 7, codes
    winner = [c for c in accounts if _tokdoc(token)["company_id"] == c["company_id"]]
    assert len(winner) == 1


def test_concurrent_checkout_requests_create_one_session_one_coupon(client, owner, qa_on):
    token = issue(client, owner); c = register(client, "parco")
    assert claim(client, c, token).status_code == 200
    rs = _parallel([lambda: start_checkout(client, c) for _ in range(6)])
    assert all(r.status_code == 200 for r in rs), [r.text for r in rs]
    assert len({r.json()["session_id"] for r in rs}) == 1 and FAKE_STRIPE["calls"] == 1 and len(CPN) == 1


def test_concurrent_webhook_deliveries_activate_once(client, owner, qa_on):
    token, c, sid = new_flow(client, owner, "parwh")
    rs = _parallel([lambda: post_hook(client, qa_event(sid, c["company_id"])) for _ in range(6)])
    outs = [(r.status_code, r.json()) for r in rs]
    assert sum(1 for s, j in outs if j.get("activated") == "start") == 1, outs
    assert all(s == 200 or s == 503 for s, j in outs)                                         # os outros: duplicado ou «a processar» (retry)
    assert _db(lambda d: d.plan_activations.count_documents({"company_id": c["company_id"]})) == 1
    assert post_hook(client, qa_event(sid, c["company_id"])).json().get("duplicate") is True


def test_concurrent_revoke_and_webhook_never_activate_after_revocation(client, owner, qa_on):
    for i in range(5):
        token, c, sid = new_flow(client, owner, f"parrv{i}")
        tid = _tokdoc(token)["_id"][:12]
        r_rev, r_wh = _parallel([lambda: client.post(f"/api/superadmin/qa-zero/tokens/{tid}/revoke", headers=owner),
                                 lambda: post_hook(client, qa_event(sid, c["company_id"]))])
        state = _tokdoc(token)["state"]
        activated = entitlements(client, c)["activated"]
        if r_rev.json().get("revoked") == 1:          # a revogação ganhou: nunca ativa
            assert state == "revoked" and activated is False, (i, state, r_wh.text)
        else:                                          # o webhook ganhou primeiro: ativou uma vez e a revogação já não vale
            assert state == "redeemed" and activated is True and r_rev.json()["not_revocable"] in (0, 1)


def test_public_checkout_still_closed_and_unflexible(client, owner, qa_on):
    """O percurso QA não abre vendas nem aceita cupões no checkout público."""
    c = register(client, "pubclosed")
    assert client.get("/api/billing/plans").json()["online_payments_enabled"] is False
    r = client.post("/api/billing/create-checkout-session", json={"plan_id": "start", "coupon_code": "X", "discounts": [{"coupon": "x"}]}, headers=c["headers"])
    assert r.status_code == 503 and FAKE_STRIPE["calls"] == 0


def test_revocation_or_expiry_arriving_mid_webhook_wins_over_activation(client, owner, qa_on):
    token, c, sid = new_flow(client, owner, "midrev")
    RET["on_retrieve"] = lambda: _set_tok(token, state="revoked")
    r = post_hook(client, qa_event(sid, c["company_id"]))
    assert r.json().get("needs_review") is True and entitlements(client, c)["activated"] is False
    assert _tokdoc(token)["state"] == "revoked"
    token2, c2, sid2 = new_flow(client, owner, "midexp")
    RET["on_retrieve"] = lambda: _set_tok(token2, expires_at=_iso(-1))
    r = post_hook(client, qa_event(sid2, c2["company_id"]))
    assert r.json().get("reason") == "token_revoked_or_expired" and entitlements(client, c2)["activated"] is False


# ======================================================================== resume / recuperação de checkout

@pytest.mark.parametrize("ret", [
    {"session": {"amount_total": 100}}, {"session": {"currency": "usd"}}, {"session": {"amount_subtotal": 1000}},
    {"session": {"url": "https://checkout.stripe.test/generica"}},          # URL que não é a da sessão associada
    {"session": {"expires_at": 4102444800}}, {"session": {"client_reference_id": "outra"}},
    {"session": {"metadata": {"company_id": "outra", "plan": "start", "qa_zero": "true"}}},
    {"no_discount": True}, {"fmt": "unknown"}, {"coupon_id": "outro_cupao"},
    {"coupon": {"percent_off": 50}}, {"coupon": {"max_redemptions": 2}},
])
def test_resume_revalidates_everything_and_never_delivers_a_link_that_fails(client, owner, qa_on, ret):
    token, c, sid = new_flow(client, owner, "rsm")
    RET.update(ret)
    r = start_checkout(client, c)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "qa_checkout_revalidation_failed", r.text
    assert "http" not in r.text and "url" not in r.json()["detail"]                         # nenhum link entregue
    assert EXPIRED == [sid]                                                                 # sessão duvidosa expirada
    assert _db(lambda d: d.checkout_locks.find_one({"company_id": c["company_id"]})) is None
    assert entitlements(client, c)["activated"] is False


def test_resume_stripe_unavailable_is_503_without_link(client, owner, qa_on):
    token, c, sid = new_flow(client, owner, "rsmdown")
    RET["fail"] = True
    r = start_checkout(client, c)
    assert r.status_code == 503 and "http" not in r.text and EXPIRED == []


def test_resume_of_expired_or_completed_session(client, owner, qa_on):
    token, c, sid = new_flow(client, owner, "rsmst")
    FAKE_STRIPE["status"][sid] = "complete"
    r = start_checkout(client, c)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "payment_being_confirmed" and "http" not in r.text
    FAKE_STRIPE["status"][sid] = "expired"
    r = start_checkout(client, c)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "qa_checkout_expired" and "http" not in r.text
    r = start_checkout(client, c)                                            # reserva libertada: abre-se UMA nova sessão do mesmo cupão
    assert r.status_code == 200 and r.json()["resumed"] is False and r.json()["session_id"] != sid and len(CPN) == 1
    assert _tokdoc(token)["session_id"] == r.json()["session_id"]


def test_resume_refuses_a_reservation_that_is_not_this_flows(client, owner, qa_on):
    """Uma reserva aberta por outro caminho (p.ex. checkout público) nunca é devolvida como se fosse deste percurso."""
    token = issue(client, owner); c = register(client, "rsmpub")
    assert claim(client, c, token).status_code == 200
    now = datetime.now(timezone.utc)
    _db(lambda d: d.checkout_locks.insert_one({
        "_id": f"{c['company_id']}:start", "company_id": c["company_id"], "plan": "start", "group": "start", "state": "ready",
        "session_id": "cs_publica", "url": "https://checkout.stripe.test/cs_publica", "attempt_id": "att_publica",
        "created_at": now.isoformat(), "expires_at": (now + timedelta(minutes=30)).isoformat()}))
    r = start_checkout(client, c)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "qa_checkout_not_resumable" and "cs_publica" not in r.text
    assert FAKE_STRIPE["calls"] == 0


def test_resume_refuses_session_associated_to_another_token_state(client, owner, qa_on):
    token, c, sid = new_flow(client, owner, "rsmassoc")
    _set_tok(token, session_id="cs_outra_sessao")                                           # o token aponta para outra sessão
    r = start_checkout(client, c)
    assert r.status_code == 409 and "http" not in r.text and EXPIRED == [sid]
    assert entitlements(client, c)["activated"] is False


def test_resume_after_revoke_or_expiry_is_refused(client, owner, qa_on):
    token, c, sid = new_flow(client, owner, "rsmrev")
    _set_tok(token, expires_at=_iso(-1))
    assert start_checkout(client, c).status_code == 403
    token2, c2, sid2 = new_flow(client, owner, "rsmrev2")
    client.post(f"/api/superadmin/qa-zero/tokens/{_tokdoc(token2)['_id'][:12]}/revoke", headers=owner)
    assert start_checkout(client, c2).status_code == 403


def test_recovery_after_lost_create_response_adopts_and_revalidates(client, owner, qa_on):
    token = issue(client, owner); c = register(client, "rsmlost")
    assert claim(client, c, token).status_code == 200
    FAKE_STRIPE["script"].append("lost_response")                                          # criada no Stripe, resposta perdida
    r = start_checkout(client, c)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "checkout_creation_unconfirmed" and "http" not in r.text
    assert _tokdoc(token).get("session_id") is None                                        # o token ainda não conhece a sessão
    old = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    _db(lambda d: d.checkout_locks.update_many({"company_id": c["company_id"]}, {"$set": {"created_at": old}}))
    r = start_checkout(client, c)                                                          # recuperação: encontra, revalida, associa
    assert r.status_code == 200 and r.json()["resumed"] is True, r.text
    assert _tokdoc(token)["session_id"] == r.json()["session_id"] and _tokdoc(token)["state"] == "session_created"
    assert r.json()["url"] == FAKE_STRIPE["sessions"][r.json()["session_id"]]["url"]
    assert post_hook(client, qa_event(r.json()["session_id"], c["company_id"])).json().get("activated") == "start"
