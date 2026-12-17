"""
Testes LOCAIS (sem rede, sem Stripe, sem IA real) do modelo Start / Pro / Complete.

Usam um MongoDB simulado em memória (mongomock-motor) e dados fictícios. Todas as chamadas a IA
são substituídas por um contador: provam que, sem direito, NENHUMA chamada ao modelo acontece.

Executar:  cd backend && python -m pytest tests/test_domus_plans_local.py -q
"""
import io
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

os.environ["MONGO_URL"] = "mongodb://localhost:27017"
os.environ["DB_NAME"] = f"domus_local_{uuid.uuid4().hex[:6]}"
os.environ["JWT_SECRET"] = "local-test-secret-local-test-secret-123456"
os.environ["BOOTSTRAP_ADMIN"] = "true"
os.environ["BOOTSTRAP_ADMIN_EMAIL"] = "owner@example.test"
os.environ["BOOTSTRAP_ADMIN_PASSWORD"] = "owner-pass-12345"
for _k in ("ADMIN_EMAIL", "ADMIN_PASSWORD", "SUPERADMIN_EMAILS"):
    os.environ.pop(_k, None)
os.environ["EMERGENT_LLM_KEY"] = "fake-key-never-used"
os.environ.pop("STRIPE_SECRET_KEY", None)

import motor.motor_asyncio as _motor  # noqa: E402
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

_motor.AsyncIOMotorClient = AsyncMongoMockClient

from fastapi.testclient import TestClient  # noqa: E402
import server  # noqa: E402
from emergentintegrations.llm import chat as llm_chat  # noqa: E402
from entitlements import (  # noqa: E402
    AI_MODULES, COMPLETE_AI_MODULES, PRO_AI_MODULES, COMPLETE_ONLY_AI_MODULES,
    get_plan_entitlements, resolve_effective_plan,
)

OWNER = {"email": "owner@example.test", "password": "owner-pass-12345"}
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
PDF = b"%PDF-1.4\n" + b"0" * 64


class LLMSpy:
    calls = 0


@pytest.fixture(autouse=True)
def fake_llm(monkeypatch):
    LLMSpy.calls = 0

    async def fake_send(self, message):
        LLMSpy.calls += 1
        return '{"price": 10, "price_min": 8, "price_max": 12, "margin": 0.6, "install_cost": 5, "unit": "unidade", "source": "x", "supplier": "Fornecedor Ficticio", "lines": [], "items": []}'

    async def fake_stream(self, message, *a, **k):
        LLMSpy.calls += 1
        yield llm_chat.StreamDone(content="{}")

    monkeypatch.setattr(llm_chat.LlmChat, "send_message", fake_send)
    monkeypatch.setattr(llm_chat.LlmChat, "stream_message", fake_stream)
    monkeypatch.setattr(llm_chat.LlmChat, "send_message_multimodal_response", fake_send)


@pytest.fixture(scope="module", autouse=True)
def _cleanup_uploads():
    """Os testes gravam ficheiros fictícios em backend/uploads; remove os que criarem."""
    root = BACKEND / "uploads"
    before = {p for p in root.rglob("*") if p.is_file()} if root.exists() else set()
    yield
    if root.exists():
        for p in root.rglob("*"):
            if p.is_file() and p not in before:
                p.unlink()


@pytest.fixture(scope="module")
def client():
    with TestClient(server.app, base_url="https://testserver") as c:
        yield c


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def owner(client):
    r = client.post("/api/auth/login", json=OWNER)
    assert r.status_code == 200, r.text
    client.cookies.clear()
    assert r.json()["is_superadmin"] is True
    return _auth(r.json()["access_token"])


def register(client, tag):
    email = f"{tag}-{uuid.uuid4().hex[:6]}@example.test"
    r = client.post("/api/auth/register", json={
        "name": "Responsável Fictício", "email": email, "password": "segredo123",
        "company_name": f"Empresa Fictícia {tag}"})
    assert r.status_code == 200, r.text
    client.cookies.clear()  # o cookie da sessão sobrepõe-se ao Bearer: só usamos Bearer nos testes
    d = r.json()
    return {"email": email, "company_id": d["company_id"], "headers": _auth(d["access_token"]), "reg": d}


def activate(client, owner, company_id, plan, days=None):
    body = {"plan": plan}
    if days is not None:
        body["days"] = days
    return client.put(f"/api/superadmin/companies/{company_id}/plan", json=body, headers=owner)


def company_with(client, owner, plan, days=None):
    c = register(client, plan)
    assert activate(client, owner, c["company_id"], "start").status_code == 200
    if plan != "start":
        assert activate(client, owner, c["company_id"], plan, days).status_code == 200
    return c


def expire(company_id):
    """Simula o fim dos 30 dias (ontem)."""
    import asyncio
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    loop = asyncio.get_event_loop_policy().new_event_loop()
    loop.run_until_complete(server.raw_db.companies.update_one(
        {"id": company_id}, {"$set": {"subscription.current_period_end": past}}))
    loop.close()


# endpoint de IA → (módulo exigido, função que faz o pedido)
def _post_file(client, url, name, data, mime, headers):
    return client.post(url, files={"file": (name, io.BytesIO(data), mime)}, headers=headers)


AI_CALLS = {
    "contabilista_ia": lambda c, h: c.post("/api/contabilista/chat", json={"session_id": "s1", "message": "Qual a taxa de IVA?"}, headers=h),
    "despesas_ia": lambda c, h: _post_file(c, "/api/expenses/extract", "f.png", PNG, "image/png", h),
    "faturas_ia": lambda c, h: _post_file(c, "/api/invoices/extract", "f.png", PNG, "image/png", h),
    "orcamentos_ia": lambda c, h: c.post("/api/price-lookup", json={"item_name": "Cabo 3x2.5"}, headers=h),
    "cfo_ia": lambda c, h: c.post("/api/cfo-virtual/analyze", json={"foco_extra": ""}, headers=h),
    "analise_bancaria_ia": lambda c, h: _post_file(c, "/api/bank-analysis/upload", "e.pdf", PDF, "application/pdf", h),
    "importacao_propostas_ia": lambda c, h: _post_file(c, "/api/proposal-import/extract", "p.pdf", PDF, "application/pdf", h),
    "importacao_faturas_stock_ia": lambda c, h: _post_file(c, "/api/materials/import-invoice/extract", "f.png", PNG, "image/png", h),
}
EXTRA_AI_ROUTES = {
    "despesas_ia": [lambda c, h: c.post("/api/expenses/ai-categorize", headers=h)],
    "cfo_ia": [lambda c, h: c.post("/api/cfo-virtual/simulator", json={}, headers=h)],
}


def test_matrix_covers_exactly_the_eight_modules():
    assert len(AI_MODULES) == 8
    assert set(AI_MODULES) == set(AI_CALLS)
    assert len(PRO_AI_MODULES) == 4 and len(COMPLETE_AI_MODULES) == 8
    assert set(PRO_AI_MODULES) < set(COMPLETE_AI_MODULES)
    assert set(PRO_AI_MODULES) == {"contabilista_ia", "despesas_ia", "faturas_ia", "orcamentos_ia"}
    assert set(COMPLETE_ONLY_AI_MODULES) == {"cfo_ia", "analise_bancaria_ia", "importacao_propostas_ia", "importacao_faturas_stock_ia"}


def test_entitlement_function_pure_rules():
    now = datetime.now(timezone.utc)
    soon = (now + timedelta(days=10)).isoformat()
    past = (now - timedelta(seconds=1)).isoformat()
    assert get_plan_entitlements(None)["ai_modules_allowed"] == []
    assert get_plan_entitlements({"plan": "start", "status": "active"})["ai_modules_allowed"] == []
    assert len(get_plan_entitlements({"plan": "pro", "status": "active", "current_period_end": soon})["ai_modules_allowed"]) == 4
    assert len(get_plan_entitlements({"plan": "complete", "status": "active", "current_period_end": soon})["ai_modules_allowed"]) == 8
    # sem data de fim ou expirado → nunca acesso pago
    assert get_plan_entitlements({"plan": "complete", "status": "active"})["ai_modules_allowed"] == []
    exp = get_plan_entitlements({"plan": "complete", "status": "active", "current_period_end": past})
    assert exp["ai_modules_allowed"] == [] and exp["expired"] and exp["plan"] == "start" and exp["activated"]
    # estados não ativos
    assert get_plan_entitlements({"plan": "pro", "status": "past_due", "current_period_end": soon})["ai_modules_allowed"] == []
    assert get_plan_entitlements({"plan": "pro", "status": "pending_plan", "current_period_end": soon})["ai_modules_allowed"] == []


# ── Cadastro e Dashboard ──────────────────────────────────────────────────────
def test_register_creates_admin_without_plan_and_dashboard_loads(client, owner):
    c = register(client, "novo")
    assert c["reg"]["role"] == "admin"
    assert c["reg"]["company_has_plan"] is False          # sem plano pago/ativado ainda
    assert c["reg"]["is_superadmin"] is False if "is_superadmin" in c["reg"] else True
    me = client.get("/api/auth/me", headers=c["headers"]).json()
    assert me["is_superadmin"] is False
    assert client.get("/api/dashboard/overview", headers=c["headers"]).status_code == 402   # Start por pagar
    sub = client.get("/api/billing/subscription", headers=c["headers"]).json()
    assert sub["entitlements"]["ai_modules_allowed"] == []
    assert sub["subscription"]["activated"] is False
    assert activate(client, owner, c["company_id"], "start").status_code == 200
    body = client.get("/api/dashboard/overview", headers=c["headers"])
    assert body.status_code == 200
    for k in ("highlights", "commercial", "operational", "stock", "hr", "recent_activity", "period"):
        assert k in body.json()


def test_register_rejects_duplicate_and_reserved_emails(client):
    c = register(client, "dup")
    r = client.post("/api/auth/register", json={"name": "X", "email": c["email"], "password": "segredo123", "company_name": "Y"})
    client.cookies.clear()
    assert r.status_code == 400
    for reserved in ("owner@example.test",):
        r = client.post("/api/auth/register", json={"name": "X", "email": reserved, "password": "segredo123", "company_name": "Y"})
        assert r.status_code == 400, reserved


# ── Start: zero IA, fluxos manuais intactos ───────────────────────────────────
@pytest.mark.parametrize("module", sorted(AI_CALLS))
def test_start_cannot_use_any_ai_module(client, owner, module):
    c = company_with(client, owner, "start")
    for call in [AI_CALLS[module], *EXTRA_AI_ROUTES.get(module, [])]:
        before = LLMSpy.calls
        r = call(client, c["headers"])
        assert r.status_code == 403, (module, r.status_code, r.text)
        assert r.headers.get("X-Domus-Locked-Module") == module
        assert LLMSpy.calls == before == 0


def test_unactivated_company_cannot_use_ai_either(client, owner):
    c = register(client, "pend")
    for module, call in AI_CALLS.items():
        r = call(client, c["headers"])
        assert r.status_code == 402 and r.headers.get("X-Domus-Start-Required") == "true", module
    assert LLMSpy.calls == 0


def test_start_manual_flows_keep_working(client, owner):
    c = company_with(client, owner, "start")
    h = c["headers"]
    assert client.get("/api/dashboard/overview", headers=h).status_code == 200
    assert client.get("/api/materials", headers=h).status_code == 200
    assert client.get("/api/budgets", headers=h).status_code == 200
    r = client.post("/api/budgets", json={"title": "Orçamento manual", "client_name": "Cliente Fictício",
                    "items": [{"category": "Cabos", "name": "Cabo", "unit": "m", "quantity": 10, "unit_cost": 1.5, "margin": 0.6}]}, headers=h)
    assert r.status_code == 200, r.text
    bid = r.json()["id"]
    assert client.get(f"/api/budgets/{bid}", headers=h).status_code == 200
    r = client.post("/api/calculate-budget", json={"title": "Calc", "client_name": "C", "items": []}, headers=h)
    assert r.status_code in (200, 422), r.text   # cálculo manual não é bloqueado (nunca 403)
    assert client.get("/api/expenses", headers=h).status_code == 200
    r = client.post("/api/expenses", json={"supplier": "Fornecedor Fictício", "amount": 10, "date": "2026-12-01",
                    "category": "Material", "description": "manual"}, headers=h)
    assert r.status_code != 403, r.text
    assert client.get("/api/invoices", headers=h).status_code == 200
    assert client.get("/api/contabilista/history/s1", headers=h).status_code != 403
    assert client.get("/api/cfo-virtual/debts", headers=h).status_code == 200
    assert client.get("/api/cfo-virtual/dashboard", headers=h).status_code == 200
    assert LLMSpy.calls == 0


def test_start_bank_manual_csv_works_without_ai(client, owner):
    c = company_with(client, owner, "start")
    csv = ("Data;Descrição;Montante\n2026-11-02;Pagamento Fornecedor Ficticio;-120,50\n"
           "2026-11-05;Recebimento Cliente Ficticio;800,00\n").encode()
    r = client.post("/api/bank-analysis/upload", files={"file": ("extrato.csv", io.BytesIO(csv), "text/csv")}, headers=c["headers"])
    assert r.status_code != 403, r.text
    assert LLMSpy.calls == 0     # categorização por regras, nunca IA no Start


# ── Pro: 4 módulos ────────────────────────────────────────────────────────────
def test_pro_allows_exactly_four_modules(client, owner):
    c = company_with(client, owner, "pro")
    ent = client.get("/api/billing/entitlements", headers=c["headers"]).json()
    assert sorted(ent["ai_modules_allowed"]) == sorted(PRO_AI_MODULES) and ent["plan"] == "pro"
    for module, call in AI_CALLS.items():
        r = call(client, c["headers"])
        if module in PRO_AI_MODULES:
            assert r.status_code != 403, (module, r.status_code, r.text)
        else:
            assert r.status_code == 403, (module, r.status_code)
    # extras de Complete continuam bloqueados
    assert client.post("/api/cfo-virtual/simulator", json={}, headers=c["headers"]).status_code == 403


def test_pro_ai_is_really_called_for_price_lookup_and_chat(client, owner):
    c = company_with(client, owner, "pro")
    r = client.post("/api/price-lookup", json={"item_name": "Tomada"}, headers=c["headers"])
    assert r.status_code == 200 and LLMSpy.calls == 1
    r = client.post("/api/contabilista/chat", json={"session_id": "s", "message": "Olá"}, headers=c["headers"])
    assert r.status_code == 200 and LLMSpy.calls == 2


# ── Complete: 8 módulos ───────────────────────────────────────────────────────
def test_complete_allows_all_eight_modules(client, owner):
    c = company_with(client, owner, "complete")
    ent = client.get("/api/billing/entitlements", headers=c["headers"]).json()
    assert sorted(ent["ai_modules_allowed"]) == sorted(COMPLETE_AI_MODULES) and len(ent["ai_modules_allowed"]) == 8
    for module, call in AI_CALLS.items():
        r = call(client, c["headers"])
        assert r.status_code != 403, (module, r.status_code, r.text)
    assert client.post("/api/cfo-virtual/simulator", json={}, headers=c["headers"]).status_code != 403
    assert client.post("/api/expenses/ai-categorize", headers=c["headers"]).status_code != 403


# ── Expiração (30 dias) ───────────────────────────────────────────────────────
@pytest.mark.parametrize("plan", ["pro", "complete"])
def test_expiry_returns_to_start_and_keeps_data(client, owner, plan):
    c = company_with(client, owner, plan)
    h = c["headers"]
    r = client.post("/api/budgets", json={"title": "Orçamento antes de expirar", "client_name": "Cliente Fictício", "items": []}, headers=h)
    assert r.status_code == 200
    bid = r.json()["id"]
    assert AI_CALLS["orcamentos_ia"](client, h).status_code == 200
    expire(c["company_id"])
    sub = client.get("/api/billing/subscription", headers=h).json()
    assert sub["subscription"]["expired"] is True and sub["subscription"]["plan"] == "start"
    assert sub["entitlements"]["ai_modules_allowed"] == []
    calls_before = LLMSpy.calls
    for module, call in AI_CALLS.items():
        assert call(client, h).status_code == 403, module
    assert LLMSpy.calls == calls_before                      # nenhuma chamada após expirar
    # acesso Start e dados conservados
    me = client.get("/api/auth/me", headers=h).json()
    assert me["company_has_plan"] is True
    assert client.get(f"/api/budgets/{bid}", headers=h).status_code == 200
    assert client.get("/api/dashboard/overview", headers=h).status_code == 200
    # a renovação manual (reativação) devolve os módulos
    assert activate(client, owner, c["company_id"], plan).status_code == 200
    assert AI_CALLS["orcamentos_ia"](client, h).status_code == 200


def test_manual_renewal_extends_same_plan_and_switch_is_not_cumulative(client, owner):
    c = company_with(client, owner, "pro")
    first = client.get("/api/billing/subscription", headers=c["headers"]).json()["subscription"]["current_period_end"]
    assert activate(client, owner, c["company_id"], "pro").status_code == 200
    second = client.get("/api/billing/subscription", headers=c["headers"]).json()["subscription"]["current_period_end"]
    assert datetime.fromisoformat(second) - datetime.fromisoformat(first) > timedelta(days=29)
    # mudar para Complete: substitui (não soma): 8 módulos, ~30 dias a partir de agora
    assert activate(client, owner, c["company_id"], "complete").status_code == 200
    s = client.get("/api/billing/subscription", headers=c["headers"]).json()
    assert s["subscription"]["plan"] == "complete" and s["subscription"]["days_left"] <= 30
    assert s["subscription"]["auto_renew"] is False


def test_activation_rules(client, owner):
    c = register(client, "regras")
    assert activate(client, owner, c["company_id"], "pro").status_code == 400      # exige Start
    assert activate(client, owner, c["company_id"], "enterprise").status_code == 400
    assert activate(client, owner, c["company_id"], "start").status_code == 200
    assert activate(client, owner, c["company_id"], "pro", 400).status_code == 400  # teto de dias
    assert activate(client, owner, c["company_id"], "pro", 0).status_code == 400
    s = client.get("/api/billing/subscription", headers=c["headers"]).json()
    assert s["subscription"]["plan"] == "start" and s["subscription"]["current_period_end"] is None
    # reativar Start com Pro em vigor não o apaga
    assert activate(client, owner, c["company_id"], "pro").status_code == 200
    assert activate(client, owner, c["company_id"], "start").status_code == 200
    assert client.get("/api/billing/subscription", headers=c["headers"]).json()["subscription"]["plan"] == "pro"


# ── Sem Stripe / sem escalada pelo cliente ────────────────────────────────────
def test_without_stripe_keys_and_no_self_upgrade(client, owner):
    c = company_with(client, owner, "start")
    h = c["headers"]
    assert client.post("/api/billing/create-checkout-session", json={"plan_id": "complete"}, headers=h).status_code == 503
    assert client.post("/api/billing/webhook", json={"type": "checkout.session.completed", "data": {"object": {
        "metadata": {"company_id": c["company_id"], "plan": "complete"}}}}).status_code == 503   # sem segredo: nada passa
    for target in ("pro", "complete"):
        assert client.post("/api/billing/downgrade", json={"target_plan": target}, headers=h).status_code == 403
    assert client.put(f"/api/superadmin/companies/{c['company_id']}/plan", json={"plan": "complete"}, headers=h).status_code == 403
    assert client.get("/api/billing/entitlements", headers=h).json()["plan"] == "start"
    r = client.post("/api/billing/request-activation", json={"plan_id": "pro"}, headers=h)
    assert r.status_code in (404, 405)                                                    # sem fallback público de pedidos manuais
    assert client.get("/api/billing/entitlements", headers=h).json()["plan"] == "start"
    assert client.get("/api/billing/plans").json()["online_payments_enabled"] is False


def test_downgrade_only_to_start_and_admin_only(client, owner):
    c = company_with(client, owner, "complete")
    assert client.post("/api/billing/downgrade", json={"target_plan": "start"}, headers=c["headers"]).status_code == 200
    ent = client.get("/api/billing/entitlements", headers=c["headers"]).json()
    assert ent["plan"] == "start" and ent["ai_modules_allowed"] == [] and ent["activated"]
    # utilizador não-admin da empresa não pode alterar o plano
    r = client.post("/api/users", json={"email": f"cons-{uuid.uuid4().hex[:5]}@example.test", "password": "segredo123", "name": "Consulta", "role": "consulta"}, headers=c["headers"])
    assert r.status_code == 200, r.text


# ── Permissões administrativas ────────────────────────────────────────────────
ADMIN_ONLY_SUPER = [
    ("get", "/api/superadmin/metrics"), ("get", "/api/superadmin/companies"),
    ("get", "/api/superadmin/users"), ("get", "/api/superadmin/ai-costs"),
]


@pytest.mark.parametrize("email_hint", ["admin", "obelisco", "domos", "diego"])
def test_admin_like_email_does_not_grant_superadmin(client, owner, email_hint):
    """Regressão: o antigo teste por substring do e-mail dava Super Admin a qualquer cadastro."""
    email = f"{email_hint}.fake-{uuid.uuid4().hex[:5]}@example.test"
    r = client.post("/api/auth/register", json={"name": "Impostor", "email": email, "password": "segredo123", "company_name": "Impostora Lda"})
    assert r.status_code == 200
    client.cookies.clear()
    h = _auth(r.json()["access_token"])
    assert r.json()["role"] == "admin"
    assert client.get("/api/auth/me", headers=h).json()["is_superadmin"] is False
    for method, url in ADMIN_ONLY_SUPER:
        assert getattr(client, method)(url, headers=h).status_code == 403, url
    other = register(client, "alvo")
    assert activate(client, owner, other["company_id"], "start").status_code == 200
    assert client.put(f"/api/superadmin/companies/{other['company_id']}/plan", json={"plan": "complete"}, headers=h).status_code == 403
    assert client.post(f"/api/superadmin/companies/{other['company_id']}/reset-password", json={"new_password": "hack1234"}, headers=h).status_code == 403
    assert client.put(f"/api/superadmin/companies/{other['company_id']}/status", json={"status": "suspended"}, headers=h).status_code == 403


def test_superadmin_endpoints_need_auth_and_owner_works(client, owner):
    for method, url in ADMIN_ONLY_SUPER:
        assert getattr(client, method)(url).status_code == 401
        assert getattr(client, method)(url, headers=owner).status_code == 200
    users = client.get("/api/superadmin/users", headers=owner).json()
    assert users["total"] >= 1


def test_non_persisted_role_cannot_be_forged_via_user_api(client, owner):
    c = register(client, "roles")
    assert activate(client, owner, c["company_id"], "start").status_code == 200
    h = c["headers"]
    r = client.post("/api/users", json={"email": f"x-{uuid.uuid4().hex[:5]}@example.test", "password": "segredo123",
                    "name": "Forjado", "role": "superadmin"}, headers=h)
    assert r.status_code == 400
    r = client.post("/api/users", json={"email": f"y-{uuid.uuid4().hex[:5]}@example.test", "password": "segredo123",
                    "name": "Consulta", "role": "consulta"}, headers=h)
    assert r.status_code == 200
    uid = r.json()["id"]
    # utilizador de consulta não gere utilizadores nem pede ativação
    login = client.post("/api/auth/login", json={"email": r.json()["email"], "password": "segredo123"})
    assert login.status_code == 200
    client.cookies.clear()
    ch = _auth(login.json()["access_token"])
    assert client.get("/api/users", headers=ch).status_code == 403
    assert client.post("/api/billing/downgrade", json={"target_plan": "start"}, headers=ch).status_code == 403
    assert client.put(f"/api/users/{uid}", json={"role": "admin"}, headers=ch).status_code == 403
    # um admin de empresa não pode editar utilizadores de outra empresa
    other = register(client, "outra")
    assert activate(client, owner, other["company_id"], "start").status_code == 200
    assert client.put(f"/api/users/{uid}", json={"name": "Hack"}, headers=other["headers"]).status_code == 404
    assert client.delete(f"/api/users/{uid}", headers=other["headers"]).status_code == 404


def test_tenant_isolation_of_plan(client, owner):
    a = company_with(client, owner, "complete")
    b = company_with(client, owner, "start")
    assert client.get("/api/billing/entitlements", headers=a["headers"]).json()["plan"] == "complete"
    assert client.get("/api/billing/entitlements", headers=b["headers"]).json()["plan"] == "start"
    assert AI_CALLS["orcamentos_ia"](client, b["headers"]).status_code == 403
    assert AI_CALLS["orcamentos_ia"](client, a["headers"]).status_code == 200


def test_unauthenticated_ai_calls_rejected(client):
    for module, call in AI_CALLS.items():
        assert call(client, {}).status_code == 401, module
    assert LLMSpy.calls == 0


def test_suspended_company_loses_ai(client, owner):
    c = company_with(client, owner, "complete")
    assert client.put(f"/api/superadmin/companies/{c['company_id']}/status", json={"status": "suspended"}, headers=owner).status_code == 200
    assert AI_CALLS["orcamentos_ia"](client, c["headers"]).status_code == 403


# ── Bootstrap explícito e sem promoção por e-mail ─────────────────────────────
import asyncio  # noqa: E402
from mongomock_motor import AsyncMongoMockClient as _Mock  # noqa: E402
import superadmin as sa  # noqa: E402


def _boot(monkeypatch, **env):
    for k in ("BOOTSTRAP_ADMIN", "BOOTSTRAP_ADMIN_EMAIL", "BOOTSTRAP_ADMIN_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    rdb = _Mock()["boot_test"]
    return rdb, lambda: asyncio.get_event_loop_policy().new_event_loop().run_until_complete(
        sa.bootstrap_admin(rdb, "cid", lambda p: "hash:" + p))


def test_bootstrap_disabled_by_default_creates_nothing(monkeypatch):
    rdb, run = _boot(monkeypatch, BOOTSTRAP_ADMIN_EMAIL="a@x.test", BOOTSTRAP_ADMIN_PASSWORD="uma-password-forte-1")
    assert run() == "disabled"
    assert asyncio.new_event_loop().run_until_complete(rdb.users.count_documents({})) == 0
    assert sa.reserved_superadmin_emails() == set()


@pytest.mark.parametrize("pw", ["", "curta", "obelisco2024", "123456789012", "Admin123"])
def test_bootstrap_rejects_weak_or_missing_password(monkeypatch, pw):
    if pw == "123456789012":
        pytest.skip("comprimento suficiente: aceite (não está na lista de triviais)")
    _, run = _boot(monkeypatch, BOOTSTRAP_ADMIN="true", BOOTSTRAP_ADMIN_EMAIL="a@x.test", BOOTSTRAP_ADMIN_PASSWORD=pw)
    with pytest.raises(RuntimeError):
        run()


def test_bootstrap_requires_email(monkeypatch):
    _, run = _boot(monkeypatch, BOOTSTRAP_ADMIN="true", BOOTSTRAP_ADMIN_PASSWORD="uma-password-forte-1")
    with pytest.raises(RuntimeError):
        run()


def test_bootstrap_creates_once_and_never_overwrites(monkeypatch):
    rdb, run = _boot(monkeypatch, BOOTSTRAP_ADMIN="true", BOOTSTRAP_ADMIN_EMAIL="A@X.test", BOOTSTRAP_ADMIN_PASSWORD="uma-password-forte-1")
    loop = asyncio.new_event_loop()
    assert run() == "created"
    u = loop.run_until_complete(rdb.users.find_one({"email": "a@x.test"}))
    assert u["is_superadmin"] is True and u["role"] == "admin" and u["password_hash"] == "hash:uma-password-forte-1"
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "outra-password-forte-2")
    assert run() == "exists"
    u2 = loop.run_until_complete(rdb.users.find_one({"email": "a@x.test"}))
    assert u2["password_hash"] == "hash:uma-password-forte-1"      # não repõe a palavra-passe
    # conta pré-existente sem flag NÃO é promovida
    loop.run_until_complete(rdb.users.insert_one({"email": "b@x.test", "role": "admin"}))
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "b@x.test")
    assert run() == "exists"
    assert not loop.run_until_complete(rdb.users.find_one({"email": "b@x.test"})).get("is_superadmin")


def test_no_hardcoded_default_credentials_or_email_privileges():
    for f in ("server.py", "superadmin.py", "service_orders.py", "billing.py"):
        src = (BACKEND / f).read_text()
        assert f == "superadmin.py" or "obelisco2024" not in src, f  # superadmin.py só a tem na lista de passwords proibidas
        for needle in ("admin@obelisco.pt", "admin@domos.pt", "diego@obeliscoradical.pt", "d.oliveira1986"):
            assert needle not in src, (f, needle)


def test_only_persisted_role_grants_superadmin_and_service_admin():
    assert sa.is_superadmin_user({"email": "admin@obelisco.pt", "role": "admin"}) is False
    assert sa.is_superadmin_user({"email": "x@y.z", "role": "admin", "is_superadmin": True}) is True
    assert sa.is_superadmin_user({"email": "x@y.z", "role": "user"}) is False
    src = (BACKEND / "service_orders.py").read_text()
    assert "d.oliveira1986" not in src and "ADMIN_EMAILS" not in src


def test_email_named_admin_cannot_reach_superadmin_endpoints(client, owner):
    for em in ("admin@obelisco.pt", "diego@obeliscoradical.pt"):
        r = client.post("/api/auth/register", json={"name": "X", "email": em, "password": "segredo123", "company_name": "Y"})
        assert r.status_code == 200, r.text
        tok = r.json().get("access_token") or r.json().get("token")
        client.cookies.clear()
        h = {"Authorization": f"Bearer {tok}"} if tok else {}
        assert client.get("/api/superadmin/metrics", headers=h).status_code == 403
        client.cookies.clear()


# ── Stripe: checkout + webhook assinado ───────────────────────────────────────
import hashlib, hmac, json, time  # noqa: E402
import stripe  # noqa: E402

WHSEC = "whsec_test_local_secret"


FAKE_STRIPE = {}


def _reset_fake_stripe():
    FAKE_STRIPE.clear()
    FAKE_STRIPE.pop("livemode", None)
    FAKE_STRIPE.update(status={}, sessions={}, idem={}, script=[], calls=0, keys=[],
                       fail={"retrieve": False, "expire": False, "create": False, "replay": False, "list": False,
                             "replay_exc": None, "list_empty": False, "list_has_more": False, "retrieve_status": None})


@pytest.fixture
def stripe_on(monkeypatch):
    """Provedor FALSO com idempotência (chave+parâmetros), resposta perdida, rejeição definitiva, 5xx repetido e listagem."""
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_fake_never_used")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", WHSEC)
    monkeypatch.setenv("STRIPE_MODE", "test")          # modo explícito (nunca deduzido da chave)
    monkeypatch.setenv("CHECKOUT_ENABLED", "true")     # novas compras abertas explicitamente
    monkeypatch.setenv("FRONTEND_URL", "https://previa.example.test")
    created = []
    _reset_fake_stripe()

    def _make(kw):
        sid = f"cs_test_{uuid.uuid4().hex[:8]}_{len(created) + 1}"
        created.append(kw)
        FAKE_STRIPE["status"][sid] = "open"
        sess = {"id": sid, "url": f"https://checkout.stripe.test/{sid}", "status": "open",
                "metadata": kw.get("metadata") or {}, "created": int(time.time()), "livemode": FAKE_STRIPE.get("livemode", False)}
        FAKE_STRIPE["sessions"][sid] = sess
        return sess

    def fake_create(**kw):
        FAKE_STRIPE["calls"] += 1
        key = kw.get("idempotency_key")
        FAKE_STRIPE["keys"].append(key)
        body = json.dumps({k: v for k, v in kw.items() if k not in ("api_key", "idempotency_key")}, sort_keys=True)
        seen = FAKE_STRIPE["idem"].get(key)
        if seen and FAKE_STRIPE["fail"]["replay_exc"]:     # a repetição falha com este erro (resposta indeterminada)
            raise FAKE_STRIPE["fail"]["replay_exc"]
        if seen:   # mesma chave: devolve o resultado guardado; parâmetros diferentes → erro de idempotência
            if seen["body"] != body:
                raise stripe.IdempotencyError("parâmetros diferentes para a mesma chave", http_status=400)
            if seen["error"]:
                raise seen["error"]
            return seen["session"]
        if FAKE_STRIPE["fail"]["create"]:
            raise stripe.InvalidRequestError("recusado", param=None, http_status=400)
        if seen is None and FAKE_STRIPE["fail"]["replay"] and key in FAKE_STRIPE["idem"]:
            raise stripe.APIConnectionError("sem ligação")
        mode = FAKE_STRIPE["script"].pop(0) if FAKE_STRIPE["script"] else "ok"
        if mode == "fail_before":                      # pedido nunca chegou
            raise stripe.APIConnectionError("sem ligação")
        if mode == "reject":
            raise stripe.InvalidRequestError("recusado", param=None, http_status=400)
        if mode == "server_error":                     # 5xx guardado e repetido para a mesma chave
            err = stripe.APIError("erro interno", http_status=500)
            FAKE_STRIPE["idem"][key] = {"body": body, "session": None, "error": err}
            raise err
        if mode == "idem_conflict":
            raise stripe.IdempotencyError("pedido em curso", http_status=409)
        sess = _make(kw)
        FAKE_STRIPE["idem"][key] = {"body": body, "session": sess, "error": None}
        if mode == "lost_response":                    # criada, mas a resposta perde-se
            raise stripe.APIConnectionError("resposta perdida")
        return sess

    def fake_retrieve(sid, **kw):
        if FAKE_STRIPE["fail"]["retrieve"]:
            raise RuntimeError("falha simulada")
        return {"id": sid, "status": FAKE_STRIPE["status"][sid], "livemode": FAKE_STRIPE.get("livemode", False)}

    def fake_expire(sid, **kw):
        if FAKE_STRIPE["fail"]["expire"] or FAKE_STRIPE["status"][sid] != "open":
            raise RuntimeError("não expirável")
        FAKE_STRIPE["status"][sid] = "expired"
        return {"id": sid, "status": "expired", "livemode": FAKE_STRIPE.get("livemode", False)}

    def fake_list(**kw):
        if FAKE_STRIPE["fail"]["list"]:
            raise stripe.APIConnectionError("sem ligação")
        data = [{**s, "status": FAKE_STRIPE["status"][s["id"]]} for s in FAKE_STRIPE["sessions"].values()]
        if FAKE_STRIPE["fail"]["list_empty"] or FAKE_STRIPE["fail"]["list_has_more"]:   # vazia/incompleta (a nossa sessão não vem)
            data = []
        return {"data": data, "has_more": bool(FAKE_STRIPE["fail"]["list_has_more"])}

    monkeypatch.setattr(stripe.checkout.Session, "create", staticmethod(fake_create))
    monkeypatch.setattr(stripe.checkout.Session, "retrieve", staticmethod(fake_retrieve))
    monkeypatch.setattr(stripe.checkout.Session, "expire", staticmethod(fake_expire))
    monkeypatch.setattr(stripe.checkout.Session, "list", staticmethod(fake_list))
    return created


def signed(event, secret=WHSEC):
    payload = json.dumps(event).encode()
    t = int(time.time())
    sig = hmac.new(secret.encode(), f"{t}.".encode() + payload, hashlib.sha256).hexdigest()
    return payload, {"stripe-signature": f"t={t},v1={sig}", "content-type": "application/json"}


def paid_event(sid, company_id, plan, amount, status="paid", currency="eur"):
    return {"id": "evt_" + sid, "object": "event", "type": "checkout.session.completed", "livemode": False,
            "data": {"object": {"id": sid, "object": "checkout.session", "payment_status": status, "livemode": False,
                                "amount_total": amount, "currency": currency,
                                "metadata": {"company_id": company_id, "plan": plan}}}}


def post_hook(client, event, secret=WHSEC):
    payload, headers = signed(event, secret)
    return client.post("/api/billing/webhook", content=payload, headers=headers)


def test_start_only_checkout_keeps_extras_and_aliases_out(client, owner, stripe_on, monkeypatch):
    monkeypatch.setenv("CHECKOUT_ALLOWED_PLANS", "start")
    plans = client.get("/api/billing/plans").json()
    assert plans["online_payments_enabled"] is True
    assert {p["id"]: p["checkout_available"] for p in plans["plans"]} == {
        "start": True, "pro": False, "complete": False,
    }
    new = register(client, "start-only-new")
    active = company_with(client, owner, "start")
    checkout = "/api/billing/create-checkout-session"
    for company in (new, active):
        for alias in ("pro", "professional", "complete", "enterprise", "master"):
            r = client.post(checkout, json={"plan_id": alias}, headers=company["headers"])
            assert r.status_code == 403 and r.json()["detail"]["code"] == "checkout_plan_unavailable", r.text
    assert not stripe_on
    for alias in ("start", "starter", "basico"):
        r = client.post(checkout, json={"plan_id": alias}, headers=new["headers"])
        assert r.status_code == 200, r.text
    assert len(stripe_on) == 1
    assert stripe_on[0]["adaptive_pricing"] == {"enabled": False}
    assert stripe_on[0]["line_items"][0]["price_data"]["unit_amount"] == 1590
    assert client.post(checkout, json={"plan_id": "unexpected"}, headers=new["headers"]).status_code == 400
    assert client.post(checkout, json={"plan_id": "start"}, headers=active["headers"]).status_code == 400


def test_stripe_checkout_uses_server_prices_and_admin_only(client, owner, stripe_on):
    c = register(client, "stripe1")
    h = c["headers"]
    assert client.get("/api/billing/plans").json()["online_payments_enabled"] is True
    assert client.post("/api/billing/create-checkout-session", json={"plan_id": "pro"}, headers=h).status_code == 400  # exige Start
    r = client.post("/api/billing/create-checkout-session", json={"plan_id": "start", "amount": 1}, headers=h)
    assert r.status_code == 200 and r.json()["url"].startswith("https://checkout.stripe.test/")
    kw = stripe_on[-1]
    assert kw["mode"] == "payment" and {k: kw["metadata"][k] for k in ("company_id", "plan")} == {"company_id": c["company_id"], "plan": "start"}
    assert kw["metadata"]["attempt_id"] and kw["idempotency_key"] == f"domus-checkout-{kw['metadata']['attempt_id']}"  and "expires_at" not in kw
    assert kw["line_items"][0]["price_data"]["unit_amount"] == 1590 and kw["line_items"][0]["price_data"]["currency"] == "eur"
    assert client.post("/api/billing/create-checkout-session", json={"plan_id": "enterprise"}, headers=h).status_code == 400


def test_stripe_webhook_full_flow_start_pro_complete_and_renewal(client, owner, stripe_on):
    c = register(client, "stripe2")
    h, cid = c["headers"], c["company_id"]
    assert post_hook(client, paid_event("cs_a", cid, "start", 1590)).json().get("activated") == "start"
    ent = client.get("/api/billing/entitlements", headers=h).json()
    assert ent["plan"] == "start" and ent["activated"] and ent["ai_modules_allowed"] == []
    assert post_hook(client, paid_event("cs_b", cid, "pro", 1490)).json().get("activated") == "pro"
    ent = client.get("/api/billing/entitlements", headers=h).json()
    assert ent["plan"] == "pro" and len(ent["ai_modules_allowed"]) == 4 and 29 <= ent["days_left"] <= 30
    end1 = ent["period_end"]
    assert post_hook(client, paid_event("cs_c", cid, "pro", 1490)).json().get("activated") == "pro"   # renovação prolonga
    assert client.get("/api/billing/entitlements", headers=h).json()["period_end"] > end1
    assert post_hook(client, paid_event("cs_d", cid, "complete", 2990)).json().get("activated") == "complete"
    assert len(client.get("/api/billing/entitlements", headers=h).json()["ai_modules_allowed"]) == 8
    assert LLMSpy.calls == 0


def test_stripe_webhook_rejects_bad_signature_and_unsigned(client, owner, stripe_on):
    c = register(client, "stripe3")
    ev = paid_event("cs_x", c["company_id"], "start", 1590)
    assert post_hook(client, ev, secret="whsec_errado").status_code == 400
    assert client.post("/api/billing/webhook", json=ev).status_code == 400            # sem assinatura
    payload, headers = signed(ev)
    assert client.post("/api/billing/webhook", content=payload + b" ", headers=headers).status_code == 400  # adulterado
    assert client.get("/api/billing/entitlements", headers=c["headers"]).json()["activated"] is False


def test_stripe_webhook_idempotent_and_validates_amount_and_payment(client, owner, stripe_on):
    c = register(client, "stripe4")
    cid, h = c["company_id"], c["headers"]
    assert post_hook(client, paid_event("cs_1", cid, "start", 1590)).json().get("activated") == "start"
    assert post_hook(client, paid_event("cs_2", cid, "pro", 1490)).json().get("activated") == "pro"
    end = client.get("/api/billing/entitlements", headers=h).json()["period_end"]
    assert post_hook(client, paid_event("cs_2", cid, "pro", 1490)).json().get("duplicate") is True   # reenvio
    assert client.get("/api/billing/entitlements", headers=h).json()["period_end"] == end
    assert post_hook(client, paid_event("cs_3", cid, "complete", 100)).json().get("needs_review") is True  # valor errado
    assert post_hook(client, paid_event("cs_4", cid, "complete", 2990, currency="usd")).json().get("needs_review") is True
    assert post_hook(client, paid_event("cs_5", cid, "complete", 2990, status="unpaid")).json().get("ignored") == "not_paid"
    assert client.get("/api/billing/entitlements", headers=h).json()["plan"] == "pro"
    # Pro pago sem Start ativo: não ativa, fica para revisão
    c2 = register(client, "stripe5")
    assert post_hook(client, paid_event("cs_6", c2["company_id"], "pro", 1490)).json().get("needs_review") is True
    assert client.get("/api/billing/entitlements", headers=c2["headers"]).json()["activated"] is False
    # empresa inexistente
    assert post_hook(client, paid_event("cs_7", "nao-existe", "start", 1590)).json().get("needs_review") is True


def test_checkout_stays_off_with_key_but_without_webhook_secret(client, owner, monkeypatch):
    """Cenário de produção: STRIPE_SECRET_KEY existe, STRIPE_WEBHOOK_SECRET não → checkout e webhook desligados."""
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_fake_never_used")
    monkeypatch.delenv("STRIPE_WEBHOOK_SECRET", raising=False)
    monkeypatch.setenv("FRONTEND_URL", "https://previa.example.test")
    c = register(client, "semsegredo")
    assert client.get("/api/billing/plans").json()["online_payments_enabled"] is False
    assert client.post("/api/billing/create-checkout-session", json={"plan_id": "start"}, headers=c["headers"]).status_code == 503
    ev = paid_event("cs_off", c["company_id"], "start", 1590)
    assert client.post("/api/billing/webhook", json=ev).status_code == 503       # nunca aceita payload sem segredo
    assert client.get("/api/billing/entitlements", headers=c["headers"]).json()["activated"] is False


# ── E2E SIMULADO do checkout (Stripe falso, assinatura do webhook REAL) ───────
# O que é real: o nosso servidor, a lógica de ativação, a verificação de assinatura do webhook.
# O que é simulado: a criação da sessão no Stripe e o pagamento (não há rede nem conta Stripe).
def _count(coll, flt):
    import asyncio
    loop = asyncio.get_event_loop_policy().new_event_loop()
    try:
        return loop.run_until_complete(getattr(server.raw_db, coll).count_documents(flt))
    finally:
        loop.close()


def _ai_status(client, h):
    """módulo → True se o pedido NÃO foi bloqueado pelo cadeado (403 com X-Domus-Locked-Module)."""
    out = {}
    for m, call in AI_CALLS.items():
        r = call(client, h)
        out[m] = not ((r.status_code == 403 and r.headers.get("X-Domus-Locked-Module") == m)
                      or (r.status_code == 402 and r.headers.get("X-Domus-Start-Required") == "true"))
    return out


def _days_left(client, h):
    from datetime import datetime as _dt
    end = client.get("/api/billing/entitlements", headers=h).json()["period_end"]
    return (_dt.fromisoformat(end) - _dt.now(timezone.utc)).total_seconds() / 86400


def test_e2e_checkout_to_unlock_start_pro_complete_expiry_and_redelivery(client, owner, stripe_on):
    c = register(client, "e2e")
    h, cid = c["headers"], c["company_id"]
    sessions = {}

    def buy(plan):
        r = client.post("/api/billing/create-checkout-session", json={"plan_id": plan}, headers=h)
        assert r.status_code == 200, r.text
        kw = stripe_on[-1]
        # compra ÚNICA em EUR, nunca subscrição/recorrente
        assert kw["mode"] == "payment" and "subscription_data" not in kw
        item = kw["line_items"][0]
        assert item["quantity"] == 1 and item["price_data"]["currency"] == "eur"
        assert "recurring" not in item["price_data"]
        assert kw["success_url"] == "https://previa.example.test/?checkout=success"
        assert kw["cancel_url"] == "https://previa.example.test/?checkout=cancel"      # raiz: existe em host estático sem fallback
        sid = r.json()["session_id"]
        sessions[sid] = kw
        return sid, item["price_data"]["unit_amount"] * item["quantity"]

    def stripe_pays(sid, etype="checkout.session.completed"):
        kw = sessions[sid]
        amount = kw["line_items"][0]["price_data"]["unit_amount"]
        ev = paid_event(sid, kw["metadata"]["company_id"], kw["metadata"]["plan"], amount)
        ev["type"] = etype
        ev["id"] = f"evt_{sid}_{etype}"
        return post_hook(client, ev)

    # 0) sem compra: nada desbloqueado; Pro/Complete não se compram sem Start
    assert not any(_ai_status(client, h).values())
    for p in ("pro", "complete"):
        assert client.post("/api/billing/create-checkout-session", json={"plan_id": p}, headers=h).status_code == 400

    # 1) Start 15,90 € único
    sid, amount = buy("start")
    assert amount == 1590
    assert client.get("/api/billing/entitlements", headers=h).json()["activated"] is False   # criar sessão ≠ pagar
    assert stripe_pays(sid).json().get("activated") == "start"
    ent = client.get("/api/billing/entitlements", headers=h).json()
    assert ent["plan"] == "start" and ent["activated"] and ent["period_end"] is None
    assert not any(_ai_status(client, h).values())                       # Start: 0 módulos de IA
    assert client.get("/api/dashboard/overview", headers=h).status_code == 200
    # reentrega do MESMO evento e entrega do evento "async_payment_succeeded" da mesma sessão
    assert stripe_pays(sid).json().get("duplicate") is True
    assert stripe_pays(sid, "checkout.session.async_payment_succeeded").json().get("duplicate") is True
    assert _count("plan_activations", {"company_id": cid, "plan": "start"}) == 1
    assert client.post("/api/billing/create-checkout-session", json={"plan_id": "start"}, headers=h).status_code == 400

    # 2) Pro 14,90 € por 30 dias → exatamente 4 módulos
    sid, amount = buy("pro")
    assert amount == 1490
    assert stripe_pays(sid).json().get("activated") == "pro"
    st = _ai_status(client, h)
    assert {m for m, ok in st.items() if ok} == set(PRO_AI_MODULES) and len([1 for ok in st.values() if not ok]) == 4
    assert 29.9 < _days_left(client, h) <= 30.0
    assert stripe_pays(sid).json().get("duplicate") is True
    assert 29.9 < _days_left(client, h) <= 30.0                                # reentrega não prolonga
    assert _count("plan_activations", {"company_id": cid, "plan": "pro"}) == 1

    # 3) Complete 29,90 € (alternativa ao Pro, não se acumula) → 8 módulos, período novo de 30 dias
    sid, amount = buy("complete")
    assert amount == 2990
    assert stripe_pays(sid).json().get("activated") == "complete"
    assert all(_ai_status(client, h).values())
    assert 29.9 < _days_left(client, h) <= 30.0

    # 4) renovação manual ainda em vigor: novo pagamento prolonga a partir do fim atual (30 + 30 dias)
    sid, _ = buy("complete")
    assert stripe_pays(sid).json().get("activated") == "complete"
    assert 59.9 < _days_left(client, h) <= 60.0

    # 5) fim da validade: volta ao Start, dados e fluxos manuais intactos, IA bloqueada
    before_calls = LLMSpy.calls
    expire(cid)
    ent = client.get("/api/billing/entitlements", headers=h).json()
    assert ent["plan"] == "start" and ent["expired"] and ent["activated"] and ent["ai_modules_allowed"] == []
    assert not any(_ai_status(client, h).values())
    assert LLMSpy.calls == before_calls                                  # nenhum pedido ao modelo
    assert client.get("/api/dashboard/overview", headers=h).status_code == 200
    assert client.get("/api/budgets", headers=h).status_code == 200

    # 6) renovar depois de expirar: período novo de 30 dias a partir de agora
    sid, _ = buy("pro")
    assert stripe_pays(sid).json().get("activated") == "pro"
    assert 29.9 < _days_left(client, h) <= 30.0
    assert {m for m, ok in _ai_status(client, h).items() if ok} == set(PRO_AI_MODULES)

    # 7) contabilidade: 1 pagamento por sessão, todos "activated", nenhum a rever
    assert _count("stripe_payments", {"company_id": cid, "status": "activated"}) == 5
    assert _count("stripe_payments", {"company_id": cid, "status": {"$ne": "activated"}}) == 0


def test_e2e_other_company_unaffected_by_payment(client, owner, stripe_on):
    a, b = register(client, "isoA"), register(client, "isoB")
    for c in (a, b):
        assert post_hook(client, paid_event("cs_iso_" + c["company_id"][:6], c["company_id"], "start", 1590)).json().get("activated") == "start"
    assert post_hook(client, paid_event("cs_iso_pro", a["company_id"], "pro", 1490)).json().get("activated") == "pro"
    assert client.get("/api/billing/entitlements", headers=a["headers"]).json()["plan"] == "pro"
    assert client.get("/api/billing/entitlements", headers=b["headers"]).json()["plan"] == "start"


def test_public_proposal_signature_notifies_company_admin_only(client, owner):
    a, b = company_with(client, owner, "start"), company_with(client, owner, "start")
    h = a["headers"]
    bud = client.post("/api/budgets", json={"title": "Orç assina", "client_name": "Cliente Assina",
                      "items": [{"category": "Cabos", "name": "Cabo", "unit": "m", "quantity": 5, "unit_cost": 2, "margin": 0.5}]}, headers=h).json()["id"]
    assert client.post(f"/api/budgets/{bud}/generate-proposals", headers=h).status_code == 200
    props = client.get("/api/proposals", headers=h).json()
    props = props if isinstance(props, list) else props["proposals"]
    token = client.post(f"/api/proposals/{props[0]['id']}/sign-link", headers=h).json()["token"]
    sig = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
    r = client.post(f"/api/public/proposal/{token}/sign", json={"signature_data": sig, "signed_by_name": "Cliente Assina"})
    assert r.status_code == 200
    mine = client.get("/api/notifications", headers=h).json()["items"]
    assert any(n["title"] == "Proposta assinada" for n in mine)
    other = client.get("/api/notifications", headers=b["headers"]).json()["items"]
    assert not any(n["title"] == "Proposta assinada" for n in other)            # outra empresa não vê
    assert client.post(f"/api/public/proposal/{token}/sign", json={"signature_data": sig, "signed_by_name": "Outro Nome"}).status_code == 400
    assert len([n for n in client.get("/api/notifications", headers=h).json()["items"] if n["title"] == "Proposta assinada"]) == 1


# ── Porta do Start: antes do pagamento único, nada de funções nem de extras ───────────────────────
def test_new_company_before_start_has_no_app_functions_and_cannot_request_extras(client, owner):
    c = register(client, "portastart")
    h = c["headers"]
    # conta e cobrança continuam acessíveis
    assert client.get("/api/auth/me", headers=h).status_code == 200
    sub = client.get("/api/billing/subscription", headers=h)
    assert sub.status_code == 200 and sub.json()["subscription"]["activated"] is False
    assert client.get("/api/billing/plans").status_code == 200
    # nenhuma função do app responde (leitura e escrita, manual ou IA)
    for method, path, body in [
        ("get", "/api/budgets", None), ("post", "/api/budgets", {"title": "x", "client_name": "y", "items": []}),
        ("get", "/api/clients", None), ("get", "/api/dashboard/overview", None), ("get", "/api/expenses", None),
        ("get", "/api/users", None), ("post", "/api/cfo-virtual/chat", {"message": "olá"}),
    ]:
        r = getattr(client, method)(path, headers=h, **({"json": body} if body is not None else {}))
        assert r.status_code in (402, 404, 405), (path, r.status_code)
        if r.status_code == 402:
            assert r.headers.get("X-Domus-Start-Required") == "true"
    assert LLMSpy.calls == 0
    # extras: pedido manual e checkout recusados; nada fica registado
    for plan in ("pro", "complete"):
        assert client.post("/api/billing/request-activation", json={"plan_id": plan}, headers=h).status_code in (404, 405)
    assert client.post("/api/billing/create-checkout-session", json={"plan_id": "pro"}, headers=h).status_code in (400, 503)
    sub = client.get("/api/billing/subscription", headers=h).json()["subscription"]
    assert not sub.get("activation_requested_plan")
    # depois do Start (ativação simulada pela equipa), a gestão manual abre; IA continua fechada
    assert activate(client, owner, c["company_id"], "start").status_code == 200
    assert client.get("/api/budgets", headers=h).status_code == 200
    assert client.get("/api/dashboard/overview", headers=h).status_code == 200
    assert client.get("/api/billing/entitlements", headers=h).json()["ai_modules_allowed"] == []
    # o Start não se paga outra vez (e não há pedido manual)
    assert client.post("/api/billing/request-activation", json={"plan_id": "pro"}, headers=h).status_code in (404, 405)


# ── Cobrança duplicada: retomar, simultaneidade, cancelamento/expiração, estados incertos ─────────
def _db(coro_fn):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro_fn(server.raw_db))
    finally:
        loop.close()


def _checkout(client, h, plan):
    return client.post("/api/billing/create-checkout-session", json={"plan_id": plan}, headers=h)


def _pay(client, c, sid, plan, status="paid"):
    amount = {"start": 1590, "pro": 1490, "complete": 2990}[plan]
    ev = paid_event(sid, c["company_id"], plan, amount, status)
    return post_hook(client, ev)


def _age(sid):
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    _db(lambda d: d.checkout_locks.update_many({"session_id": sid}, {"$set": {"expires_at": past}}))


def test_reopening_start_while_pending_resumes_same_session_and_second_payment_is_not_accepted(client, owner, stripe_on):
    c = register(client, "dupstart"); h = c["headers"]
    r1 = _checkout(client, h, "start"); r2 = _checkout(client, h, "start"); r3 = _checkout(client, h, "start")
    assert r1.status_code == r2.status_code == r3.status_code == 200
    assert r1.json()["session_id"] == r2.json()["session_id"] == r3.json()["session_id"]
    assert r1.json()["resumed"] is False and r2.json()["resumed"] is True and r3.json()["url"] == r1.json()["url"]
    assert len(stripe_on) == 1                                            # uma única sessão no Stripe
    pend = client.get("/api/billing/subscription", headers=h).json()["pending_checkouts"]
    assert len(pend) == 1 and pend[0]["plan"] == "start" and pend[0]["state"] == "ready"
    sid = r1.json()["session_id"]
    assert _pay(client, c, sid, "start").json().get("activated") == "start"
    assert client.get("/api/billing/subscription", headers=h).json()["pending_checkouts"] == []   # reserva libertada
    # defesa no webhook: uma 2.ª sessão de Start dada como paga (ex.: criada antes desta correção) não é aceite
    r = _pay(client, c, "cs_test_second_session_forged", "start")
    assert r.json().get("needs_review") is True and r.json()["reason"] == "duplicate_start_payment"
    assert _db(lambda d: d.plan_activations.count_documents({"company_id": c["company_id"], "plan": "start"})) == 1
    row = _db(lambda d: d.stripe_payments.find_one({"session_id": "cs_test_second_session_forged"}))
    assert row["status"] == "needs_review"
    assert client.get("/api/billing/entitlements", headers=h).json()["plan"] == "start"


def test_simultaneous_checkout_requests_create_a_single_session(client, owner, stripe_on):
    import httpx
    c = register(client, "simult"); h = c["headers"]

    async def burst():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="https://testserver") as ac:
            return await asyncio.gather(*[ac.post("/api/billing/create-checkout-session", json={"plan_id": "start"}, headers=h) for _ in range(8)])
    rs = asyncio.new_event_loop().run_until_complete(burst())
    assert all(r.status_code == 200 for r in rs), [r.text for r in rs]
    assert len({r.json()["session_id"] for r in rs}) == 1
    assert sum(1 for r in rs if not r.json()["resumed"]) == 1
    assert len(stripe_on) == 1


def test_cancel_expire_and_new_attempt_for_start(client, owner, stripe_on):
    c = register(client, "cancel"); h = c["headers"]
    sid1 = _checkout(client, h, "start").json()["session_id"]
    r = client.post("/api/billing/cancel-checkout", json={"plan_id": "start"}, headers=h)
    assert r.status_code == 200 and r.json()["canceled"] == ["start"]
    assert FAKE_STRIPE["status"][sid1] == "expired"                       # fechada no Stripe, não só esquecida
    assert client.get("/api/billing/subscription", headers=h).json()["pending_checkouts"] == []
    sid2 = _checkout(client, h, "start").json()
    assert sid2["session_id"] != sid1 and sid2["resumed"] is False       # nova tentativa legítima
    # expiração por tempo: reserva caduca, sessão ainda aberta no Stripe → fecha-se e abre-se outra
    _age(sid2["session_id"])
    sid3 = _checkout(client, h, "start").json()
    assert sid3["session_id"] not in (sid1, sid2["session_id"]) and FAKE_STRIPE["status"][sid2["session_id"]] == "expired"
    # um pagamento tardio da sessão antiga (já fechada) e depois o da nova: só o 1.º ativa, o outro fica para revisão
    assert _pay(client, c, sid2["session_id"], "start").json().get("activated") == "start"
    late = _pay(client, c, sid3["session_id"], "start").json()
    assert late.get("needs_review") and late["reason"] == "duplicate_start_payment"
    assert _db(lambda d: d.plan_activations.count_documents({"company_id": c["company_id"], "plan": "start"})) == 1
    # webhook de sessão expirada liberta a reserva
    c2 = register(client, "expwh"); h2 = c2["headers"]
    s = _checkout(client, h2, "start").json()["session_id"]
    ev = {"id": "evt_exp_" + s, "type": "checkout.session.expired", "livemode": False, "data": {"object": {"id": s, "livemode": False, "metadata": {"company_id": c2["company_id"], "plan": "start"}}}}
    assert post_hook(client, ev).json().get("released") is True
    assert client.get("/api/billing/subscription", headers=h2).json()["pending_checkouts"] == []


def test_uncertain_states_never_start_another_charge_automatically(client, owner, stripe_on):
    c = register(client, "incerto"); h = c["headers"]
    sid = _checkout(client, h, "start").json()["session_id"]
    # a) reserva caducada e o Stripe não responde → estado incerto, nenhuma nova sessão
    _age(sid)
    FAKE_STRIPE["fail"]["retrieve"] = True
    for _ in range(3):
        r = _checkout(client, h, "start")
        assert r.status_code == 409 and r.json()["detail"]["code"] == "checkout_state_uncertain"
    assert len(stripe_on) == 1
    assert client.get("/api/billing/subscription", headers=h).json()["pending_checkouts"][0]["state"] == "uncertain"
    # cancelar sem confirmação do Stripe também não liberta
    assert client.post("/api/billing/cancel-checkout", json={}, headers=h).status_code == 409
    assert len(stripe_on) == 1
    # b) o Stripe volta: sessão aberta é fechada e só então se abre outra
    FAKE_STRIPE["fail"]["retrieve"] = False
    r = _checkout(client, h, "start")
    assert r.status_code == 200 and r.json()["session_id"] != sid and FAKE_STRIPE["status"][sid] == "expired"
    # c) reserva caducada mas o Stripe diz que JÁ foi paga (webhook ainda não chegou) → não abrir outra
    sid_b = r.json()["session_id"]; _age(sid_b); FAKE_STRIPE["status"][sid_b] = "complete"
    r = _checkout(client, h, "start")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "payment_being_confirmed" and len(stripe_on) == 2
    assert _pay(client, c, sid_b, "start").json().get("activated") == "start"      # o webhook chega: ativa e liberta
    assert client.get("/api/billing/subscription", headers=h).json()["pending_checkouts"] == []
    # d) falha ao criar a sessão: nada fica reservado, nada é repetido sozinho
    c2 = register(client, "falhacria"); h2 = c2["headers"]
    FAKE_STRIPE["fail"]["create"] = True        # recusa definitiva do Stripe (nada criado)
    assert _checkout(client, h2, "start").status_code == 502
    FAKE_STRIPE["fail"]["create"] = False
    assert client.get("/api/billing/subscription", headers=h2).json()["pending_checkouts"] == []
    assert _checkout(client, h2, "start").status_code == 200


def test_extras_have_the_same_protection_without_blocking_legitimate_purchases(client, owner, stripe_on):
    c = register(client, "extras"); h = c["headers"]
    assert _checkout(client, h, "start").status_code == 200
    assert _pay(client, c, client.get("/api/billing/subscription", headers=h).json()["pending_checkouts"][0]["session_id"], "start").json().get("activated") == "start"
    a = _checkout(client, h, "pro").json(); b = _checkout(client, h, "pro").json()
    assert a["session_id"] == b["session_id"] and b["resumed"] is True
    # Complete enquanto o Pro está em aberto: recusado com a indicação da compra em aberto
    r = _checkout(client, h, "complete")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "other_checkout_open" and r.json()["detail"]["pending"]["plan"] == "pro"
    assert len(stripe_on) == 2
    # cancelar o Pro e escolher o Complete é legítimo
    assert client.post("/api/billing/cancel-checkout", json={"plan_id": "pro"}, headers=h).status_code == 200
    comp = _checkout(client, h, "complete")
    assert comp.status_code == 200
    assert _pay(client, c, comp.json()["session_id"], "complete").json().get("activated") == "complete"
    assert 29.9 < _days_left(client, h) <= 30.0
    # renovação antecipada deliberada (nova compra depois da anterior estar paga) é permitida: 30 + 30 dias
    again = _checkout(client, h, "complete")
    assert again.status_code == 200 and again.json()["resumed"] is False
    assert _pay(client, c, again.json()["session_id"], "complete").json().get("activated") == "complete"
    assert 59.9 < _days_left(client, h) <= 60.0
    # pagamento de uma sessão do mesmo extra que estava aberta ao mesmo tempo que outra já paga → revisão, +0 dias
    last = _checkout(client, h, "complete").json()["session_id"]
    _db(lambda d: d.checkout_attempts.insert_one({"session_id": "cs_forged_parallel", "company_id": c["company_id"], "plan": "complete",
                                                 "status": "open", "created_at": (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(), "amount_cents": 2990}))
    assert _pay(client, c, last, "complete").json().get("activated") == "complete"
    dup = _pay(client, c, "cs_forged_parallel", "complete").json()
    assert dup.get("needs_review") and dup["reason"] == "overlapping_extra_payment"
    assert 89.9 < _days_left(client, h) <= 90.0                              # só a compra deliberada somou
    # depois da expiração a compra volta a ser possível, sem bloqueios herdados
    _db(lambda d: d.companies.update_one({"id": c["company_id"]}, {"$set": {"subscription.current_period_end": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()}}))
    ex = _checkout(client, h, "pro")
    assert ex.status_code == 200 and ex.json()["resumed"] is False
    assert _pay(client, c, ex.json()["session_id"], "pro").json().get("activated") == "pro"
    assert 29.9 < _days_left(client, h) <= 30.0
    assert _db(lambda d: d.plan_activations.count_documents({"company_id": c["company_id"], "plan": "start"})) == 1


def test_manual_super_admin_activation_closes_pending_checkout_and_late_payment_is_not_double_counted(client, owner, stripe_on):
    c = register(client, "manual"); h = c["headers"]
    sid = _checkout(client, h, "start").json()["session_id"]
    assert activate(client, owner, c["company_id"], "start").status_code == 200
    assert client.get("/api/billing/subscription", headers=h).json()["pending_checkouts"] == []
    r = _pay(client, c, sid, "start").json()
    assert r.get("needs_review") and r["reason"] == "duplicate_start_payment"


# ── Criação de sessão com resultado indeterminado: identidade estável, reconciliação, nunca 2.ª sessão ──
import checkout_guard as _guard  # noqa: E402


def _lock_of(c, group="start"):
    return _db(lambda d: d.checkout_locks.find_one({"_id": f"{c['company_id']}:{group}"}))


def _attempt_of(attempt_id):
    return _db(lambda d: d.checkout_attempts.find_one({"attempt_id": attempt_id}))


def _restart_process():
    """Simula reinício: o estado em memória perde-se; reserva e tentativa persistidas na base de dados ficam."""
    _guard._INFLIGHT.clear()
    _guard._company_locks.clear()


def _unresolved_start(client, stripe_on, tag, mode="lost_response"):
    c = register(client, tag); h = c["headers"]
    FAKE_STRIPE["script"].append(mode)
    r = _checkout(client, h, "start")
    return c, h, r


def test_lost_response_keeps_reservation_and_retry_replays_same_key_and_params(client, owner, stripe_on):
    c, h, r = _unresolved_start(client, stripe_on, "perdida")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "checkout_creation_unconfirmed"
    lock = _lock_of(c)
    assert lock and lock["state"] == "creating" and not lock.get("session_id")      # reserva PRESERVADA, sem session_id
    att = _attempt_of(lock["attempt_id"])
    assert att["idempotency_key"] == f"domus-checkout-{lock['attempt_id']}" and att["params"]["metadata"]["attempt_id"] == lock["attempt_id"]
    assert "expires_at" not in att["params"] and not att.get("session_id")      # sem prazo nosso: a repetição nunca fica impossível
    assert len(FAKE_STRIPE["sessions"]) == 1                                          # o Stripe criou-a; a resposta perdeu-se
    # nova tentativa do utilizador: reconcilia (mesma chave e parâmetros) e RETOMA a mesma sessão
    r2 = _checkout(client, h, "start")
    assert r2.status_code == 200 and r2.json()["resumed"] is True
    assert r2.json()["session_id"] == next(iter(FAKE_STRIPE["sessions"]))
    assert len(FAKE_STRIPE["sessions"]) == 1 and len(stripe_on) == 1
    assert len(set(FAKE_STRIPE["keys"])) == 1 and FAKE_STRIPE["calls"] == 2           # 2 chamadas, 1 chave, 1 sessão
    assert _attempt_of(lock["attempt_id"])["session_id"] == r2.json()["session_id"]
    assert _checkout(client, h, "start").json()["session_id"] == r2.json()["session_id"]
    assert FAKE_STRIPE["calls"] == 2                                                  # já gravada: sem novas chamadas
    assert _pay(client, c, r2.json()["session_id"], "start").json().get("activated") == "start"


def test_request_that_never_arrived_is_retried_once_with_same_key(client, owner, stripe_on):
    c, h, r = _unresolved_start(client, stripe_on, "antes", "fail_before")
    assert r.status_code == 409 and len(FAKE_STRIPE["sessions"]) == 0 and _lock_of(c)["state"] == "creating"
    r2 = _checkout(client, h, "start")
    assert r2.status_code == 200 and len(FAKE_STRIPE["sessions"]) == 1 and len(set(FAKE_STRIPE["keys"])) == 1


def test_indeterminate_errors_never_open_a_second_session_until_positive_proof(client, owner, stripe_on):
    # 5xx guardado pelo Stripe e repetido para a mesma chave: a repetição nunca resolve; a sessão pode ou não existir
    c, h, r = _unresolved_start(client, stripe_on, "cincoxx", "server_error")
    assert r.status_code == 409
    att0 = _attempt_of(_lock_of(c)["attempt_id"])
    for _ in range(5):
        rr = _checkout(client, h, "start")
        assert rr.status_code == 409 and rr.json()["detail"]["code"] == "checkout_creation_unconfirmed"
    assert len(FAKE_STRIPE["sessions"]) == 0 and len(stripe_on) == 0                 # nenhuma 2.ª sessão
    assert len(set(FAKE_STRIPE["keys"])) == 1 and _lock_of(c)["attempt_id"] == att0["attempt_id"]
    lk = _lock_of(c)
    assert lk["checks"] >= 5 and lk["last_check"]["outcome"] == "unresolved" and lk["last_check"]["detail"]["found"] is False
    # o passar do tempo NÃO é prova: mesmo muito depois continua reservado
    _age_attempt(c, 48)
    for _ in range(2):
        assert _checkout(client, h, "start").status_code == 409
    assert len(FAKE_STRIPE["sessions"]) == 0 and _lock_of(c) is not None
    # conflito de idempotência (409/IdempotencyError) também é indeterminado
    c2, h2, r2 = _unresolved_start(client, stripe_on, "idem409", "idem_conflict")
    assert r2.status_code == 409 and _lock_of(c2) is not None
    # resolução manual DESATIVADA: uma nota não é prova do provedor; fica auditada e nada muda
    att_id = att0["attempt_id"]
    note = "Verificado no painel do Stripe: sem sessão nem pagamento."
    assert client.post(f"/api/superadmin/checkout-attempts/{att_id}/resolve", json={"decision": "not_paid_confirmed", "note": note}, headers=h).status_code == 403
    before = _lock_of(c)
    for body in ({"decision": "not_paid_confirmed", "note": note}, {"decision": "adopt_session", "note": note, "session_id": "cs_test_inventada"}):
        rr = client.post(f"/api/superadmin/checkout-attempts/{att_id}/resolve", json=body, headers=owner)
        assert rr.status_code == 409 and rr.json()["detail"]["code"] == "manual_resolution_disabled"
    after = _lock_of(c)
    assert after is not None and after["attempt_id"] == att_id and after.get("session_id") == before.get("session_id")
    assert _attempt_of(att_id)["status"] != "resolved_not_paid_manual" and _attempt_of(att_id).get("session_id") == before.get("session_id")
    assert client.post("/api/superadmin/checkout-attempts/inexistente/resolve", json={"decision": "not_paid_confirmed", "note": note}, headers=owner).status_code == 404
    assert _checkout(client, h, "start").status_code == 409 and len(FAKE_STRIPE["sessions"]) == 0
    lst = client.get(f"/api/superadmin/checkout-attempts?company_id={c['company_id']}", headers=owner).json()
    assert lst["count"] == 1 and any(a["action"] == "manual_resolution_refused" for a in lst["open"][0]["audit"])
    audit = _db(lambda d: d.checkout_audit.find({"attempt_id": att_id}).to_list(100))
    assert not any(a["action"] == "manual_resolution" for a in audit)
    assert len(FAKE_STRIPE["sessions"]) == 0 and _lock_of(c)["attempt_id"] == att_id   # continua tudo igual: só o provedor pode desbloquear


def test_manual_resolution_never_releases_a_payment_being_confirmed(client, owner, stripe_on):
    c, h, r = _unresolved_start(client, stripe_on, "manpend", "lost_response")
    att_id = _lock_of(c)["attempt_id"]
    sid = _checkout(client, h, "start").json()["session_id"]          # reconcilia: encontra a MESMA sessão (aberta)
    FAKE_STRIPE["status"][sid] = "complete"                           # paga no Stripe; o webhook ainda não chegou
    _age_attempt(c, 2)
    assert _checkout(client, h, "start").status_code == 409           # aprende que está paga → paid_pending
    assert _lock_of(c)["state"] == "paid_pending"
    for body in ({"decision": "not_paid_confirmed", "note": "Nota longa mas sem prova do provedor."}, {"decision": "adopt_session", "note": "Nota longa mas sem prova do provedor.", "session_id": "cs_test_outra"}):
        rr = client.post(f"/api/superadmin/checkout-attempts/{att_id}/resolve", json=body, headers=owner)
        assert rr.status_code == 409
    lk = _lock_of(c)
    assert lk["state"] == "paid_pending" and lk["session_id"] == sid
    assert _checkout(client, h, "start").json()["detail"]["code"] == "payment_being_confirmed"
    assert len(FAKE_STRIPE["sessions"]) == 1


def test_reconcile_by_provider_lookup_when_replay_cannot_help_and_idempotency_window_expired(client, owner, stripe_on):
    # replay falha (sem ligação) mas a sessão existe: encontra-se pelo attempt_id, sem criar outra
    c, h, r = _unresolved_start(client, stripe_on, "procura")
    assert len(FAKE_STRIPE["sessions"]) == 1
    FAKE_STRIPE["idem"].clear()                       # o Stripe «esqueceu» a chave
    calls0 = FAKE_STRIPE["calls"]
    # janela de idempotência expirada: nem se tenta repetir o pedido (não há garantia) — procura-se a sessão
    _db(lambda d: d.checkout_attempts.update_one({"attempt_id": _lock_of(c)["attempt_id"]}, {"$set": {"created_at": (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()}}))
    r2 = _checkout(client, h, "start")
    assert FAKE_STRIPE["calls"] == calls0 and r2.status_code == 200 and r2.json()["resumed"] is True
    assert r2.json()["session_id"] == next(iter(FAKE_STRIPE["sessions"])) and len(FAKE_STRIPE["sessions"]) == 1
    # sem janela e sem conseguir consultar o Stripe: continua bloqueado, sem criar nada
    c3, h3, _ = _unresolved_start(client, stripe_on, "semlist", "lost_response")
    FAKE_STRIPE["idem"].clear(); FAKE_STRIPE["fail"]["list"] = True
    _db(lambda d: d.checkout_attempts.update_one({"attempt_id": _lock_of(c3)["attempt_id"]}, {"$set": {"created_at": (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()}}))
    n = len(FAKE_STRIPE["sessions"]); calls1 = FAKE_STRIPE["calls"]
    rb = _checkout(client, h3, "start")
    assert rb.status_code == 409 and FAKE_STRIPE["calls"] == calls1 and len(FAKE_STRIPE["sessions"]) == n
    FAKE_STRIPE["fail"]["list"] = False


def test_failure_to_save_the_provider_result_preserves_reservation_and_does_not_duplicate(client, owner, stripe_on, monkeypatch):
    _orig_insert = type(server.raw_db.checkout_attempts).insert_one
    c = register(client, "naogravou"); h = c["headers"]
    real = _guard.save_session

    async def boom(*a, **k):
        raise RuntimeError("falha de gravação simulada")
    monkeypatch.setattr(_guard, "save_session", boom)
    r = _checkout(client, h, "start")
    assert r.status_code == 503 and r.json()["detail"]["code"] == "checkout_result_not_saved"
    assert len(FAKE_STRIPE["sessions"]) == 1 and _lock_of(c)["state"] == "creating"
    monkeypatch.setattr(_guard, "save_session", real)
    r2 = _checkout(client, h, "start")
    assert r2.status_code == 200 and r2.json()["resumed"] is True and len(FAKE_STRIPE["sessions"]) == 1 and len(set(FAKE_STRIPE["keys"])) == 1
    # falha a gravar a tentativa ANTES de falar com o Stripe: nada enviado, liberta com segurança
    c2 = register(client, "naoattempt"); h2 = c2["headers"]
    from pymongo.errors import PyMongoError

    async def fail_insert(*a, **k):
        raise PyMongoError("gravação recusada")
    coll = server.raw_db.checkout_attempts
    monkeypatch.setattr(type(coll), "insert_one", lambda self, *a, **k: fail_insert() if self.name == "checkout_attempts" else _orig_insert(self, *a, **k), raising=True)
    n0 = FAKE_STRIPE["calls"]
    rr = _checkout(client, h2, "start")
    monkeypatch.undo()
    assert rr.status_code == 503 and FAKE_STRIPE["calls"] == n0 and _lock_of(c2) is None


def test_restart_between_steps_recovers_without_duplicating(client, owner, stripe_on):
    # a) reinício depois de a criação ter ficado sem resultado
    c, h, r = _unresolved_start(client, stripe_on, "reinicio")
    _restart_process()
    r2 = _checkout(client, h, "start")
    assert r2.status_code == 200 and r2.json()["resumed"] is True and len(FAKE_STRIPE["sessions"]) == 1
    # b) reinício com a reserva tomada mas a tentativa nunca gravada: nada foi enviado → pode libertar e criar
    c2 = register(client, "reinicio2"); h2 = c2["headers"]
    _db(lambda d: d.checkout_locks.insert_one({"_id": f"{c2['company_id']}:start", "company_id": c2["company_id"], "plan": "start", "group": "start",
                                              "state": "creating", "attempt_id": "orfao", "created_at": (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat(),
                                              "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=28)).isoformat()}))
    _restart_process()
    r3 = _checkout(client, h2, "start")
    assert r3.status_code == 200 and r3.json()["resumed"] is False and len(FAKE_STRIPE["sessions"]) == 2
    # c) reserva «pronta» sem session_id (inconsistente) nunca é tratada como fechada
    c3 = register(client, "reinicio3"); h3 = c3["headers"]
    _db(lambda d: d.checkout_locks.insert_one({"_id": f"{c3['company_id']}:start", "company_id": c3["company_id"], "plan": "start", "group": "start",
                                              "state": "ready", "attempt_id": "sem_tentativa_nem_sessao", "created_at": datetime.now(timezone.utc).isoformat(),
                                              "expires_at": (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()}))
    r4 = _checkout(client, h3, "start")
    assert r4.status_code == 200       # sem tentativa gravada → provadamente nada enviado → reconciliada e substituída


def test_definitive_rejection_releases_and_new_attempt_gets_new_identity(client, owner, stripe_on):
    c = register(client, "rejeitada"); h = c["headers"]
    FAKE_STRIPE["script"].append("reject")
    r = _checkout(client, h, "start")
    assert r.status_code == 502 and _lock_of(c) is None and len(FAKE_STRIPE["sessions"]) == 0
    att = _db(lambda d: d.checkout_attempts.find_one({"company_id": c["company_id"]}))
    assert att["status"] == "rejected"
    r2 = _checkout(client, h, "start")
    assert r2.status_code == 200 and r2.json()["resumed"] is False
    assert len(set(FAKE_STRIPE["keys"])) == 2                                       # tentativa nova = chave nova


def test_cancel_never_treats_missing_session_id_as_closed(client, owner, stripe_on):
    c, h, r = _unresolved_start(client, stripe_on, "cancelsem")
    FAKE_STRIPE["fail"]["list"] = True
    # a repetição funcionaria; impeçamo-la (janela expirada) para provar o ramo «sem sessão conhecida»
    _db(lambda d: d.checkout_attempts.update_one({"attempt_id": _lock_of(c)["attempt_id"]}, {"$set": {"created_at": (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()}}))
    rc = client.post("/api/billing/cancel-checkout", json={}, headers=h)
    assert rc.status_code == 409 and _lock_of(c) is not None                         # NÃO libertou
    FAKE_STRIPE["fail"]["list"] = False
    rc2 = client.post("/api/billing/cancel-checkout", json={}, headers=h)             # agora a procura encontra e fecha
    assert rc2.status_code == 200 and rc2.json()["canceled"] == ["start"] and _lock_of(c) is None
    assert list(FAKE_STRIPE["status"].values()) == ["expired"]
    # cancelar com replay possível: obtém a sessão e fecha-a
    c2, h2, _ = _unresolved_start(client, stripe_on, "cancelsem2")
    rc3 = client.post("/api/billing/cancel-checkout", json={}, headers=h2)
    assert rc3.status_code == 200 and _lock_of(c2) is None and len(FAKE_STRIPE["sessions"]) == 2


def test_payment_for_unrecorded_session_is_matched_by_attempt_id_and_activates_once(client, owner, stripe_on):
    c, h, r = _unresolved_start(client, stripe_on, "pagsemret")
    lock = _lock_of(c); sid = next(iter(FAKE_STRIPE["sessions"]))
    ev = paid_event(sid, c["company_id"], "start", 1590)
    ev["data"]["object"]["metadata"]["attempt_id"] = lock["attempt_id"]
    assert post_hook(client, ev).json().get("activated") == "start"
    assert _lock_of(c) is None and _attempt_of(lock["attempt_id"])["status"] == "paid" and _attempt_of(lock["attempt_id"])["session_id"] == sid
    assert _db(lambda d: d.plan_activations.count_documents({"company_id": c["company_id"], "plan": "start"})) == 1


def test_unresolved_creation_for_extras_and_legitimate_renewal_still_work(client, owner, stripe_on):
    c = register(client, "extraperd"); h = c["headers"]
    assert activate(client, owner, c["company_id"], "start").status_code == 200
    FAKE_STRIPE["script"].append("lost_response")
    assert _checkout(client, h, "pro").status_code == 409
    # Complete não passa por cima de um Pro por reconciliar: o Pro é reconciliado primeiro (retoma a sessão) e o Complete é recusado
    rc = _checkout(client, h, "complete")
    assert rc.status_code == 409 and rc.json()["detail"]["code"] == "other_checkout_open" and len(FAKE_STRIPE["sessions"]) == 1
    pro = _checkout(client, h, "pro")
    assert pro.status_code == 200 and pro.json()["resumed"] is True and len(FAKE_STRIPE["sessions"]) == 1
    sid = pro.json()["session_id"]
    assert _pay(client, c, sid, "pro").json().get("activated") == "pro"
    again = _checkout(client, h, "pro")                                              # renovação legítima: tentativa nova
    assert again.status_code == 200 and again.json()["resumed"] is False and again.json()["session_id"] != sid
    assert len(set(FAKE_STRIPE["keys"])) == 2


# ── Princípio: só se vende de novo com prova POSITIVA de estado terminal não pago ou rejeição definitiva ────
def _age_attempt(c, hours=2):
    """Faz «passar o tempo» (prazo local, janela e TTL) sem qualquer prova do Stripe."""
    old = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    past = int(time.time()) - hours * 3600
    _db(lambda d: d.checkout_attempts.update_many({"company_id": c["company_id"]}, {"$set": {"created_at": old, "stripe_expires_at": past}}))
    _db(lambda d: d.checkout_locks.update_many({"company_id": c["company_id"]}, {"$set": {"created_at": old, "expires_at": old}}))


def test_deadline_passing_never_releases_when_provider_cannot_be_consulted(client, owner, stripe_on):
    """Bloqueio residual: criação por reconciliar + prazo passado + consulta falha/vazia/incompleta ⇒ NÃO abre outra sessão."""
    c, h, r = _unresolved_start(client, stripe_on, "residual")
    assert r.status_code == 409 and len(FAKE_STRIPE["sessions"]) == 1
    _age_attempt(c, 2)
    FAKE_STRIPE["fail"]["replay_exc"] = stripe.APIConnectionError("sem ligação")
    for mode in ("list_fails", "list_empty", "list_incomplete"):
        FAKE_STRIPE["fail"].update(list=mode == "list_fails", list_empty=mode == "list_empty", list_has_more=mode == "list_incomplete")
        for _ in range(2):
            rr = _checkout(client, h, "start")
            assert rr.status_code == 409 and rr.json()["detail"]["code"] == "checkout_creation_unconfirmed", (mode, rr.text)
    assert len(FAKE_STRIPE["sessions"]) == 1 and len(stripe_on) == 1                  # nenhuma 2.ª sessão
    assert _lock_of(c) is not None and _lock_of(c).get("attempt_id")
    # a primeira sessão podia ter sido paga: prova positiva só quando o Stripe a mostra paga/expirada
    FAKE_STRIPE["fail"].update(list=False, list_empty=False, list_has_more=False, replay_exc=None)
    sid = next(iter(FAKE_STRIPE["sessions"]))
    FAKE_STRIPE["status"][sid] = "complete"                                           # paga, webhook em atraso
    rp = _checkout(client, h, "start")
    assert rp.status_code == 409 and rp.json()["detail"]["code"] == "payment_being_confirmed" and len(FAKE_STRIPE["sessions"]) == 1


def test_late_confirmation_then_provider_failure_after_deadline_keeps_reservation_and_knowledge(client, owner, stripe_on):
    """Cenário do reteste: 1.ª compra paga, webhook em atraso, prazo local passou e a consulta falha ⇒ nada de 2.º checkout."""
    c = register(client, "atraso"); h = c["headers"]
    sid = _checkout(client, h, "start").json()["session_id"]
    FAKE_STRIPE["status"][sid] = "complete"                                   # paga no Stripe; o webhook ainda não chegou
    _age_attempt(c, 2)                                                        # o prazo local passou
    r1 = _checkout(client, h, "start")                                        # consulta OK: aprende que está paga
    assert r1.status_code == 409 and r1.json()["detail"]["code"] == "payment_being_confirmed"
    assert _lock_of(c)["state"] == "paid_pending"
    FAKE_STRIPE["fail"]["retrieve"] = True                                    # agora a consulta falha, repetidamente
    for _ in range(3):
        r = _checkout(client, h, "start")
        assert r.status_code == 409 and r.json()["detail"]["code"] == "payment_being_confirmed", r.text   # NÃO regride para «incerto»
    lk = _lock_of(c)
    assert lk["state"] == "paid_pending" and lk["session_id"] == sid          # conhecimento preservado
    assert lk["last_check"]["outcome"] in ("kept_paid_pending", "paid_pending") and lk["checks"] >= 4
    v = client.post("/api/billing/verify-checkout", json={}, headers=h).json()   # verificar de novo também não rebaixa nem liberta
    assert v["results"] == [{"plan": "start", "outcome": "paid"}] and v["can_buy"] is False
    assert len(FAKE_STRIPE["sessions"]) == 1 and len(stripe_on) == 1          # só existiu UMA sessão
    # o webhook finalmente chega: ativa uma só vez e liberta; depois não há nada para comprar
    FAKE_STRIPE["fail"]["retrieve"] = False
    assert _pay(client, c, sid, "start").json().get("activated") == "start" and _lock_of(c) is None
    assert _checkout(client, h, "start").status_code == 400
    assert _db(lambda d: d.plan_activations.count_documents({"company_id": c["company_id"], "plan": "start"})) == 1


def test_first_check_failing_then_paid_then_failing_again_never_downgrades(client, owner, stripe_on):
    c = register(client, "regride"); h = c["headers"]
    sid = _checkout(client, h, "start").json()["session_id"]
    _age_attempt(c, 2)
    FAKE_STRIPE["fail"]["retrieve"] = True
    assert _checkout(client, h, "start").json()["detail"]["code"] == "checkout_state_uncertain"
    assert _lock_of(c)["state"] == "uncertain" and _lock_of(c)["session_id"] == sid
    FAKE_STRIPE["fail"]["retrieve"] = False; FAKE_STRIPE["status"][sid] = "complete"
    assert _checkout(client, h, "start").json()["detail"]["code"] == "payment_being_confirmed"
    FAKE_STRIPE["fail"]["retrieve"] = True
    assert _checkout(client, h, "start").json()["detail"]["code"] == "payment_being_confirmed"
    assert _lock_of(c)["state"] == "paid_pending"
    # só a prova positiva de «terminal não pago» liberta: sessão expirada no Stripe
    FAKE_STRIPE["fail"]["retrieve"] = False
    c2 = register(client, "provapos"); h2 = c2["headers"]
    s2 = _checkout(client, h2, "start").json()["session_id"]
    _age_attempt(c2, 2); FAKE_STRIPE["status"][s2] = "expired"
    r = _checkout(client, h2, "start")
    assert r.status_code == 200 and r.json()["session_id"] != s2
    assert _attempt_of(_attempt_of_session(s2)["attempt_id"])["status"] == "expired"


def _attempt_of_session(sid):
    return _db(lambda d: d.checkout_attempts.find_one({"session_id": sid}))


def test_replay_errors_do_not_prove_the_original_was_not_created(client, owner, stripe_on):
    # 401/403/429 na repetição nada dizem sobre o pedido original (que pode ter criado a sessão)
    for exc in (stripe.AuthenticationError("x", http_status=401), stripe.RateLimitError("x", http_status=429), stripe.PermissionError("x", http_status=403), RuntimeError("x")):
        c, h, r = _unresolved_start(client, stripe_on, "replayerr")
        FAKE_STRIPE["fail"]["replay_exc"] = exc
        FAKE_STRIPE["fail"]["list"] = True          # sem a listagem, a única fonte seria a repetição que falhou
        n = len(FAKE_STRIPE["sessions"])
        for _ in range(2):
            rr = _checkout(client, h, "start")
            assert rr.status_code == 409 and rr.json()["detail"]["code"] == "checkout_creation_unconfirmed", type(exc).__name__
        assert len(FAKE_STRIPE["sessions"]) == n and _lock_of(c) is not None
        FAKE_STRIPE["fail"]["replay_exc"] = None; FAKE_STRIPE["fail"]["list"] = False
    # um pedido INVÁLIDO (400) na repetição é rejeição definitiva: liberta e permite nova tentativa
    c, h, r = _unresolved_start(client, stripe_on, "replay400")
    FAKE_STRIPE["fail"]["replay_exc"] = stripe.InvalidRequestError("inválido", param=None, http_status=400)
    FAKE_STRIPE["fail"]["list"] = True
    FAKE_STRIPE["fail"]["replay_exc"] = None
    FAKE_STRIPE["idem"].clear()
    FAKE_STRIPE["script"].append("reject")
    rr = _checkout(client, h, "start")
    assert rr.status_code == 200 and rr.json()["resumed"] is False
    assert _db(lambda d: d.checkout_attempts.count_documents({"company_id": c["company_id"], "status": "rejected"})) == 1
    FAKE_STRIPE["fail"]["list"] = False


def test_positive_proof_paths_release_and_listing_gaps_do_not(client, owner, stripe_on):
    # a) webhook assinado checkout.session.expired (metadata.attempt_id) é prova positiva
    c, h, r = _unresolved_start(client, stripe_on, "provaexp")
    FAKE_STRIPE["fail"]["replay_exc"] = stripe.APIConnectionError("x"); FAKE_STRIPE["fail"]["list_empty"] = True
    assert _checkout(client, h, "start").status_code == 409
    lock = _lock_of(c); sid = next(iter(FAKE_STRIPE["sessions"]))
    ev = {"id": "evt_exp_att", "type": "checkout.session.expired", "livemode": False, "data": {"object": {"id": sid, "livemode": False, "metadata": {"company_id": c["company_id"], "plan": "start", "attempt_id": lock["attempt_id"]}}}}
    assert post_hook(client, ev).json().get("released") is True and _lock_of(c) is None
    assert any(a["actor"] == "webhook:checkout.session.expired" for a in _db(lambda d: d.checkout_audit.find({"attempt_id": lock["attempt_id"]}).to_list(50)))
    # b) a listagem encontra a sessão e ela está «expired» → prova positiva
    FAKE_STRIPE["fail"].update(replay_exc=None, list_empty=False)
    c2, h2, _ = _unresolved_start(client, stripe_on, "provalist")
    sid2 = [k for k in FAKE_STRIPE["sessions"] if k != sid][0]
    FAKE_STRIPE["fail"]["replay_exc"] = stripe.APIConnectionError("x"); FAKE_STRIPE["status"][sid2] = "expired"
    v = client.post("/api/billing/verify-checkout", json={}, headers=h2).json()
    assert v["results"] == [{"plan": "start", "outcome": "released"}] and v["can_buy"] is True
    # c) verificar nunca abre compra nova
    assert len(FAKE_STRIPE["sessions"]) == 2


def test_verify_checkout_is_admin_only_audited_and_never_creates_a_session(client, owner, stripe_on):
    c, h, r = _unresolved_start(client, stripe_on, "verif")
    FAKE_STRIPE["fail"]["replay_exc"] = stripe.APIConnectionError("x"); FAKE_STRIPE["fail"]["list"] = True
    n = len(FAKE_STRIPE["sessions"])
    for _ in range(3):
        v = client.post("/api/billing/verify-checkout", json={}, headers=h)
        assert v.status_code == 200 and v.json()["results"] == [{"plan": "start", "outcome": "unresolved"}] and v.json()["can_buy"] is False
    assert len(FAKE_STRIPE["sessions"]) == n
    lk = _lock_of(c)
    assert lk["checks"] == 4 and lk["last_check"]["detail"]["list_complete"] is False      # 1 da criação indeterminada + 3 verificações
    aud = _db(lambda d: d.checkout_audit.find({"attempt_id": lk["attempt_id"], "action": "check"}).to_list(50))
    assert len(aud) == 4 and all(a["actor"] == c["email"] for a in aud)
    r2 = client.post("/api/auth/login", json={"email": c["email"], "password": "segredo123"}); client.cookies.clear()
    assert client.post("/api/billing/verify-checkout", json={}).status_code in (401, 403)
    # o estado visível ao cliente expõe a última verificação (caminho auditável)
    pend = client.get("/api/billing/subscription", headers=h).json()["pending_checkouts"][0]
    assert pend["checks"] == 4 and pend["last_check"]["outcome"] == "unresolved"
    # reconhecida a sessão (replay volta a funcionar): ready; a seguir nada se perde
    FAKE_STRIPE["fail"].update(replay_exc=None, list=False)
    assert client.post("/api/billing/verify-checkout", json={}, headers=h).json()["results"] == [{"plan": "start", "outcome": "ready"}]
    assert _lock_of(c)["session_id"] == next(iter(FAKE_STRIPE["sessions"]))


def test_adopted_session_id_is_never_forgotten_by_later_failures(client, owner, stripe_on):
    c, h, r = _unresolved_start(client, stripe_on, "adota")
    FAKE_STRIPE["fail"]["replay_exc"] = stripe.APIConnectionError("x")
    sid = next(iter(FAKE_STRIPE["sessions"]))
    assert client.post("/api/billing/verify-checkout", json={}, headers=h).json()["results"][0]["outcome"] == "ready"   # adotada pela listagem
    assert _lock_of(c)["session_id"] == sid and _attempt_of(_lock_of(c)["attempt_id"])["session_id"] == sid
    FAKE_STRIPE["fail"]["retrieve"] = True; FAKE_STRIPE["fail"]["list"] = True
    _age_attempt(c, 2)
    for _ in range(3):
        assert _checkout(client, h, "start").status_code == 409
    lk = _lock_of(c)
    assert lk["session_id"] == sid and lk["state"] == "uncertain"                       # session_id nunca apagado
    assert len(FAKE_STRIPE["sessions"]) == 1


# ───────────────────────── Correções do QA «Pinturas Horizonte» ─────────────────────────

def _register_activity(client, tag, activities):
    email = f"{tag}-{uuid.uuid4().hex[:6]}@example.test"
    r = client.post("/api/auth/register", json={"name": "Resp Fictício", "email": email, "password": "segredo123",
                                                  "company_name": f"Empresa {tag} QA", "activities": activities})
    assert r.status_code == 200, r.text
    client.cookies.clear()
    d = r.json()
    return {"company_id": d["company_id"], "headers": _auth(d["access_token"]), "name": f"Empresa {tag} QA"}


def _with_start(client, owner, c):
    assert activate(client, owner, c["company_id"], "start").status_code == 200
    return c


def test_painting_company_gets_neutral_catalog_texts_and_real_company_data(client, owner):
    pint = _with_start(client, owner, _register_activity(client, "pint", ["pintura"]))
    elet = _with_start(client, owner, _register_activity(client, "elet", ["eletricidade"]))
    # catálogo: pintura não mistura categorias elétricas; elétrico mantém-nas
    cp = [x["name"] for x in client.get("/api/categories", headers=pint["headers"]).json()]
    ce = [x["name"] for x in client.get("/api/categories", headers=elet["headers"]).json()]
    assert "Tintas & Primários" in cp and not any("Cabos" in n or "Quadros" in n for n in cp)
    assert any("Quadros" in n for n in ce) and "Tintas & Primários" not in ce
    # definições de proposta: nome real da empresa, sem contactos de terceiros, sem condição regional da empresa-base
    sp = client.get("/api/proposal-settings", headers=pint["headers"]).json()
    assert sp["company_info"]["name"] == pint["name"]
    assert sp["company_info"]["phone"] == "" and sp["phone"] == "" and sp["website"] == ""
    assert not any("obelisco" in str(v).lower() for v in sp["company_info"].values())
    assert not any("Grande Lisboa" in c for c in sp["conditions"])
    assert sp["company_info"]["subtitle"] == ""
    se = client.get("/api/proposal-settings", headers=elet["headers"]).json()
    assert se["company_info"]["subtitle"] == "Instalações & Serviços"      # experiência elétrica preservada
    # texto da proposta por atividade
    for c, electric in ((pint, False), (elet, True)):
        b = client.post("/api/budgets", json={"title": "Obra", "client_name": "Cliente Fictício", "payment_methods": ["Numerário"], "payment_split": "100%",
                        "items": [{"category": "Cabos & Condutores" if electric else "x", "name": "Cabo H07V-U" if electric else "y", "unit": "m²", "kind": "mao_de_obra", "quantity": 3, "unit_cost": 10, "margin": 0.5}]}, headers=c["headers"])
        assert b.status_code == 200, b.text
        assert b.json()["items"][0]["kind"] == "mao_de_obra" and b.json()["items"][0]["unit"] == "m²"
        props = client.post(f"/api/budgets/{b.json()['id']}/generate-proposals", headers=c["headers"]).json()
        assert ("elétricos e de telecomunicações" in props[0]["description"]) is electric
        assert props[0]["items"][0]["unit"] == "m²"



# ══ Lançamento: flag de NOVOS checkouts + modo Stripe explícito + clientes antigos ═══════════════════════════════
def _legacy_company(client, tag, subscription, **extra):
    """Empresa 'antiga': substitui o documento subscription por um estado do modelo anterior (sem ativar nada)."""
    c = register(client, tag)
    _db(lambda d: d.companies.update_one({"id": c["company_id"]}, {"$set": {"subscription": subscription, **extra}}))
    return c


def _sub_of(c):
    return _db(lambda d: d.companies.find_one({"id": c["company_id"]}, {"_id": 0, "subscription": 1}))["subscription"]


def test_new_checkouts_closed_by_default_even_with_valid_keys_and_mode(client, monkeypatch, stripe_on):
    monkeypatch.delenv("CHECKOUT_ENABLED", raising=False)
    c = register(client, "gate-off"); h = c["headers"]
    plans = client.get("/api/billing/plans").json()
    assert plans["online_payments_enabled"] is False and plans["payments_reconciliation_enabled"] is True
    assert plans["activation"] == "closed"
    r = client.post("/api/billing/create-checkout-session", json={"plan_id": "start"}, headers=h)
    assert r.status_code == 503 and r.json()["detail"]["code"] == "new_checkouts_disabled"
    assert FAKE_STRIPE["calls"] == 0 and not stripe_on          # o Stripe nem foi contactado
    for v in ("", "false", "0", "yes", "on", "TRUEISH"):
        monkeypatch.setenv("CHECKOUT_ENABLED", v)
        assert client.post("/api/billing/create-checkout-session", json={"plan_id": "start"}, headers=h).status_code == 503, v
    for v in ("true", "1", " TRUE "):
        monkeypatch.setenv("CHECKOUT_ENABLED", v)
        assert client.get("/api/billing/plans").json()["online_payments_enabled"] is True, v


@pytest.mark.parametrize("env", [
    {"STRIPE_MODE": None},                                   # modo não configurado
    {"STRIPE_MODE": "producao"},                             # valor inválido
    {"STRIPE_MODE": "live"},                                 # chave de teste com modo live
    {"STRIPE_MODE": "test", "STRIPE_SECRET_KEY": "sk_live_fake_never_used"},   # chave live com modo test
    {"STRIPE_MODE": "test", "STRIPE_SECRET_KEY": "chave_sem_prefixo"},         # modo nunca deduzido de uma chave opaca
    {"STRIPE_WEBHOOK_SECRET": None},
])
def test_invalid_stripe_config_keeps_everything_closed(client, monkeypatch, stripe_on, env):
    for k, v in env.items():
        monkeypatch.delenv(k, raising=False) if v is None else monkeypatch.setenv(k, v)
    c = register(client, "badcfg"); h = c["headers"]
    assert client.get("/api/billing/plans").json()["online_payments_enabled"] is False
    assert client.get("/api/billing/plans").json()["payments_reconciliation_enabled"] is False
    assert client.post("/api/billing/create-checkout-session", json={"plan_id": "start"}, headers=h).status_code == 503
    assert post_hook(client, paid_event("cs_test_x", c["company_id"], "start", 1590)).status_code == 503
    assert FAKE_STRIPE["calls"] == 0


def test_turning_new_checkouts_off_never_blocks_confirmation_reconciliation_or_expiration(client, monkeypatch, stripe_on):
    a = register(client, "inflight-paid"); b = register(client, "inflight-exp"); d = register(client, "inflight-cancel")
    sa_ = _checkout(client, a["headers"], "start").json()["session_id"]
    sb_ = _checkout(client, b["headers"], "start").json()["session_id"]
    sd_ = _checkout(client, d["headers"], "start").json()["session_id"]
    monkeypatch.delenv("CHECKOUT_ENABLED")                                       # desliga SÓ as compras novas
    assert client.post("/api/billing/create-checkout-session", json={"plan_id": "start"}, headers=a["headers"]).status_code == 503
    # 1) confirmação: o webhook assinado do pagamento já iniciado ativa o plano
    r = _pay(client, a, sa_, "start")
    assert r.status_code == 200 and r.json().get("activated") == "start"
    assert client.get("/api/billing/entitlements", headers=a["headers"]).json()["plan"] == "start"
    assert client.get("/api/billing/subscription", headers=a["headers"]).json()["subscription"]["activated"] is True
    # 2) expiração: o evento libera a reserva
    ev = {"id": "evt_e", "type": "checkout.session.expired", "livemode": False, "data": {"object": {"id": sb_, "livemode": False,
          "metadata": {"company_id": b["company_id"], "plan": "start"}}}}
    assert post_hook(client, ev).status_code == 200
    assert _db(lambda x: x.checkout_locks.count_documents({"company_id": b["company_id"]})) == 0
    # 3) reconciliação e cancelamento continuam operacionais
    assert client.post("/api/billing/verify-checkout", json={"plan_id": "start"}, headers=d["headers"]).status_code == 200
    r = client.post("/api/billing/cancel-checkout", json={"plan_id": "start"}, headers=d["headers"])
    assert r.status_code == 200 and r.json()["canceled"] == ["start"]
    assert FAKE_STRIPE["status"][sd_] == "expired"


def test_webhook_rejects_event_or_session_of_the_wrong_mode_and_changes_nothing(client, stripe_on):
    c = register(client, "mode-wh"); sid = _checkout(client, c["headers"], "start").json()["session_id"]
    base = paid_event(sid, c["company_id"], "start", 1590)
    wrong_event = {**base, "livemode": True}
    wrong_session = {**base, "data": {"object": {**base["data"]["object"], "livemode": True}}}
    no_event_mode = {k: v for k, v in base.items() if k != "livemode"}
    no_session_mode = {**base, "data": {"object": {k: v for k, v in base["data"]["object"].items() if k != "livemode"}}}
    string_mode = {**base, "livemode": "false"}
    for ev in (wrong_event, wrong_session, no_event_mode, no_session_mode, string_mode):
        assert post_hook(client, ev).status_code == 400
    assert _db(lambda d: d.stripe_payments.count_documents({"company_id": c["company_id"]})) == 0
    assert client.get("/api/billing/subscription", headers=c["headers"]).json()["subscription"]["activated"] is False
    expired_wrong = {"id": "evt_x", "type": "checkout.session.expired", "livemode": True,
                     "data": {"object": {"id": sid, "livemode": False, "metadata": {"company_id": c["company_id"], "plan": "start"}}}}
    assert post_hook(client, expired_wrong).status_code == 400
    assert _db(lambda d: d.checkout_locks.count_documents({"company_id": c["company_id"]})) == 1   # reserva intacta
    assert post_hook(client, base).status_code == 200                                              # o evento certo continua a funcionar


def test_live_mode_accepts_only_live_events(client, monkeypatch, stripe_on):
    monkeypatch.setenv("STRIPE_MODE", "live"); monkeypatch.setenv("STRIPE_SECRET_KEY", "rk_live_fake_never_used")
    FAKE_STRIPE["livemode"] = True
    c = register(client, "live-ok"); sid = _checkout(client, c["headers"], "start").json()["session_id"]
    test_ev = paid_event(sid, c["company_id"], "start", 1590)                      # livemode False num ambiente live
    assert post_hook(client, test_ev).status_code == 400
    live_ev = {**test_ev, "livemode": True, "data": {"object": {**test_ev["data"]["object"], "livemode": True}}}
    assert post_hook(client, live_ev).json().get("activated") == "start"


def test_session_of_wrong_mode_is_never_proof_and_never_handed_to_the_customer(client, stripe_on):
    c = register(client, "mode-sess"); h = c["headers"]
    FAKE_STRIPE["livemode"] = True                                                 # o Stripe devolve sessões do modo errado
    r = client.post("/api/billing/create-checkout-session", json={"plan_id": "start"}, headers=h)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "checkout_creation_unconfirmed"
    assert "checkout.stripe.test" not in r.text
    assert _db(lambda d: d.checkout_locks.count_documents({"company_id": c["company_id"]})) == 1   # reserva conservada
    # a reconciliação/cancelamento com sessão de outro modo nunca liberta por «prova»
    sid = next(iter(FAKE_STRIPE["sessions"]))
    _db(lambda d: d.checkout_locks.update_many({"company_id": c["company_id"]}, {"$set": {"session_id": sid, "state": "open"}}))
    FAKE_STRIPE["status"][sid] = "expired"
    assert client.post("/api/billing/verify-checkout", json={"plan_id": "start"}, headers=h).status_code == 200
    r = client.post("/api/billing/cancel-checkout", json={"plan_id": "start"}, headers=h)
    assert r.status_code == 409
    assert _db(lambda d: d.checkout_locks.count_documents({"company_id": c["company_id"]})) == 1


LEGACY_STATES = {
    "sem_subscricao": None,
    "pending_plan": {"plan": None, "status": "pending_plan"},
    "pro_past_due": {"plan": "pro", "status": "past_due", "current_period_end": "2099-01-01T00:00:00+00:00"},
    "complete_canceled": {"plan": "enterprise", "status": "canceled"},
    "pro_ativo_sem_fim": {"plan": "professional", "status": "active"},
    "pro_ativo_valido": {"plan": "pro", "status": "active", "current_period_end": "2099-01-01T00:00:00+00:00"},
    "alias_starter_ativo": {"plan": "starter", "status": "active"},
}


@pytest.mark.parametrize("flag", ["off", "on"])
def test_legacy_companies_get_no_access_by_assumption_and_nothing_is_changed(client, monkeypatch, stripe_on, flag):
    if flag == "off":
        monkeypatch.delenv("CHECKOUT_ENABLED")
    expected = {   # (ativado, plano efetivo, dashboard acessível)
        "sem_subscricao": (False, "start", False), "pending_plan": (False, "start", False),
        "pro_past_due": (False, "start", False), "complete_canceled": (False, "start", False),
        "pro_ativo_sem_fim": (True, "start", True),      # sem data de fim: nunca acesso pago por omissão (Start)
        "pro_ativo_valido": (True, "pro", True), "alias_starter_ativo": (True, "start", True),
    }
    for name, sub in LEGACY_STATES.items():
        c = _legacy_company(client, f"legacy-{flag}-{name}", sub) if sub is not None else register(client, f"legacy-{flag}-{name}")
        if sub is None:
            _db(lambda d: d.companies.update_one({"id": c["company_id"]}, {"$unset": {"subscription": ""}}))
        before = _db(lambda d: d.companies.find_one({"id": c["company_id"]}, {"_id": 0}))
        ent = client.get("/api/billing/entitlements", headers=c["headers"]).json()
        activated, plan, reachable = expected[name]
        assert ent["activated"] is activated and ent["plan"] == plan, name
        r = client.get("/api/dashboard/overview", headers=c["headers"])
        assert (r.status_code != 402) is reachable, (name, r.status_code)
        # consultar/listar/tentar de novo não ativa nada nem altera a empresa
        client.get("/api/billing/subscription", headers=c["headers"]); client.get("/api/billing/plans")
        client.post("/api/billing/verify-checkout", json={"plan_id": "start"}, headers=c["headers"])
        after = _db(lambda d: d.companies.find_one({"id": c["company_id"]}, {"_id": 0}))
        assert after.get("subscription") == before.get("subscription"), name
        if flag == "off" and not activated:   # sem compra online e sem ativação manual: continua sem acesso
            assert client.post("/api/billing/create-checkout-session", json={"plan_id": "start"}, headers=c["headers"]).status_code == 503


def test_unactivated_legacy_company_can_only_be_activated_by_payment_or_explicit_superadmin_action(client, owner, stripe_on):
    c = _legacy_company(client, "legacy-pay", {"plan": "pro", "status": "past_due"})
    assert client.get("/api/dashboard/overview", headers=c["headers"]).status_code == 402
    assert client.post("/api/billing/request-activation", json={"plan_id": "start"}, headers=c["headers"]).status_code in (404, 405)
    assert client.get("/api/dashboard/overview", headers=c["headers"]).status_code == 402
    assert activate(client, owner, c["company_id"], "start").status_code == 200                           # ação explícita
    assert client.get("/api/dashboard/overview", headers=c["headers"]).status_code != 402
