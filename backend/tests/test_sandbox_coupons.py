"""
Cupões de 100 % SÓ para o sandbox local (sandbox_coupons.py): allowlist por plano, uso único, checkout autenticado, base isolada e modo de teste.
Prova também que fora desse sandbox (live, produção ou porta fechada) o total ZERO continua a ser rejeitado. Stripe FALSO; só dados fictícios.
Executar:  cd backend && python -m pytest tests/test_sandbox_coupons.py -q
"""
import json

import pytest
import stripe

from test_domus_plans_local import (  # noqa: F401
    client, owner, fake_llm, _cleanup_uploads, register, activate, _db, _auth, server, stripe_on, FAKE_STRIPE, signed, post_hook, WHSEC,
)
import sandbox_coupons as sc
import stripe_config

PRICES = {"start": 1590, "pro": 1490, "complete": 2990}
COUPONS = []


@pytest.fixture
def sbx(monkeypatch, stripe_on):
    """Sandbox local isolado: modo de teste, base «domus_preview…», Mongo e front locais, flag ligada, cupão Stripe falso."""
    monkeypatch.setenv("SANDBOX_COUPONS_ENABLED", "true")
    monkeypatch.setenv("DB_NAME", "domus_preview_teste")
    monkeypatch.setenv("MONGO_URL", "mongodb://localhost:27017")
    monkeypatch.setenv("FRONTEND_URL", "http://127.0.0.1:8001")
    COUPONS.clear()

    def fake_coupon(**kw):
        COUPONS.append(kw)
        if FAKE_STRIPE.get("coupon_fail"):
            raise stripe.APIConnectionError("sem ligação")
        return {"id": f"cpn_test_{len(COUPONS)}", "percent_off": 100, "livemode": False}
    monkeypatch.setattr(stripe.Coupon, "create", staticmethod(fake_coupon))
    FAKE_STRIPE.pop("coupon_fail", None)
    _db(lambda x: x.sandbox_coupons.delete_many({}))
    assert sc.active() is True
    return stripe_on


def _codes():
    async def go(raw):
        return await sc.generate(raw)
    return _db(go)


def _checkout(client, h, plan, code=None):
    body = {"plan_id": plan, **({"coupon_code": code} if code is not None else {})}
    return client.post("/api/billing/create-checkout-session", json=body, headers=h)


def _zero_event(session_id, company_id, plan, status="no_payment_required", price=None, discount=None, total=0, coupon_meta=True, live=False):
    price = PRICES[plan] if price is None else price
    md = {"company_id": company_id, "plan": plan, **({"sandbox_coupon": "true"} if coupon_meta else {})}
    return {"id": "evt_" + session_id, "object": "event", "type": "checkout.session.completed", "livemode": live,
            "data": {"object": {"id": session_id, "object": "checkout.session", "payment_status": status, "livemode": live, "mode": "payment",
                                "amount_total": total, "amount_subtotal": price, "currency": "eur",
                                "total_details": {"amount_discount": price if discount is None else discount}, "metadata": md}}}


def _sid_of(r):
    return r.json()["session_id"]


def _ent(client, h):
    return client.get("/api/billing/entitlements", headers=h).json()


# ── porta fechada por omissão e fora do sandbox local ─────────────────────────
@pytest.mark.parametrize("breaker", [
    {"SANDBOX_COUPONS_ENABLED": ""}, {"SANDBOX_COUPONS_ENABLED": "false"}, {"STRIPE_MODE": "live", "STRIPE_SECRET_KEY": "sk_live_FICTICIA"},
    {"STRIPE_MODE": ""}, {"DB_NAME": "domus_producao"}, {"DB_NAME": "domus_local_abc"}, {"MONGO_URL": "mongodb+srv://cluster0.mongodb.net/x"},
    {"FRONTEND_URL": "https://domus.onrender.com"}, {"FRONTEND_URL": ""}, {"STRIPE_WEBHOOK_SECRET": ""}])
def test_gate_is_closed_unless_every_sandbox_condition_holds(sbx, monkeypatch, breaker):
    for k, v in breaker.items():
        monkeypatch.setenv(k, v)
    assert sc.active() is False


def test_plans_endpoint_advertises_coupons_only_in_the_sandbox(client, sbx, monkeypatch):
    assert client.get("/api/billing/plans").json()["sandbox_coupons"] is True
    monkeypatch.setenv("FRONTEND_URL", "https://domus.onrender.com")
    assert client.get("/api/billing/plans").json()["sandbox_coupons"] is False


def test_generate_refuses_outside_the_sandbox_and_never_stores_plain_codes(client, sbx, monkeypatch):
    codes = _codes()
    assert set(codes) == {"start", "pro", "complete"} and codes["pro"].startswith("SBX-PRO-")
    docs = _db(lambda x: x.sandbox_coupons.find({}, {"_id": 0}).to_list(10))
    assert len(docs) == 3 and all(d["status"] == "available" and len(d["code_hash"]) == 64 for d in docs)
    assert not any(c in json.dumps(docs) for c in codes.values())
    monkeypatch.setenv("DB_NAME", "domus_producao")
    with pytest.raises(RuntimeError):
        _db(lambda x: sc.generate(x))


# ── o cenário do Diego: Start → Pro → Complete na MESMA conta, cada um com o seu código ─
@pytest.mark.parametrize("status", ["no_payment_required", "paid"])
def test_three_checkouts_same_account_with_one_use_codes(client, owner, sbx, status):
    codes = _codes()
    c = register(client, "tres"); h, cid = c["headers"], c["company_id"]
    for plan, modules in (("start", 0), ("pro", 4), ("complete", 8)):
        r = _checkout(client, h, plan, codes[plan])
        assert r.status_code == 200, r.text
        kw = sbx[-1]
        assert kw["line_items"][0]["price_data"]["unit_amount"] == PRICES[plan]         # o preço do plano NÃO é alterado; só há desconto
        assert kw["discounts"] == [{"coupon": f"cpn_test_{len(COUPONS)}"}] and kw["metadata"]["sandbox_coupon"] == "true" and "payment_intent_data" not in kw
        assert COUPONS[-1]["percent_off"] == 100 and COUPONS[-1]["duration"] == "once" and COUPONS[-1]["max_redemptions"] == 1
        sid = _sid_of(r)
        before = _ent(client, h)
        res = post_hook(client, _zero_event(sid, cid, plan, status=status)).json()
        assert res.get("activated") == plan, res
        ent = _ent(client, h)
        assert ent["plan"] == plan and len(ent["ai_modules_allowed"]) == modules
        assert post_hook(client, _zero_event(sid, cid, plan, status=status)).json().get("duplicate") is True       # reenvio: idempotente
        assert _ent(client, h)["period_end"] == ent["period_end"] and before is not None
        # o mesmo código não volta a funcionar
        again = _checkout(client, h, plan, codes[plan])
        assert again.status_code == 400                                                  # Start: «já está ativo»; Pro/Complete: código usado
        assert plan == "start" or again.json()["detail"]["code"] == "coupon_invalid"
    states = sorted(d["status"] for d in _db(lambda x: x.sandbox_coupons.find({}, {"_id": 0}).to_list(10)))
    assert states == ["used", "used", "used"]


# ── allowlist por plano, uso único, autenticação ──────────────────────────────
def test_code_of_another_plan_unknown_code_and_reuse_are_refused_without_touching_stripe(client, owner, sbx):
    codes = _codes()
    c = register(client, "alheio"); h = c["headers"]
    calls = len(sbx)
    for bad in (codes["pro"], codes["complete"], "SBX-START-INEXISTENTE"):
        r = _checkout(client, h, "start", bad)
        assert r.status_code == 400 and r.json()["detail"]["code"] == "coupon_invalid", bad
    assert len(sbx) == calls and COUPONS == []                                           # nada foi enviado ao Stripe
    assert {d["status"] for d in _db(lambda x: x.sandbox_coupons.find({}, {"_id": 0}).to_list(10))} == {"available"}
    assert _checkout(client, h, "start", codes["start"]).status_code == 200              # a reserva foi libertada: o código certo funciona
    other = register(client, "outra")
    assert _checkout(client, other["headers"], "start", codes["start"]).status_code == 400    # já reservado/usado por outra empresa


def test_checkout_with_a_code_requires_authentication_and_an_admin(client, owner, sbx):
    codes = _codes()
    assert client.post("/api/billing/create-checkout-session", json={"plan_id": "start", "coupon_code": codes["start"]}).status_code in (401, 403)
    assert {d["status"] for d in _db(lambda x: x.sandbox_coupons.find({}, {"_id": 0}).to_list(10))} == {"available"}


def test_stripe_failures_give_the_code_back_when_nothing_was_created(client, owner, sbx):
    codes = _codes()
    c = register(client, "falha"); h = c["headers"]
    FAKE_STRIPE["coupon_fail"] = True
    assert _checkout(client, h, "start", codes["start"]).status_code == 502
    FAKE_STRIPE["coupon_fail"] = False
    assert {d["status"] for d in _db(lambda x: x.sandbox_coupons.find({"plan": "start"}, {"_id": 0}).to_list(10))} == {"available"}
    FAKE_STRIPE["fail"]["create"] = True                                                 # o Stripe recusa a sessão (definitivo)
    assert _checkout(client, h, "start", codes["start"]).status_code == 502
    FAKE_STRIPE["fail"]["create"] = False
    assert _checkout(client, h, "start", codes["start"]).status_code == 200


# ── a confirmação paga NÃO é afrouxada, mesmo no sandbox ──────────────────────
@pytest.mark.parametrize("variant", ["not_reserved", "partial_discount", "wrong_total", "wrong_plan", "no_metadata", "other_company", "live_flag"])
def test_zero_total_is_only_accepted_for_the_exact_reserved_session(client, owner, sbx, variant):
    codes = _codes()
    c = register(client, "rigor"); h, cid = c["headers"], c["company_id"]
    r = _checkout(client, h, "start", codes["start"]); sid = _sid_of(r)
    ev = {
        "not_reserved": _zero_event("cs_test_nunca_reservada", cid, "start"),
        "partial_discount": _zero_event(sid, cid, "start", discount=1000),
        "wrong_total": _zero_event(sid, cid, "start", total=100),
        "wrong_plan": _zero_event(sid, cid, "pro"),
        "no_metadata": _zero_event(sid, cid, "start", coupon_meta=False),
        "other_company": _zero_event(sid, register(client, "intruso")["company_id"], "start"),
        "live_flag": _zero_event(sid, cid, "start", live=True),
    }[variant]
    res = post_hook(client, ev)
    assert res.status_code in (200, 400)
    assert not _ent(client, h)["activated"]                                                 # nada ativado
    assert {d["status"] for d in _db(lambda x: x.sandbox_coupons.find({"plan": "start"}, {"_id": 0}).to_list(10))} == {"reserved"}
    ok = post_hook(client, _zero_event(sid, cid, "start")).json()                          # a sessão certa continua a funcionar depois
    assert ok.get("activated") == "start"


def test_unsigned_or_badly_signed_zero_total_events_are_rejected(client, owner, sbx):
    codes = _codes()
    c = register(client, "assin"); h, cid = c["headers"], c["company_id"]
    sid = _sid_of(_checkout(client, h, "start", codes["start"]))
    assert post_hook(client, _zero_event(sid, cid, "start"), secret="whsec_errado").status_code == 400
    assert client.post("/api/billing/webhook", content=json.dumps(_zero_event(sid, cid, "start")).encode(), headers={"content-type": "application/json"}).status_code == 400
    assert not _ent(client, h)["activated"]


# ── fora do sandbox: total zero rejeitado (live/produção/porta fechada) ───────
@pytest.fixture
def live(monkeypatch, stripe_on):
    monkeypatch.setenv("STRIPE_MODE", "live"); monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_live_FICTICIA_nao_usar")
    monkeypatch.setenv("SANDBOX_COUPONS_ENABLED", "true")                       # mesmo com a flag ligada por engano…
    monkeypatch.setenv("DB_NAME", "domus_producao"); monkeypatch.setenv("FRONTEND_URL", "https://domus.onrender.com")
    FAKE_STRIPE["livemode"] = True
    assert stripe_config.config_valid() and sc.active() is False
    return stripe_on


def test_live_rejects_coupon_codes_and_never_reserves_or_calls_stripe(client, owner, live, monkeypatch):
    c = register(client, "livecp"); h = c["headers"]
    calls = len(live)
    called = []
    monkeypatch.setattr(stripe.Coupon, "create", staticmethod(lambda **k: called.append(k)))
    r = _checkout(client, h, "start", "SBX-START-QUALQUER")
    assert r.status_code == 400 and r.json()["detail"]["code"] == "coupon_not_supported"
    assert len(live) == calls and called == []
    assert client.get("/api/billing/plans").json()["sandbox_coupons"] is False


@pytest.mark.parametrize("status", ["paid", "no_payment_required"])
@pytest.mark.parametrize("coupon_meta", [True, False])
def test_live_rejects_total_zero_whatever_the_status_or_metadata(client, owner, live, status, coupon_meta):
    c = register(client, "livezero"); h, cid = c["headers"], c["company_id"]
    res = post_hook(client, _zero_event("cs_live_zero_" + status + str(coupon_meta), cid, "start", status=status, coupon_meta=coupon_meta, live=True))
    assert res.status_code == 200 and "activated" not in res.json()
    assert res.json().get("needs_review") or res.json().get("ignored") == "not_paid"
    assert not _ent(client, h)["activated"]


def test_live_normal_paid_flow_is_unchanged(client, owner, live):
    c = register(client, "livepago"); h, cid = c["headers"], c["company_id"]
    ev = _zero_event("cs_live_pago_1", cid, "start", status="paid", total=1590, discount=0, coupon_meta=False, live=True)
    assert post_hook(client, ev).json().get("activated") == "start" and _ent(client, h)["activated"]


def test_gate_closed_in_test_mode_also_rejects_zero_total(client, owner, sbx, monkeypatch):
    codes = _codes()
    c = register(client, "fechada"); h, cid = c["headers"], c["company_id"]
    sid = _sid_of(_checkout(client, h, "start", codes["start"]))
    monkeypatch.setenv("SANDBOX_COUPONS_ENABLED", "false")                      # porta fechada depois da sessão criada
    res = post_hook(client, _zero_event(sid, cid, "start", status="paid"))
    assert "activated" not in res.json() and not _ent(client, h)["activated"]
    assert post_hook(client, _zero_event(sid, cid, "start")).json().get("ignored") == "not_paid"
