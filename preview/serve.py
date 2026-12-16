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

for k in list(os.environ):          # nunca herdar segredos reais do ambiente
    if k.startswith("STRIPE_") or k in ("EMERGENT_LLM_KEY", "MONGO_URL", "ADMIN_EMAIL", "ADMIN_PASSWORD"):
        os.environ.pop(k)
os.environ.update({
    "MONGO_URL": "mongodb://localhost:27017", "DB_NAME": "domus_preview_local",
    "JWT_SECRET": "preview-local-secret-" + uuid.uuid4().hex,
    "ADMIN_EMAIL": OWNER_EMAIL, "ADMIN_PASSWORD": OWNER_PASS,                       # backends antigos
    "BOOTSTRAP_ADMIN": "true", "BOOTSTRAP_ADMIN_EMAIL": OWNER_EMAIL, "BOOTSTRAP_ADMIN_PASSWORD": OWNER_PASS,
    "STRIPE_SECRET_KEY": "sk_test_preview_fake_never_sent", "STRIPE_WEBHOOK_SECRET": WHSEC,
    "STRIPE_PUBLISHABLE_KEY": "pk_test_preview_fake",
    "FRONTEND_URL": ORIGIN, "CORS_ORIGINS": ORIGIN, "EMERGENT_LLM_KEY": "preview-fake-key",
})

import motor.motor_asyncio as _motor
from mongomock_motor import AsyncMongoMockClient
_motor.AsyncIOMotorClient = AsyncMongoMockClient
sys.path.insert(0, str(BACKEND))
os.chdir(BACKEND)
import server  # noqa: E402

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


def _fake_create(**kw):
    sid = "cs_test_preview_" + uuid.uuid4().hex[:12]
    FAKE_SESSIONS[sid] = kw
    return {"id": sid, "url": f"{ORIGIN}/__preview__/checkout/{sid}"}

stripe.checkout.Session.create = staticmethod(_fake_create)

from fastapi import Request  # noqa: E402
from fastapi.responses import HTMLResponse, JSONResponse  # noqa: E402
import httpx  # noqa: E402

app = server.app


@app.get("/__preview__/checkout/{sid}", response_class=HTMLResponse)
async def fake_checkout(sid: str):
    kw = FAKE_SESSIONS.get(sid)
    if not kw:
        return HTMLResponse("Sessão desconhecida", status_code=404)
    it = kw["line_items"][0]["price_data"]
    amount = f"{it['unit_amount'] / 100:.2f}".replace(".", ",")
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
async def fake_pay(sid: str):
    kw = FAKE_SESSIONS.get(sid)
    if not kw:
        return JSONResponse({"detail": "desconhecida"}, status_code=404)
    amount = kw["line_items"][0]["price_data"]["unit_amount"]
    ev = {"id": "evt_" + sid, "object": "event", "type": "checkout.session.completed",
          "data": {"object": {"id": sid, "object": "checkout.session", "payment_status": "paid",
                              "amount_total": amount, "currency": "eur", "metadata": kw["metadata"]}}}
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


@app.get("/__preview__/ai-calls")
async def preview_ai_calls():
    return AI_CALLS


# ── Front-end estático (SPA) na mesma origem ──────────────────────────────────
from fastapi.staticfiles import StaticFiles  # noqa: E402
from starlette.exceptions import HTTPException as SHTTP  # noqa: E402


class SPA(StaticFiles):
    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except SHTTP as e:
            if e.status_code == 404:
                return await super().get_response("index.html", scope)
            raise

if not BUILD.exists():
    sys.exit(f"Falta o build do front-end em {BUILD}. Corre preview/run.sh.")
app.mount("/", SPA(directory=str(BUILD), html=True), name="spa")


class StripCSP:
    """A API envia um CSP restritivo; na prévia (mesma origem) retira-se só nas páginas, não em /api."""
    def __init__(self, a): self.a = a

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"].startswith(("/api", "/__preview__")):
            return await self.a(scope, receive, send)

        async def snd(m):
            if m["type"] == "http.response.start":
                m["headers"] = [(k, v) for k, v in m["headers"] if k.lower() != b"content-security-policy"]
            await send(m)
        await self.a(scope, receive, snd)

if __name__ == "__main__":
    import uvicorn
    print(f"\n  Prévia Domus (TESTE, dados fictícios) → {ORIGIN}\n  Super Admin: {OWNER_EMAIL} / {OWNER_PASS}\n")
    uvicorn.run(StripCSP(app), host="127.0.0.1", port=PORT, log_level="warning")
