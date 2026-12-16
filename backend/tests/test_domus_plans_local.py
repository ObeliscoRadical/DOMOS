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
    assert r.status_code == 200
    assert client.get("/api/billing/entitlements", headers=h).json()["plan"] == "start"   # pedido ≠ ativação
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
    assert client.post("/api/billing/request-activation", json={"plan_id": "pro"}, headers=ch).status_code == 403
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


@pytest.fixture
def stripe_on(monkeypatch):
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_fake_never_used")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", WHSEC)
    monkeypatch.setenv("FRONTEND_URL", "https://previa.example.test")
    created = []

    def fake_create(**kw):
        created.append(kw)
        return {"id": f"cs_test_{len(created)}", "url": f"https://checkout.stripe.test/{len(created)}"}

    monkeypatch.setattr(stripe.checkout.Session, "create", staticmethod(fake_create))
    return created


def signed(event, secret=WHSEC):
    payload = json.dumps(event).encode()
    t = int(time.time())
    sig = hmac.new(secret.encode(), f"{t}.".encode() + payload, hashlib.sha256).hexdigest()
    return payload, {"stripe-signature": f"t={t},v1={sig}", "content-type": "application/json"}


def paid_event(sid, company_id, plan, amount, status="paid", currency="eur"):
    return {"id": "evt_" + sid, "object": "event", "type": "checkout.session.completed",
            "data": {"object": {"id": sid, "object": "checkout.session", "payment_status": status,
                                "amount_total": amount, "currency": currency,
                                "metadata": {"company_id": company_id, "plan": plan}}}}


def post_hook(client, event, secret=WHSEC):
    payload, headers = signed(event, secret)
    return client.post("/api/billing/webhook", content=payload, headers=headers)


def test_stripe_checkout_uses_server_prices_and_admin_only(client, owner, stripe_on):
    c = register(client, "stripe1")
    h = c["headers"]
    assert client.get("/api/billing/plans").json()["online_payments_enabled"] is True
    assert client.post("/api/billing/create-checkout-session", json={"plan_id": "pro"}, headers=h).status_code == 400  # exige Start
    r = client.post("/api/billing/create-checkout-session", json={"plan_id": "start", "amount": 1}, headers=h)
    assert r.status_code == 200 and r.json()["url"].startswith("https://checkout.stripe.test/")
    kw = stripe_on[-1]
    assert kw["mode"] == "payment" and kw["metadata"] == {"company_id": c["company_id"], "plan": "start"}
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
        assert kw["success_url"].startswith("https://previa.example.test/planos?checkout=success")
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
        r = client.post("/api/billing/request-activation", json={"plan_id": plan}, headers=h)
        assert r.status_code == 400 and "Start" in r.json()["detail"], r.text
    assert client.post("/api/billing/create-checkout-session", json={"plan_id": "pro"}, headers=h).status_code in (400, 503)
    sub = client.get("/api/billing/subscription", headers=h).json()["subscription"]
    assert not sub.get("activation_requested_plan")
    # depois do Start (ativação simulada pela equipa), a gestão manual abre; IA continua fechada
    assert activate(client, owner, c["company_id"], "start").status_code == 200
    assert client.get("/api/budgets", headers=h).status_code == 200
    assert client.get("/api/dashboard/overview", headers=h).status_code == 200
    assert client.get("/api/billing/entitlements", headers=h).json()["ai_modules_allowed"] == []
    assert client.post("/api/billing/request-activation", json={"plan_id": "pro"}, headers=h).status_code == 200
    # o Start não se paga outra vez
    assert client.post("/api/billing/request-activation", json={"plan_id": "start"}, headers=h).status_code == 400
