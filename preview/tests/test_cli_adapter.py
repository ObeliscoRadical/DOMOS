"""Testes do adaptador Stripe CLI (preview/stripe_cli_adapter.py) com a CLI FALSA. Sem rede, sem credenciais.
Correr:  preview/.venv/bin/python -m pytest preview/tests -q"""
import json, os, signal, subprocess, sys, time, urllib.request, hmac, hashlib
from pathlib import Path
import pytest, stripe

HERE = Path(__file__).resolve().parent
PREVIEW = HERE.parent
sys.path.insert(0, str(PREVIEW)); sys.path.insert(0, str(PREVIEW.parent / "backend"))
from stripe_cli_adapter import CliAdapter, flatten, redact   # noqa: E402
import checkout_guard                                          # noqa: E402

FAKE = str(HERE / "fake_stripe_cli.py")
ACCT = "acct_FAKE123"

@pytest.fixture
def ad(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_STRIPE_STATE", str(tmp_path / "st.json"))
    monkeypatch.setenv("FAKE_STRIPE_LOG", str(tmp_path / "log.jsonl"))
    monkeypatch.delenv("FAKE_STRIPE_MODE", raising=False)
    monkeypatch.setenv("STRIPE_API_KEY", "sk_test_SHOULD_NOT_LEAK")   # tem de ser removido do subprocesso
    a = CliAdapter(FAKE, ACCT, timeout=5)
    a.log = tmp_path / "log.jsonl"
    return a

def log(a): return [json.loads(l) for l in a.log.read_text().splitlines()]

PARAMS = dict(mode="payment", client_reference_id="c1", customer_email="a@example.test", success_url="http://x/planos?checkout=success",
              line_items=[{"quantity": 1, "price_data": {"currency": "eur", "unit_amount": 1590, "product_data": {"name": "Domus Start"}}}],
              metadata={"company_id": "c1", "plan": "start", "attempt_id": "att1"}, payment_intent_data={"metadata": {"attempt_id": "att1"}}, expires_at=None)

def test_flatten_bracket_syntax():
    f = flatten(PARAMS)
    assert "line_items[0][price_data][unit_amount]=1590" in f and "metadata[attempt_id]=att1" in f
    assert not any(x.startswith("expires_at") for x in f)
    assert flatten({"a": True}) == ["a=true"]

def test_account_ok_and_mismatch(ad):
    assert ad.verify_account() == ACCT
    bad = CliAdapter(FAKE, "acct_OTHER", timeout=5)
    with pytest.raises(SystemExit) as e: bad.verify_account()
    assert "acct_FAKE123" not in str(e.value)
    with pytest.raises(SystemExit): CliAdapter(FAKE, "", timeout=5).verify_account()

def test_webhook_secret_never_in_args(ad):
    assert ad.webhook_secret().startswith("whsec_")
    assert all("whsec_" not in " ".join(r["argv"]) for r in log(ad))

def test_no_live_no_apikey_no_stripe_env(ad):
    ad.verify_account(); ad.create(idempotency_key="k1", api_key="sk_test_X", **PARAMS)
    for r in log(ad):
        assert "--live" not in r["argv"] and "--api-key" not in r["argv"]
        assert r["has_stripe_env"] == []
        assert not any("sk_test" in a for a in r["argv"])

def test_idempotency_preserved_and_replay(ad):
    s1 = ad.create(idempotency_key="domus-checkout-att1", **PARAMS)
    s2 = ad.create(idempotency_key="domus-checkout-att1", **PARAMS)
    assert s1["id"] == s2["id"] and s1.url.startswith("https://checkout.stripe.com/")
    create_calls = [r for r in log(ad) if r["argv"][:3] == ["checkout", "sessions", "create"]]
    assert all(r["argv"][r["argv"].index("--idempotency") + 1] == "domus-checkout-att1" for r in create_calls)
    other = dict(PARAMS, customer_email="b@example.test")
    with pytest.raises(stripe.IdempotencyError) as e: ad.create(idempotency_key="domus-checkout-att1", **other)
    assert checkout_guard.classify_error(e.value, replay=False) != "definitive"

def test_retrieve_expire_list_pagination(ad):
    ids = [ad.create(idempotency_key=f"k{i}", **PARAMS)["id"] for i in range(5)]
    assert ad.retrieve(ids[0])["status"] == "open"
    assert ad.expire(ids[0])["status"] == "expired"
    seen, after = [], None
    while True:
        kw = dict(created={"gte": 1}, limit=2); 
        if after: kw["starting_after"] = after
        page = ad.list(api_key="x", **kw); seen += [s["id"] for s in page["data"]]
        if not page["has_more"]: break
        after = page["data"][-1]["id"]
    assert sorted(seen) == sorted(ids)

def _mode(monkeypatch, m): monkeypatch.setenv("FAKE_STRIPE_MODE", m)

def test_livemode_refused(ad, monkeypatch):
    _mode(monkeypatch, "livemode_true")
    with pytest.raises(stripe.PermissionError): ad.create(idempotency_key="k", **PARAMS)

@pytest.mark.parametrize("mode,exc", [("invalid", stripe.InvalidRequestError), ("unauth", stripe.AuthenticationError), ("apierr", stripe.APIError),
                                      ("garbage", stripe.APIConnectionError)])
def test_error_mapping_and_classification(ad, monkeypatch, mode, exc):
    _mode(monkeypatch, mode)
    with pytest.raises(exc) as e: ad.create(idempotency_key="k", **PARAMS)
    cls = checkout_guard.classify_error(e.value, replay=False)
    if mode in ("invalid", "unauth"): assert cls == "definitive"
    else: assert cls != "definitive"      # indeterminado: pode ter sido criado → nunca libertar reserva
    assert "sk_test_ABCDEF" not in str(e.value)

def test_timeout_is_indeterminate(ad, monkeypatch):
    _mode(monkeypatch, "timeout"); ad.timeout = 1
    with pytest.raises(stripe.APIConnectionError) as e: ad.create(idempotency_key="k", **PARAMS)
    assert checkout_guard.classify_error(e.value, replay=False) != "definitive"

def test_missing_binary_is_indeterminate():
    with pytest.raises(stripe.APIConnectionError): CliAdapter("/nao/existe/stripe", ACCT).retrieve("cs_test_x")

def test_not_found_is_404(ad):
    with pytest.raises(stripe.InvalidRequestError) as e: ad.retrieve("cs_test_nope")
    assert e.value.http_status == 404

def test_redact():
    assert "sk_test_ABC" not in redact("x sk_test_ABC123 y whsec_AAA rk_test_B")

# ── integração: serve.py em modo cli com a CLI falsa ─────────────────────────────────────────────
def _post(url, data=None, headers=None):
    req = urllib.request.Request(url, data=json.dumps(data).encode() if isinstance(data, (dict, list)) else data, headers=headers or {}, method="POST")
    if isinstance(data, (dict, list)): req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=20) as r: return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e: return e.code, json.loads(e.read() or b"null")

def _get(url, token=None):
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"} if token else {})
    with urllib.request.urlopen(req, timeout=20) as r: return json.loads(r.read())

@pytest.mark.skipif(not (PREVIEW.parent / "frontend" / "build").exists(), reason="sem frontend/build")
def test_serve_cli_mode_end_to_end(tmp_path):
    port = 8077; base = f"http://127.0.0.1:{port}"
    env = dict(os.environ, PREVIEW_STRIPE="cli", STRIPE_SANDBOX_ACCOUNT_ID=ACCT, STRIPE_CLI_PATH=FAKE, PORT=str(port),
               FAKE_STRIPE_STATE=str(tmp_path / "st.json"), FAKE_STRIPE_LOG=str(tmp_path / "log.jsonl"))
    for k in [k for k in env if k.startswith("STRIPE_") and k not in ("STRIPE_SANDBOX_ACCOUNT_ID", "STRIPE_CLI_PATH")]: env.pop(k)
    # conta errada → recusa, sem arrancar
    bad = subprocess.run([sys.executable, str(PREVIEW / "serve.py")], env=dict(env, STRIPE_SANDBOX_ACCOUNT_ID="acct_OTHER"), capture_output=True, text=True, timeout=60)
    assert bad.returncode != 0 and "whsec_FAKELISTENER" not in bad.stdout + bad.stderr
    p = subprocess.Popen([sys.executable, str(PREVIEW / "serve.py")], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        for _ in range(60):
            try: st = _get(f"{base}/__sandbox__/status"); break
            except Exception: time.sleep(1)
        else: pytest.fail("servidor não arrancou")
        assert st["transport"] == "stripe-cli-oauth" and "whsec" not in json.dumps(st)
        sc, reg = _post(f"{base}/api/auth/register", {"name": "QA", "email": "qa-cli@example.test", "password": "Pass-12345-xyz", "company_name": "Empresa QA CLI"})
        assert sc in (200, 201), reg
        tok, cid = reg["access_token"], reg["company_id"]
        H = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}
        sc, ck = _post(f"{base}/api/billing/create-checkout-session", {"plan_id": "start"}, H)
        assert sc == 200 and ck["url"].startswith("https://checkout.stripe.com/"), ck
        calls = [json.loads(l) for l in (tmp_path / "log.jsonl").read_text().splitlines()]
        create = [c["argv"] for c in calls if c["argv"][:3] == ["checkout", "sessions", "create"]]
        assert create and create[0][create[0].index("--idempotency") + 1].startswith("domus-checkout-")
        assert all("--live" not in c["argv"] and "--api-key" not in c["argv"] and c["has_stripe_env"] == [] for c in calls)
        sess = list(json.load(open(tmp_path / "st.json"))["sessions"].values())[0]
        ev = {"id": "evt_fake1", "object": "event", "type": "checkout.session.completed", "livemode": False, "data": {"object": {**sess, "status": "complete", "payment_status": "paid", "amount_total": 1590, "currency": "eur"}}}
        body = json.dumps(ev); t = str(int(time.time()))
        sig = f"t={t},v1=" + hmac.new(b"whsec_FAKELISTENERSECRET0123456789", f"{t}.{body}".encode(), hashlib.sha256).hexdigest()
        assert _post(f"{base}/api/billing/webhook", body.encode(), {"Stripe-Signature": sig, "Content-Type": "application/json"})[0] == 200
        assert _post(f"{base}/api/billing/webhook", body.encode(), {"Stripe-Signature": "t=1,v1=00", "Content-Type": "application/json"})[0] == 400
        st = _get(f"{base}/__sandbox__/status")
        assert st["stripe_payments"] >= 1 and st["needs_review"] == 0, st
    finally:
        p.send_signal(signal.SIGTERM)
        try: out = p.communicate(timeout=15)[0]
        except Exception: p.kill(); out = p.communicate()[0]
    assert "whsec_FAKELISTENER" not in out and "sk_test_" not in out


def test_cli_mode_rejects_event_of_live_mode_at_webhook():
    """O modo cli configura STRIPE_MODE=test: um evento livemode=true nunca é aceite (ver testes do backend)."""
    src = (PREVIEW / "serve.py").read_text()
    assert '"STRIPE_MODE": "test"' in src and '"CHECKOUT_ENABLED": "true"' in src


def test_coupon_create_goes_through_the_cli_without_credentials(ad, tmp_path):
    import json
    c = ad.coupon_create(percent_off=100, duration="once", max_redemptions=1, name="DOMOS sandbox start", idempotency_key="k1", api_key="sk_test_NUNCA")
    assert c["id"].startswith("cpn_fake") and c["percent_off"] == "100" and c["duration"] == "once"
    log = [json.loads(x) for x in open(os.environ["FAKE_STRIPE_LOG"])]
    last = [e for e in log if e["argv"][:2] == ["coupons", "create"]][-1]
    assert "--live" not in last["argv"] and "--api-key" not in last["argv"] and "sk_test_NUNCA" not in " ".join(last["argv"]) and not last["has_stripe_env"]
    assert "--idempotency" in last["argv"]
