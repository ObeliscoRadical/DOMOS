"""
Diagnóstico Stripe de execução única (stripe_diagnostic.py): sessão Checkout de teste, nunca aberta, expirada de imediato, entrega ASSINADA de
checkout.session.expired e nenhuma alteração de planos. Stripe FALSO (nenhuma chamada de rede, nem live). Só dados fictícios.
Executar:  cd backend && python -m pytest tests/test_stripe_diagnostic.py -q
"""
import asyncio
import json
import logging
import threading
import time

import pytest
import stripe

from test_domus_plans_local import (  # noqa: F401
    client, owner, fake_llm, _cleanup_uploads, register, activate, company_with, _db, _auth, server, signed, WHSEC,
)
import stripe_config
import stripe_diagnostic as sd

KEY = "sk_test_CHAVE_FICTICIA_nao_usar_123456"
SECRET_URL = "https://checkout.stripe.test/c/pay/URL_SECRETA_DA_SESSAO#fragmento"
SID = "cs_test_diag_0123456789abcdef"


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


@pytest.fixture
def fake(monkeypatch, client):
    """Stripe falso para criar/expirar/ler sessões. ``expire`` dispara (opcionalmente) a entrega assinada ao webhook REAL da app."""
    monkeypatch.setenv("STRIPE_SECRET_KEY", KEY); monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", WHSEC)
    monkeypatch.setenv("STRIPE_MODE", "test"); monkeypatch.setenv("FRONTEND_URL", "https://previa.example.test")
    monkeypatch.delenv("CHECKOUT_ENABLED", raising=False)
    monkeypatch.setattr(sd, "_WEBHOOK_WAIT_S", 3)
    st = {"create": [], "expire": [], "retrieve": [], "deliver": True, "fail_create": None, "fail_expire": False, "livemode": False,
          "mutate_on_expire": None, "deliver_status": None, "responses": []}

    def fake_create(**kw):
        st["create"].append(kw)
        if st["fail_create"]:
            raise st["fail_create"]
        return {"id": SID, "object": "checkout.session", "url": SECRET_URL, "status": "open", "livemode": st["livemode"]}

    def event():
        return {"id": "evt_diag_1", "object": "event", "type": "checkout.session.expired", "livemode": st["deliver_status"] or False,
                "data": {"object": {"id": SID, "object": "checkout.session", "status": "expired", "livemode": False,
                                    "metadata": st["create"][0]["metadata"] if st["create"] else {}}}}

    def deliver():
        time.sleep(0.15)
        payload, headers = signed(event())
        r = client.post("/api/billing/webhook", content=payload, headers=headers)
        st["responses"].append((r.status_code, r.json() if r.status_code == 200 else r.text))

    def fake_expire(sid, **kw):
        st["expire"].append((sid, kw.get("api_key")))
        if st["fail_expire"]:
            raise stripe.APIConnectionError(f"sem ligação com a chave {KEY}")
        if st["mutate_on_expire"]:
            st["mutate_on_expire"]()
        if st["deliver"]:
            threading.Thread(target=deliver, daemon=True).start()
        return {"id": sid, "status": "expired"}

    def fake_retrieve(sid, **kw):
        st["retrieve"].append(sid)
        return {"id": sid, "status": "expired", "payment_status": "unpaid", "mode": "payment", "livemode": st["livemode"], "amount_total": 50,
                "customer": None, "payment_intent": None, "url": None}

    monkeypatch.setattr(stripe.checkout.Session, "create", staticmethod(fake_create))
    monkeypatch.setattr(stripe.checkout.Session, "expire", staticmethod(fake_expire))
    monkeypatch.setattr(stripe.checkout.Session, "retrieve", staticmethod(fake_retrieve))
    _db(lambda x: x.stripe_diagnostics.delete_many({}))
    return st


def _doc(run_id):
    return _db(lambda x: x.stripe_diagnostics.find_one({"_id": run_id}))


def _everything(run_id, out, caplog, capsys):
    return json.dumps(_doc(run_id), default=str) + json.dumps(out, default=str) + caplog.text + capsys.readouterr().out


def _snapshot():
    return _db(lambda x: x.companies.find({}, {"_id": 0, "id": 1, "subscription": 1}).to_list(1000))


def test_full_run_creates_expires_and_proves_signed_delivery_without_touching_plans(client, owner, fake, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    c = company_with(client, owner, "pro")
    before = _snapshot()
    assert stripe_config.new_checkouts_open() is False
    out = _run(sd.run_once(server.raw_db, "diag-run-0001", "test"))
    time.sleep(0.2)
    assert out["state"] == "passed" and out["expired_event_received"] is True and out["state_unchanged"] is True
    assert out["expired_event"]["signature_verified"] is True and out["expired_event"]["event_id"] == "evt_diag_1"
    assert out["session_check"]["status"] == "expired" and out["session_check"]["payment_status"] == "unpaid"
    # parâmetros: payment, 50 cêntimos, sem customer/e-mail/cartão, metadados sem empresa/plano
    kw = fake["create"][0]
    assert kw["mode"] == "payment" and kw["line_items"][0]["price_data"]["unit_amount"] == 50 and kw["api_key"] == KEY
    assert not ({"customer", "customer_email", "customer_creation", "payment_method_types", "payment_method_data", "payment_method_options"} & set(kw))
    assert kw["metadata"] == {"domos_diagnostic": "true", "run_id": "diag-run-0001"} and kw["idempotency_key"] == "domos-diag-diag-run-0001"
    assert 25 * 60 < kw["expires_at"] - time.time() <= 31 * 60                            # rede de segurança de 30 min
    assert fake["expire"] == [(SID, KEY)] and fake["retrieve"] == [SID]                    # expirada logo a seguir à criação
    # nada mudou e as vendas continuam fechadas
    assert _snapshot() == before and stripe_config.new_checkouts_open() is False
    assert _db(lambda x: x.checkout_locks.count_documents({"company_id": c["company_id"]})) == 0
    # a URL, a chave e o segredo do webhook nunca aparecem em BD, resposta, logs ou stdout
    blob = _everything("diag-run-0001", out, caplog, capsys)
    for secret in (SECRET_URL, "URL_SECRETA", KEY, "CHAVE_FICTICIA", WHSEC, SID):
        assert secret not in blob, secret
    assert out["session"].startswith("cs_test_") and "…" in out["session"]
    assert "_sid" not in _doc("diag-run-0001")


def test_each_run_id_runs_at_most_once(client, owner, fake):
    assert _run(sd.run_once(server.raw_db, "diag-run-0002", "test"))["state"] == "passed"
    again = _run(sd.run_once(server.raw_db, "diag-run-0002", "test"))
    assert again == {"run_id": "diag-run-0002", "state": "already_ran"} and len(fake["create"]) == 1


def test_missing_webhook_delivery_is_reported_not_faked(client, owner, fake):
    fake["deliver"] = False
    out = _run(sd.run_once(server.raw_db, "diag-run-0003", "test"))
    assert out["state"] == "completed_without_webhook" and out["expired_event_received"] is False and out["session_check"]["status"] == "expired"


@pytest.mark.parametrize("run_id,confirm,env,why", [
    ("curto", "test", {}, "run_id"), ("DIAG_MAIÚSCULAS", "test", {}, "run_id"), ("diag-run-0004", "", {}, "confirmação"),
    ("diag-run-0004", "live", {}, "confirmação"), ("diag-run-0004", "test", {"STRIPE_MODE": ""}, "configuração"),
    ("diag-run-0004", "test", {"STRIPE_SECRET_KEY": "sk_live_FICTICIA"}, "configuração"),
    ("diag-run-0004", "test", {"STRIPE_WEBHOOK_SECRET": ""}, "configuração"), ("diag-run-0004", "test", {"FRONTEND_URL": ""}, "FRONTEND_URL"),
])
def test_refuses_before_touching_stripe_or_marking_the_run(client, owner, fake, monkeypatch, run_id, confirm, env, why):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    out = _run(sd.run_once(server.raw_db, run_id, confirm))
    assert out["state"] == "refused" and why in out["reason"]
    assert fake["create"] == [] and fake["expire"] == [] and _doc(run_id) is None


def test_create_failure_records_only_safe_metadata(client, owner, fake, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    fake["fail_create"] = stripe.AuthenticationError(f"Invalid API Key provided: {KEY}", http_status=401)
    out = _run(sd.run_once(server.raw_db, "diag-run-0005", "test"))
    assert out["state"] == "failed" and out["step"] == "create" and out["error"]["type"] == "AuthenticationError" and out["error"]["http_status"] == 401
    assert KEY not in _everything("diag-run-0005", out, caplog, capsys) and fake["expire"] == []


def test_expire_failure_is_flagged_loudly_with_the_30_minute_safety_net(client, owner, fake, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    fake["fail_expire"] = True
    out = _run(sd.run_once(server.raw_db, "diag-run-0006", "test"))
    assert out["state"] == "failed" and out["step"] == "expire" and "NÃO foi expirada" in out["note"] and len(fake["expire"]) == 2     # tentou duas vezes
    assert KEY not in _everything("diag-run-0006", out, caplog, capsys)


def test_session_from_the_wrong_mode_is_expired_and_never_trusted(client, owner, fake):
    fake["livemode"] = True                                                          # STRIPE_MODE=test mas a sessão diz live
    out = _run(sd.run_once(server.raw_db, "diag-run-0007", "test"))
    assert out["state"] == "failed" and out["error"]["type"] == "mode_mismatch" and len(fake["expire"]) >= 1 and fake["retrieve"] == []


def test_a_plan_change_during_the_run_makes_it_inconclusive_not_passed(client, owner, fake):
    c = company_with(client, owner, "start")
    fake["mutate_on_expire"] = lambda: _db(lambda x: x.companies.update_one({"id": c["company_id"]}, {"$set": {"subscription.plan": "complete"}}))
    out = _run(sd.run_once(server.raw_db, "diag-run-0008", "test"))
    assert out["state"] == "failed" and out["state_unchanged"] is False
    _db(lambda x: x.companies.update_one({"id": c["company_id"]}, {"$set": {"subscription.plan": "start"}}))


# ── webhook existente: só regista a entrega, só depois de assinatura e modo validados ──
def _diag_event(run_id, sid, livemode=False):
    return {"id": "evt_x", "object": "event", "type": "checkout.session.expired", "livemode": livemode,
            "data": {"object": {"id": sid, "object": "checkout.session", "status": "expired", "livemode": livemode,
                                "metadata": {"domos_diagnostic": "true", "run_id": run_id}}}}


def _seed(run_id, sid):
    _db(lambda x: x.stripe_diagnostics.insert_one({"_id": run_id, "run_id": run_id, "state": "expired", "_sid": sid}))


def test_webhook_rejects_unsigned_and_badly_signed_diagnostic_events(client, owner, fake):
    _seed("diag-run-0009", SID)
    payload = json.dumps(_diag_event("diag-run-0009", SID)).encode()
    assert client.post("/api/billing/webhook", content=payload, headers={"content-type": "application/json"}).status_code == 400
    bad, headers = signed(_diag_event("diag-run-0009", SID), secret="whsec_errado")
    assert client.post("/api/billing/webhook", content=bad, headers=headers).status_code == 400
    assert "expired_event" not in _doc("diag-run-0009")


def test_webhook_ignores_events_of_another_mode_or_another_session(client, owner, fake):
    _seed("diag-run-0010", SID)
    p, h = signed(_diag_event("diag-run-0010", SID, livemode=True))                    # live com STRIPE_MODE=test
    assert client.post("/api/billing/webhook", content=p, headers=h).status_code == 400
    p, h = signed(_diag_event("diag-run-0010", "cs_test_OUTRA_sessao"))
    r = client.post("/api/billing/webhook", content=p, headers=h)
    assert r.status_code == 200 and r.json() == {"received": True, "diagnostic": False}
    assert "expired_event" not in _doc("diag-run-0010")
    p, h = signed(_diag_event("diag-run-0010", SID))
    assert client.post("/api/billing/webhook", content=p, headers=h).json()["diagnostic"] is True
    p, h = signed(_diag_event("diag-run-0010", SID))
    assert client.post("/api/billing/webhook", content=p, headers=h).json()["diagnostic"] is False      # segunda entrega não sobrescreve


def test_diagnostic_event_never_releases_reservations_or_changes_plans(client, owner, fake):
    c = company_with(client, owner, "pro")
    before = _snapshot()
    ev = _diag_event("diag-run-0011", SID)
    ev["data"]["object"]["metadata"].update({"company_id": c["company_id"], "plan": "complete"})     # mesmo com metadados maliciosos
    _seed("diag-run-0011", SID)
    p, h = signed(ev)
    assert client.post("/api/billing/webhook", content=p, headers=h).status_code == 200
    assert _snapshot() == before


def test_regular_expired_event_path_is_unchanged(client, owner, fake):
    ev = {"id": "evt_normal", "object": "event", "type": "checkout.session.expired", "livemode": False,
          "data": {"object": {"id": "cs_test_normal", "object": "checkout.session", "livemode": False, "metadata": {}}}}
    p, h = signed(ev)
    r = client.post("/api/billing/webhook", content=p, headers=h)
    assert r.status_code == 200 and r.json() == {"received": True, "released": False}


# ── arranque opt-in: sem variável não faz nada; sem nova rota ─────────────────
def test_startup_hook_is_inert_without_the_variable_and_adds_no_route(monkeypatch):
    monkeypatch.delenv("STRIPE_DIAGNOSTIC_RUN_ID", raising=False)
    assert sd.schedule_if_requested(server.raw_db) is None
    paths = {getattr(r, "path", "") for r in server.app.routes}
    assert not [p for p in paths if "diagnos" in p.lower()]


def test_startup_hook_schedules_exactly_one_run_when_requested(monkeypatch):
    calls = []

    async def fake_run(raw, run_id, confirm, *a, **k):
        calls.append((run_id, confirm))
    monkeypatch.setattr(sd, "run_once", fake_run)
    monkeypatch.setenv("STRIPE_DIAGNOSTIC_RUN_ID", "diag-run-0012"); monkeypatch.setenv("STRIPE_DIAGNOSTIC_MODE_CONFIRM", "test")

    async def go():
        t = sd.schedule_if_requested(server.raw_db)
        await t
    _run(go())
    assert calls == [("diag-run-0012", "test")]
