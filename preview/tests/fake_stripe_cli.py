#!/usr/bin/env python3
"""CLI Stripe FALSA para testar o adaptador (sem rede, sem credenciais). Estado em FAKE_STRIPE_STATE (json), registo em FAKE_STRIPE_LOG."""
import json, os, sys, time
args = sys.argv[1:]
MODE = os.environ.get("FAKE_STRIPE_MODE", "ok")
ST = os.environ.get("FAKE_STRIPE_STATE", "/tmp/fake_stripe_state.json")
LOG = os.environ.get("FAKE_STRIPE_LOG", "/tmp/fake_stripe_log.jsonl")
ACCT = os.environ.get("FAKE_STRIPE_ACCT", "acct_FAKE123")
with open(LOG, "a") as f:
    f.write(json.dumps({"argv": args, "has_stripe_env": [k for k in os.environ if k.startswith("STRIPE_")]}) + "\n")
def out(o, code=0, err=False):
    (sys.stderr if err else sys.stdout).write(json.dumps(o)); sys.exit(code)
def error(typ, code, msg, rc=1):
    out({"error": {"type": typ, "code": code, "message": msg}}, rc, err=True)
if "--live" in args or "--api-key" in args: error("invalid_request_error", "live", "proibido")
if any(k.startswith("STRIPE_") for k in os.environ): error("invalid_request_error", "env", "STRIPE_* presente")
if MODE == "timeout": time.sleep(60)
if MODE == "garbage": sys.stdout.write("<html>nope"); sys.exit(0)
if MODE == "unauth": error("authentication_error", None, "Invalid API Key provided: sk_test_ABCDEF123456")
if MODE == "apierr": error("api_error", None, "boom")
if args[:1] == ["listen"]:
    sys.stdout.write("whsec_FAKELISTENERSECRET0123456789\n"); sys.exit(0)
if args[:2] == ["get", "/v1/account"]: out({"id": ACCT, "object": "account"})
state = json.load(open(ST)) if os.path.exists(ST) else {"sessions": {}, "idem": {}, "n": 0}
def save(): json.dump(state, open(ST, "w"))
def kv(a):
    return sorted(a[i+1] for i, x in enumerate(a) if x == "-d")
if args[:2] == ["checkout", "sessions"]:
    op = args[2]
    live = MODE == "livemode_true"
    if op == "create":
        body = kv(args); idem = args[args.index("--idempotency")+1] if "--idempotency" in args else None
        if idem and idem in state["idem"]:
            if state["idem"][idem]["body"] != body: error("idempotency_error", "idempotency_key_in_use", "Keys for idempotent requests can only be used with the same parameters")
            out(state["sessions"][state["idem"][idem]["id"]])
        if MODE == "invalid": error("invalid_request_error", "parameter_invalid_integer", "bad")
        state["n"] += 1; sid = f"cs_test_fake{state['n']:04d}"
        meta = {p.split("=",1)[0][len("metadata["):-1]: p.split("=",1)[1] for p in body if p.startswith("metadata[")}
        s = {"id": sid, "object": "checkout.session", "status": "open", "livemode": live, "url": f"https://checkout.stripe.com/c/pay/{sid}", "metadata": meta, "created": int(time.time()), "payment_status": "unpaid"}
        state["sessions"][sid] = s
        if idem: state["idem"][idem] = {"body": body, "id": sid}
        save(); out(s)
    if op in ("retrieve", "expire"):
        sid = args[3]
        if sid not in state["sessions"]: error("invalid_request_error", "resource_missing", f"No such checkout.session: '{sid}'")
        if op == "expire": state["sessions"][sid]["status"] = "expired"; save()
        out(dict(state["sessions"][sid], livemode=live))
    if op == "list":
        items = sorted(state["sessions"].values(), key=lambda s: s["id"], reverse=True)
        lim = 100; after = None
        for x in args:
            if x.startswith("limit="): lim = int(x.split("=")[1])
            if x.startswith("starting_after="): after = x.split("=")[1]
        if after: items = items[[s["id"] for s in items].index(after)+1:]
        page = items[:lim]
        out({"object": "list", "data": [dict(s, livemode=live) for s in page], "has_more": len(items) > lim})
if args[:2] == ["coupons", "create"]:
    body = kv(args); state["n"] += 1
    c = {"id": f"cpn_fake{state['n']:04d}", "object": "coupon", "livemode": MODE == "livemode_true", "valid": True,
         **{p.split("=", 1)[0]: p.split("=", 1)[1] for p in body if "[" not in p}}
    state.setdefault("coupons", {})[c["id"]] = c; save(); out(c)
error("invalid_request_error", "unknown", "comando desconhecido")
