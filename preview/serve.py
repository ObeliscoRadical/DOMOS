"""
Prévia LOCAL do Domus — só para revisão, com dados fictícios. NÃO é produção e não toca em nada externo.

  • Base de dados: Mongo simulado em memória (mongomock) — nada persiste, nada é partilhado.
  • IA: "fornecedor de teste" local (devolve respostas fixas); nenhuma chave nem pedido real.
  • Stripe: simulado localmente (página «Pagar (teste)» + webhook assinado com um segredo local).
  • Front-end (build) e API servidos na MESMA origem em http://127.0.0.1:<PORT>.

Variáveis: PREVIEW_BACKEND (pasta do backend, por omissão ../backend), PREVIEW_BUILD (pasta build do
front-end), PORT (8001). Super Admin da prévia: owner@example.test / preview-owner-pass-123.
"""
import asyncio, hashlib, hmac, json, os, sys, time, uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = Path(os.environ.get("PREVIEW_BACKEND") or HERE.parent / "backend").resolve()
BUILD = Path(os.environ.get("PREVIEW_BUILD") or HERE.parent / "frontend" / "build").resolve()
PORT = int(os.environ.get("PORT", "8001"))
ORIGIN = f"http://127.0.0.1:{PORT}"
OWNER_EMAIL, OWNER_PASS = "owner@example.test", "preview-owner-pass-123"
WHSEC = "whsec_preview_local_only"

# Modo SANDBOX (opt-in): Stripe REAL em modo de teste, o resto continua fictício/isolado (Mongo em memória, IA e
# canais de saída falsos). As chaves vêm do ambiente da PESSOA que corre (nunca do chat nem do repositório).
STRIPE_MODE = os.environ.get("PREVIEW_STRIPE", "")          # "" (simulado) | "sandbox" (SDK + chaves de teste) | "cli" (Stripe CLI/OAuth)
SANDBOX = STRIPE_MODE in ("sandbox", "cli")
_CLI = {"path": os.environ.get("STRIPE_CLI_PATH", "stripe"), "acct": os.environ.get("STRIPE_SANDBOX_ACCOUNT_ID", ""), "project": os.environ.get("STRIPE_CLI_PROJECT", "")}
_SB = {}
if STRIPE_MODE == "sandbox":
    _sk, _wh = os.environ.get("STRIPE_SECRET_KEY", ""), os.environ.get("STRIPE_WEBHOOK_SECRET", "")
    if not _sk.startswith(("sk_test_", "rk_test_")):
        sys.exit("SANDBOX recusado: STRIPE_SECRET_KEY em falta ou não é de TESTE (tem de começar por sk_test_ ou rk_test_). Chaves live são sempre recusadas.")
    if not _wh.startswith("whsec_"):
        sys.exit("SANDBOX recusado: STRIPE_WEBHOOK_SECRET em falta (whsec_… do `stripe listen` ou do endpoint de teste).")
    _SB = {"STRIPE_SECRET_KEY": _sk, "STRIPE_WEBHOOK_SECRET": _wh}

for k in list(os.environ):          # nunca herdar segredos reais do ambiente
    if k.startswith(("STRIPE_", "VAPID_", "TELEGRAM_", "GOOGLE_")) or k in ("MANAGER_BOT_TOKEN", "PONTO_BOT_TOKEN", "EMERGENT_EMAIL_KEY", "EMERGENT_LLM_KEY", "MONGO_URL", "ADMIN_EMAIL", "ADMIN_PASSWORD"):
        os.environ.pop(k)
os.environ.update({
    "MONGO_URL": "mongodb://localhost:27017", "DB_NAME": "domus_preview_local",
    "JWT_SECRET": "preview-local-secret-" + uuid.uuid4().hex,
    "ADMIN_EMAIL": OWNER_EMAIL, "ADMIN_PASSWORD": OWNER_PASS,                       # backends antigos
    "BOOTSTRAP_ADMIN": "true", "BOOTSTRAP_ADMIN_EMAIL": OWNER_EMAIL, "BOOTSTRAP_ADMIN_PASSWORD": OWNER_PASS,
    "STRIPE_SECRET_KEY": "sk_test_preview_fake_never_sent", "STRIPE_WEBHOOK_SECRET": WHSEC,
    # Configuração de TESTE explícita da prévia (em produção nada disto vem por omissão):
    "STRIPE_MODE": "test", "CHECKOUT_ENABLED": "true",
    "STRIPE_PUBLISHABLE_KEY": "pk_test_preview_fake",
    "FRONTEND_URL": ORIGIN, "CORS_ORIGINS": ORIGIN, "EMERGENT_LLM_KEY": "preview-fake-key",
    # canais de saída FALSOS: ativam o código de envio, mas tudo é capturado localmente (ver OUTBOX)
    "MANAGER_BOT_TOKEN": "preview-fake-bot", "PONTO_BOT_TOKEN": "preview-fake-bot",
    "TELEGRAM_ADMIN_CHAT_ID": "0", "EMERGENT_EMAIL_KEY": "preview-fake-email-key",
    "VAPID_PRIVATE_KEY": "preview-fake", "VAPID_PUBLIC_KEY": "preview-fake-public",
    # IA real das demos: só na PRÉVIA e com fornecedor FALSO (nada é chamado ao vivo); em produção estas variáveis não existem
    "DEMO_AI_ENABLED": "true", "DEMO_AI_COST_AUTHORIZATION": "previa-local-fornecedor-falso",
    "DEMO_AI_MAX_CALLS_PER_DEMO": "30", "DEMO_AI_MAX_COST_EUR_PER_DEMO": "1.00", "DEMO_AI_GLOBAL_DAILY_CALLS": "200",
})
QA_ZERO = os.environ.get("PREVIEW_QA_ZERO") == "1"       # opt-in: percurso QA de 0 € com Stripe SIMULADO (nunca live)
if QA_ZERO:
    os.environ.update({"QA_ZERO_CHECKOUT_ENABLED": "true", "CHECKOUT_ENABLED": "false"})   # vendas públicas FECHADAS
os.environ.update(_SB)              # sandbox: só as duas variáveis do Stripe de TESTE, validadas acima
_CLI_ADAPTER = None
if STRIPE_MODE == "cli":            # QA local via Stripe CLI (sessão OAuth já existente): nada de chaves aqui
    sys.path.insert(0, str(HERE))
    from stripe_cli_adapter import CliAdapter
    _CLI_ADAPTER = CliAdapter(_CLI["path"], _CLI["acct"], project=_CLI["project"])
    _CLI_ADAPTER.verify_account()                              # recusa se o ID não for o do sandbox confirmado
    os.environ["STRIPE_WEBHOOK_SECRET"] = _CLI_ADAPTER.webhook_secret()   # segredo real do listener, só em memória
    os.environ["STRIPE_SECRET_KEY"] = "sk_test_cli_adapter_placeholder_never_used"   # o código exige «alguma» chave; o adaptador nunca a usa

import motor.motor_asyncio as _motor
from mongomock_motor import AsyncMongoMockClient
_motor.AsyncIOMotorClient = AsyncMongoMockClient
sys.path.insert(0, str(BACKEND))
os.chdir(BACKEND)
import server  # noqa: E402
import telegram_scheduler  # noqa: E402


async def _no_scheduler(*a, **k):
    return None

telegram_scheduler.run_telegram_scheduler = _no_scheduler

# ── Saídas externas: NADA sai da máquina; tudo é capturado em OUTBOX ──────────
import httpx  # noqa: E402
OUTBOX = []
_orig_request = httpx.AsyncClient.request


def _is_local(url):
    u = str(url)
    return not u.startswith(("http://", "https://")) or u.startswith(ORIGIN) or "127.0.0.1" in u or "testserver" in u


async def _guarded_request(self, method, url, *a, **k):
    if _is_local(url) or str(self.base_url).startswith(ORIGIN):
        return await _orig_request(self, method, url, *a, **k)
    body = k.get("json") if "json" in k else (str(k.get("content") or k.get("data") or ""))[:300]
    host = str(url).split("/")[2]
    kind = "telegram" if "telegram" in host else "email" if "emergent" in host else "outro"
    if len(OUTBOX) < 500:
        OUTBOX.append({"canal": kind, "metodo": method, "host": host, "url": str(url).split("?")[0][:120], "corpo": body})
    return httpx.Response(200, json={"ok": True, "result": []}, request=httpx.Request(method, str(url)))

httpx.AsyncClient.request = _guarded_request


def _fake_webpush(*a, **k):
    OUTBOX.append({"canal": "push", "metodo": "WEBPUSH", "host": str(k.get("subscription_info", {}).get("endpoint", ""))[:60],
                   "corpo": str(k.get("data"))[:300]})

import pywebpush  # noqa: E402
pywebpush.webpush = _fake_webpush

# ── IA de teste ───────────────────────────────────────────────────────────────
from emergentintegrations.llm import chat as llm_chat  # noqa: E402
CANNED = json.dumps({
    "price": 12.5, "price_min": 10, "price_max": 15, "margin": 0.6, "install_cost": 5, "unit": "unidade",
    "source": "estimativa IA de teste", "supplier": "Fornecedor Fictício", "lines": [], "items": [],
    "reply": "Resposta de teste do Contabilista IA (fornecedor fictício).",
})
AI_CALLS = {"n": 0}


async def _fake_send(self, *a, **k):
    AI_CALLS["n"] += 1
    return CANNED


async def _fake_stream(self, *a, **k):
    AI_CALLS["n"] += 1
    yield llm_chat.StreamDone(content=CANNED)

llm_chat.LlmChat.send_message = _fake_send
llm_chat.LlmChat.send_message_multimodal_response = _fake_send
llm_chat.LlmChat.stream_message = _fake_stream

# ── Stripe simulado (mesma interface que o código usa) ────────────────────────
import stripe  # noqa: E402
FAKE_SESSIONS = {}


FAKE_STATUS = {}          # sid -> open | complete | expired   (como o Stripe)
FAKE_FAIL = {"retrieve": False, "expire": False, "create": False, "list": False, "list_empty": False, "replay": False}   # falhas simuladas (estado incerto)
FAKE_SCRIPT = []          # modos para as próximas criações: lost_response | fail_before | reject | server_error | idem_conflict
FAKE_IDEM = {}            # chave de idempotência -> {body, session, error}  (o Stripe real guarda ≥ 24 h)


def _fake_create(**kw):
    key = kw.get("idempotency_key")
    body = json.dumps({k: v for k, v in kw.items() if k not in ("api_key", "idempotency_key")}, sort_keys=True, default=str)
    seen = FAKE_IDEM.get(key)
    if seen and FAKE_FAIL["replay"]:   # a repetição não obtém resposta (indeterminado)
        raise stripe.APIConnectionError("sem ligação na repetição (simulado)")
    if seen:   # mesma chave: devolve o resultado guardado; parâmetros diferentes → erro de idempotência
        if seen["body"] != body:
            raise stripe.IdempotencyError("parâmetros diferentes para a mesma chave", http_status=400)
        if seen["error"]:
            raise seen["error"]
        return seen["session"]
    if FAKE_FAIL["create"]:
        raise stripe.InvalidRequestError("recusado (simulado)", param=None, http_status=400)
    mode = FAKE_SCRIPT.pop(0) if FAKE_SCRIPT else "ok"
    if mode == "fail_before":
        raise stripe.APIConnectionError("sem ligação (simulado)")
    if mode == "reject":
        raise stripe.InvalidRequestError("recusado (simulado)", param=None, http_status=400)
    if mode == "idem_conflict":
        raise stripe.IdempotencyError("pedido em curso (simulado)", http_status=409)
    if mode == "server_error":
        err = stripe.APIError("erro interno (simulado)", http_status=500)
        FAKE_IDEM[key] = {"body": body, "session": None, "error": err}
        raise err
    sid = "cs_test_preview_" + uuid.uuid4().hex[:12]
    FAKE_SESSIONS[sid] = kw
    FAKE_STATUS[sid] = "open"
    sess = {"id": sid, "url": f"{ORIGIN}/__preview__/checkout/{sid}", "status": "open",
            "metadata": kw.get("metadata") or {}, "created": int(time.time()), "livemode": False}
    FAKE_IDEM[key] = {"body": body, "session": sess, "error": None}
    if mode == "lost_response":   # criada, mas a resposta perde-se
        raise stripe.APIConnectionError("resposta perdida (simulado)")
    return sess


def _fake_list(**kw):
    if FAKE_FAIL["list"]:
        raise stripe.APIConnectionError("sem ligação (simulado)")
    data = []
    for sid in (FAKE_SESSIONS if not FAKE_FAIL["list_empty"] else []):    # listagem vazia/incompleta não prova nada
        data.append({"id": sid, "url": f"{ORIGIN}/__preview__/checkout/{sid}", "status": FAKE_STATUS[sid],
                     "metadata": FAKE_SESSIONS[sid].get("metadata") or {}, "created": 0, "livemode": False})
    return {"data": data, "has_more": False}


def _fake_retrieve(sid, **kw):
    if FAKE_FAIL["retrieve"]:
        raise RuntimeError("falha simulada ao consultar")
    return {"id": sid, "status": FAKE_STATUS[sid], "livemode": False}


def _fake_expire(sid, **kw):
    if FAKE_FAIL["expire"]:
        raise RuntimeError("falha simulada ao expirar")
    if FAKE_STATUS[sid] != "open":
        raise RuntimeError("sessão não está aberta")
    FAKE_STATUS[sid] = "expired"
    return {"id": sid, "status": "expired", "livemode": False}

if STRIPE_MODE == "cli":
    _CLI_ADAPTER.install()
elif not SANDBOX:   # em sandbox o SDK real fala com o Stripe de TESTE
    stripe.checkout.Session.create = staticmethod(_fake_create)
    stripe.checkout.Session.retrieve = staticmethod(_fake_retrieve)
    stripe.checkout.Session.expire = staticmethod(_fake_expire)
    stripe.checkout.Session.list = staticmethod(_fake_list)

FAKE_COUPONS = {}
if QA_ZERO and not SANDBOX:      # Stripe SIMULADO com cupão 100 %: totais, desconto e cupão no formato do SDK (source.coupon)
    _plain_create, _plain_retrieve = stripe.checkout.Session.create, stripe.checkout.Session.retrieve

    def _qa_create(**kw):
        s = _plain_create(**kw)
        if kw.get("discounts"):
            s.update({"expires_at": kw.get("expires_at"), "currency": "eur", "amount_subtotal": 1590, "amount_total": 0,
                      "total_details": {"amount_discount": 1590}, "discounts": [{"coupon": kw["discounts"][0]["coupon"], "promotion_code": None}]})
        return s

    def _qa_retrieve(sid, **kw):
        if not kw.get("expand"):
            return _plain_retrieve(sid, **kw)
        kws = FAKE_SESSIONS[sid]
        cid = kws["discounts"][0]["coupon"]
        return stripe.checkout.Session.construct_from({
            "id": sid, "object": "checkout.session", "livemode": False, "status": FAKE_STATUS[sid], "payment_status": "no_payment_required",
            "currency": "eur", "amount_subtotal": 1590, "amount_total": 0, "metadata": kws["metadata"], "expires_at": kws.get("expires_at"),
            "discounts": [{"coupon": cid, "promotion_code": None}],
            "total_details": {"amount_discount": 1590, "breakdown": {"discounts": [{"amount": 1590, "discount": {
                "id": "di_preview", "object": "discount", "source": {"type": "coupon", "coupon": cid}, "start": 1}}]}}}, "sk_test_preview")

    def _coupon_retrieve(cid, **kw):
        if cid not in FAKE_COUPONS:
            raise stripe.InvalidRequestError("não existe", param=None, code="resource_missing")
        return stripe.Coupon.construct_from(FAKE_COUPONS[cid], "sk_test_preview")

    def _coupon_create(**kw):
        FAKE_COUPONS[kw["id"]] = {"id": kw["id"], "object": "coupon", "percent_off": 100.0, "duration": kw["duration"],
                                  "max_redemptions": kw["max_redemptions"], "times_redeemed": 0, "livemode": False}
        return stripe.Coupon.construct_from(FAKE_COUPONS[kw["id"]], "sk_test_preview")

    stripe.checkout.Session.create = staticmethod(_qa_create)
    stripe.checkout.Session.retrieve = staticmethod(_qa_retrieve)
    stripe.Coupon.retrieve = staticmethod(_coupon_retrieve)
    stripe.Coupon.create = staticmethod(_coupon_create)

from fastapi import Request  # noqa: E402
from fastapi.responses import HTMLResponse, JSONResponse  # noqa: E402
app = server.app


@app.get("/__sandbox__/status")
async def sandbox_status():
    """Estado seguro do modo sandbox (nunca devolve chaves): rota do webhook, eventos aceites e contadores."""
    if not SANDBOX:
        return JSONResponse({"sandbox": False, "stripe": "simulado localmente"})
    raw = server.raw_db
    return {"sandbox": True, "stripe_key_mode": "test", "transport": "stripe-cli-oauth" if STRIPE_MODE == "cli" else "sdk", "webhook_secret_configured": True,
            "webhook_url_local": f"{ORIGIN}/api/billing/webhook",
            "events_accepted": ["checkout.session.completed", "checkout.session.async_payment_succeeded", "checkout.session.expired"],
            "events_ignored_with_200": "qualquer outro tipo",
            "stripe_payments": await raw.stripe_payments.count_documents({}),
            "needs_review": await raw.stripe_payments.count_documents({"status": "needs_review"}),
            "open_checkout_locks": await raw.checkout_locks.count_documents({}),
            "companies": await raw.companies.count_documents({})}


@app.get("/__preview__/checkout/{sid}", response_class=HTMLResponse)
async def fake_checkout(sid: str):
    kw = FAKE_SESSIONS.get(sid)
    if not kw:
        return HTMLResponse("Sessão desconhecida", status_code=404)
    if FAKE_STATUS.get(sid) != "open":
        return HTMLResponse(f"<body data-testid='fake-closed'>Esta sessão de pagamento já não está aberta ({FAKE_STATUS.get(sid)}).</body>", status_code=410)
    it = kw["line_items"][0]["price_data"]
    amount = f"{it['unit_amount'] / 100:.2f}".replace(".", ",")
    if kw.get("discounts"):    # checkout de 0 €: cupão 100 %, sem cartão
        return f"""<!DOCTYPE html><html lang="pt"><meta charset="utf-8"><title>Checkout de TESTE (0 €)</title>
<body style="font-family:system-ui;max-width:460px;margin:60px auto;padding:24px;border:2px dashed #c90">
<h2>Checkout simulado (TESTE · cupão 100 %)</h2><p>Nenhuma cobrança real. Sem cartão.</p>
<p data-testid="fake-product"><b>{it['product_data']['name']}</b></p>
<p data-testid="fake-subtotal">Subtotal {amount} EUR · cupão 100 %</p>
<p data-testid="fake-amount" style="font-size:28px">0,00 EUR</p>
<button id="pay" data-testid="fake-pay" style="font-size:18px;padding:12px 24px">Concluir (0 €)</button>
<script>document.getElementById('pay').onclick=async()=>{{
 const r=await fetch('/__preview__/checkout/{sid}/pay',{{method:'POST'}});const j=await r.json();
 if(!r.ok){{document.body.insertAdjacentHTML('beforeend','<p data-testid="fake-error">'+(j.detail||'erro')+'</p>');return;}}
 location.href=j.redirect;}}</script></body></html>"""
    return f"""<!DOCTYPE html><html lang="pt"><meta charset="utf-8"><title>Checkout de TESTE</title>
<body style="font-family:system-ui;max-width:460px;margin:60px auto;padding:24px;border:2px dashed #c90">
<h2>Checkout simulado (TESTE)</h2><p>Nenhuma cobrança real. Dados fictícios.</p>
<p data-testid="fake-product"><b>{it['product_data']['name']}</b></p>
<p data-testid="fake-amount" style="font-size:28px">{amount} {it['currency'].upper()}</p>
<button id="pay" data-testid="fake-pay" style="font-size:18px;padding:12px 24px">Pagar (teste)</button>
<a id="cancel" data-testid="fake-cancel" href="{kw['cancel_url']}" style="margin-left:16px">Cancelar</a>
<script>document.getElementById('pay').onclick=async()=>{{
 const r=await fetch('/__preview__/checkout/{sid}/pay',{{method:'POST'}});const j=await r.json();
 location.href=j.redirect;}}</script></body></html>"""


@app.post("/__preview__/checkout/{sid}/pay")
async def fake_pay(sid: str, force: int = 0):
    """force=1 só para testes: marca como paga mesmo uma sessão já fechada (simula um pagamento que chegou tarde)."""
    kw = FAKE_SESSIONS.get(sid)
    if not kw:
        return JSONResponse({"detail": "desconhecida"}, status_code=404)
    if FAKE_STATUS.get(sid) != "open" and not force:
        return JSONResponse({"detail": f"sessão {FAKE_STATUS.get(sid)}"}, status_code=410)
    FAKE_STATUS[sid] = "complete"
    amount = kw["line_items"][0]["price_data"]["unit_amount"]
    ev = {"id": "evt_" + sid, "object": "event", "type": "checkout.session.completed", "livemode": False,
          "data": {"object": {"id": sid, "object": "checkout.session", "payment_status": "paid", "livemode": False,
                              "amount_total": amount, "currency": "eur", "metadata": kw["metadata"]}}}
    if kw.get("discounts"):    # sessão de 0 €: o Stripe envia no_payment_required, subtotal 1590 e total 0
        ev["data"]["object"].update({"payment_status": "no_payment_required", "amount_subtotal": 1590, "amount_total": 0,
                                     "client_reference_id": kw.get("client_reference_id")})
    payload = json.dumps(ev).encode()
    t = int(time.time())
    sig = hmac.new(WHSEC.encode(), f"{t}.".encode() + payload, hashlib.sha256).hexdigest()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as c:
        r = await c.post("/api/billing/webhook", content=payload,
                         headers={"stripe-signature": f"t={t},v1={sig}", "content-type": "application/json"})
    return {"webhook_status": r.status_code, "webhook": r.json(), "redirect": kw["success_url"]}


@app.post("/__preview__/expire/{company_id}")
async def preview_expire(company_id: str):
    """Só na prévia: simula o fim dos 30 dias."""
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    await server.raw_db.companies.update_one({"id": company_id}, {"$set": {"subscription.current_period_end": past}})
    return {"ok": True}


@app.post("/__preview__/stripe-fail")
async def stripe_fail(retrieve: bool = False, expire: bool = False, create: bool = False, list: bool = False, list_empty: bool = False, replay: bool = False):
    """Só na prévia: faz as chamadas «consultar/expirar/recusar criação/listar/repetir» do Stripe falso falhar (list_empty: listagem vazia)."""
    FAKE_FAIL.update({"retrieve": retrieve, "expire": expire, "create": create, "list": list, "list_empty": list_empty, "replay": replay})
    return FAKE_FAIL


@app.post("/__preview__/stripe-script")
async def stripe_script(mode: str):
    """Só na prévia: a PRÓXIMA criação de sessão corre mal assim: lost_response | fail_before | reject | server_error | idem_conflict."""
    if mode not in ("lost_response", "fail_before", "reject", "server_error", "idem_conflict"):
        return JSONResponse({"detail": "modo inválido"}, status_code=400)
    FAKE_SCRIPT.append(mode)
    return {"script": FAKE_SCRIPT}


@app.post("/__preview__/demo-clock")
async def preview_demo_clock(seconds: int = 0):
    """SÓ na prévia: avança o relógio das demonstrações (para ver o fim das 24 h sem esperar). 0 repõe o relógio real."""
    import demo_core
    from datetime import timedelta as _td
    demo_core.set_clock((lambda: datetime.now(timezone.utc) + _td(seconds=seconds)) if seconds else None)
    return {"offset_seconds": seconds}


@app.post("/__preview__/demo-sweep")
async def preview_demo_sweep():
    """SÓ na prévia: corre já o varrimento (o job real corre ao arrancar e de minuto a minuto)."""
    import demo_tenants
    return {"purged": await demo_tenants.sweep(server.raw_db)}


@app.post("/__preview__/restart-state")
async def restart_state():
    """Só na prévia: simula o reinício do processo (perde-se o estado em memória; a base de dados fica)."""
    import checkout_guard
    checkout_guard._INFLIGHT.clear(); checkout_guard._company_locks.clear()
    return {"ok": True}


@app.post("/__preview__/company/{company_id}/age-attempt")
async def age_attempt(company_id: str):
    """Só na prévia: «passa o tempo» (prazo local, janela de idempotência, TTL) SEM qualquer prova do Stripe — não liberta nada."""
    old = (datetime.now(timezone.utc) - timedelta(hours=48)).isoformat()
    a = await server.raw_db.checkout_attempts.update_many({"company_id": company_id}, {"$set": {"created_at": old}})
    l = await server.raw_db.checkout_locks.update_many({"company_id": company_id}, {"$set": {"created_at": old, "expires_at": old}})
    return {"attempts": a.modified_count, "locks": l.modified_count}


@app.post("/__preview__/checkout/{sid}/set-status")
async def set_status(sid: str, status: str):
    """Só na prévia: o Stripe falso passa a mostrar a sessão como open | complete | expired (ex.: paga, webhook ainda não chegou)."""
    if sid not in FAKE_STATUS or status not in ("open", "complete", "expired"):
        return JSONResponse({"detail": "inválido"}, status_code=400)
    FAKE_STATUS[sid] = status
    return {"sid": sid, "status": status}


@app.post("/__preview__/checkout/{sid}/age")
async def age_checkout(sid: str):
    """Só na prévia: faz a reserva desta sessão caducar já (simula passar o prazo de 30 min)."""
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    r = await server.raw_db.checkout_locks.update_many({"session_id": sid}, {"$set": {"expires_at": past}})
    return {"aged": r.modified_count}


@app.get("/__preview__/checkouts")
async def preview_checkouts():
    """Só na prévia: sessões de checkout criadas (plano, valor em cêntimos, empresa) — prova de quem foi cobrado e quantas vezes."""
    return [{"id": k, "plan": v["metadata"].get("plan"), "amount_cents": v["line_items"][0]["price_data"]["unit_amount"],
             "company_id": v["metadata"].get("company_id"), "status": FAKE_STATUS.get(k)} for k, v in FAKE_SESSIONS.items()]


@app.get("/__preview__/outbox")
async def preview_outbox():
    return OUTBOX


@app.get("/__preview__/ai-calls")
async def preview_ai_calls():
    return AI_CALLS


# ── Front-end estático (SPA) na mesma origem ──────────────────────────────────
from fastapi.staticfiles import StaticFiles  # noqa: E402
from starlette.exceptions import HTTPException as SHTTP  # noqa: E402


import re  # noqa: E402
from starlette.responses import HTMLResponse as _HTML  # noqa: E402

# Sem scripts/fontes/imagens de terceiros na prévia (analytics, editor remoto, Google Fonts):
STRICT_CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
              "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; media-src 'self' blob: data:; "
              "frame-src 'self' blob:; worker-src 'self' blob:; object-src 'none'")


def _clean_index(html: str) -> str:
    html = re.sub(r'<script[^>]*src="https://[^"]*"[^>]*></script>', "", html)
    html = re.sub(r"<script>(?:(?!</script>).)*posthog(?:(?!</script>).)*</script>", "", html, flags=re.S | re.I)
    html = re.sub(r'<link[^>]*(?:fonts\.googleapis|fonts\.gstatic)[^>]*>', "", html)
    return html


class SPA(StaticFiles):
    async def get_response(self, path, scope):
        try:
            resp = await super().get_response(path, scope)
            if path in ("", ".", "index.html") and resp.status_code == 200:
                return _HTML(_clean_index(Path(BUILD, "index.html").read_text()), headers={"Content-Security-Policy": STRICT_CSP})
            return resp
        except SHTTP as e:
            if e.status_code == 404:
                return _HTML(_clean_index(Path(BUILD, "index.html").read_text()), headers={"Content-Security-Policy": STRICT_CSP})
            raise

if not BUILD.exists():
    sys.exit(f"Falta o build do front-end em {BUILD}. Corre preview/run.sh.")
app.mount("/", SPA(directory=str(BUILD), html=True), name="spa")


class StripCSP:
    """A API envia um CSP próprio de JSON; nas páginas da prévia (mesma origem) troca-se por um CSP estrito sem terceiros."""
    def __init__(self, a): self.a = a

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"].startswith("/api"):
            return await self.a(scope, receive, send)

        async def snd(m):
            if m["type"] == "http.response.start":
                hs = [(k, v) for k, v in m["headers"] if k.lower() != b"content-security-policy"]
                if any(k.lower() == b"content-type" and b"text/html" in v for k, v in hs):
                    hs.append((b"content-security-policy", STRICT_CSP.encode()))   # páginas: CSP estrito, sem terceiros
                m["headers"] = hs
            await send(m)
        await self.a(scope, receive, snd)

if __name__ == "__main__":
    import uvicorn
    print(f"\n  Prévia Domus (TESTE, dados fictícios) → {ORIGIN}\n  Super Admin: {OWNER_EMAIL} / {OWNER_PASS}\n")
    if SANDBOX:
        print(f"  MODO SANDBOX ({'Stripe CLI/OAuth' if STRIPE_MODE == 'cli' else 'SDK com chaves de teste'}): Stripe REAL em modo de teste (nunca live).\n  Webhook local: {ORIGIN}/api/billing/webhook   Estado: {ORIGIN}/__sandbox__/status\n")
    uvicorn.run(StripCSP(app), host="127.0.0.1", port=PORT, log_level="warning")
