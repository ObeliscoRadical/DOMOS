"""
Demonstração = experiência Complete com empresa fictícia isolada: fluxos completos (clientes, agenda, serviços, orçamentos/propostas),
os 8 módulos de IA (com fornecedor FALSO: nada é chamado ao vivo), tetos de custo/chamadas/tamanho, falha clara e isolamento.
Executar:  cd backend && python -m pytest tests/test_demo_complete_experience.py -q
"""
import io
import json
import pytest

from test_domus_plans_local import (  # noqa: F401
    client, owner, fake_llm, _cleanup_uploads, register, activate, company_with, _db, _auth, AI_CALLS, LLMSpy, server, PNG, PDF,
)
from test_demo_tenants import _make_demo, _login, _real_clock  # noqa: F401
from test_recovery_and_demo_ai import ENV_OK, _enable, clean_env  # noqa: F401
import ai_limits
import demo_ai

@pytest.fixture(autouse=True)
def _few_demos():
    """O tecto de demonstrações ativas é global à base de testes partilhada; cada teste parte sem registos antigos."""
    _db(lambda x: x.demo_tenants.delete_many({}))
    yield


PRICED = ["contabilista_ia", "despesas_ia", "faturas_ia", "orcamentos_ia", "analise_bancaria_ia", "importacao_propostas_ia", "importacao_faturas_stock_ia"]
UNPRICED = ["orcamentos_ia", "cfo_ia"]          # só usado ao simular a ausência de tarifa


def _demo_ai(client, owner, clean_env, **env):
    _enable(clean_env, **{"DEMO_AI_MAX_CALLS_PER_DEMO": "30", "DEMO_AI_MAX_COST_EUR_PER_DEMO": "1.00", "DEMO_AI_GLOBAL_DAILY_CALLS": "200", **env})
    d = client.post("/api/superadmin/demos", json={"ai_real": True}, headers=owner).json(); client.cookies.clear()
    return d, _auth(_login(client, d).json()["access_token"])


# ── fluxos completos na empresa isolada da demo ───────────────────────────────
def test_demo_tenant_runs_the_full_manual_flows_isolated(client, owner):
    other = company_with(client, owner, "complete")
    assert client.post("/api/budgets", json={"title": "Orçamento de OUTRA empresa", "client_name": "Cliente Alheio SEGREDO"}, headers=other["headers"]).status_code == 200
    d = _make_demo(client, owner); h = _auth(_login(client, d).json()["access_token"])
    # a demo começa vazia e não vê nada de outras contas
    for path in ("/api/budgets", "/api/clients", "/api/appointments", "/api/service-orders", "/api/proposals", "/api/expenses", "/api/invoices"):
        r = client.get(path, headers=h)
        assert r.status_code == 200 and "SEGREDO" not in r.text and "OUTRA empresa" not in r.text, path
    r = client.post("/api/budgets", json={"title": "Orçamento Demo", "client_name": "Cliente Fictício", "client_phone": "910000000",
                    "items": [{"category": "Cabos", "name": "Cabo 3x2.5", "unit": "m", "quantity": 20, "unit_cost": 1.5, "margin": 0.6}]}, headers=h)
    assert r.status_code == 200, r.text
    bid = r.json()["id"]
    assert client.post("/api/calculate-budget", json={"title": "C", "client_name": "C", "items": [{"category": "Cabos", "name": "Cabo", "unit": "m", "quantity": 5, "unit_cost": 1, "margin": 0.5}]}, headers=h).status_code == 200
    assert client.post(f"/api/budgets/{bid}/generate-proposals", json={}, headers=h).status_code == 200
    props = client.get("/api/proposals", headers=h).json()
    props = props if isinstance(props, list) else props.get("proposals", [])
    assert props and all(p.get("company_id", d["company_id"]) == d["company_id"] for p in props)
    assert client.post(f"/api/proposals/{props[0]['id']}/sign-link", json={}, headers=h).status_code == 200      # assinatura/PDF do cliente final
    assert client.post("/api/appointments", json={"title": "Visita", "client_name": "Cliente Fictício", "date": "2026-12-20", "time_start": "09:00", "time_end": "10:00"}, headers=h).status_code == 200
    assert "Visita" in client.get("/api/appointments", headers=h).text
    assert client.post("/api/service-orders", json={"client_name": "Cliente Fictício", "email": "c@exemplo.com", "phone": "910000000",
                       "address": "Rua Fictícia 1", "description": "Avaria", "service_type": "eletricidade"}, headers=h).status_code in (200, 201)
    # tudo gravado só na empresa da demo
    assert _db(lambda x: x.budgets.count_documents({"company_id": d["company_id"]})) >= 1
    assert "Orçamento Demo" not in client.get("/api/budgets", headers=other["headers"]).text


# ── os 8 módulos: demo autorizada, limites, falha clara, isolamento ───────────
@pytest.mark.parametrize("module", PRICED)
def test_priced_modules_work_in_a_real_ai_demo_and_stop_at_the_ceiling(client, owner, clean_env, module):
    d, h = _demo_ai(client, owner, clean_env)
    LLMSpy.calls = 0
    r = AI_CALLS[module](client, h)
    assert r.status_code not in (401, 402, 403, 413, 429, 503), (module, r.status_code, r.text[:120])
    assert LLMSpy.calls >= 1                                       # chegou ao «fornecedor» (FALSO neste teste; não é chamada ao vivo)
    reg = _db(lambda x: x.demo_tenants.find_one({"_id": d["demo_id"]}))
    assert reg["ai_calls"] == 1 and 0 < reg["ai_cost_est_eur"] <= 0.15       # reservou o PIOR caso, não a média


def test_cfo_reaches_the_gate_and_reserves_its_larger_worst_case(client, owner, clean_env):
    d, h = _demo_ai(client, owner, clean_env)
    r = AI_CALLS["cfo_ia"](client, h)
    assert r.status_code == 400 and "extrato" in r.json()["detail"]       # sem extrato não chega ao fornecedor (demo começa vazia)
    reg = _db(lambda x: x.demo_tenants.find_one({"_id": d["demo_id"]}))
    assert reg["ai_calls"] == 1 and 0.2 < reg["ai_cost_est_eur"] <= 0.35  # contexto até 100 000 tokens a 2,50 $/M + 4096 de saída a 15 $/M


@pytest.mark.parametrize("module", UNPRICED)
def test_modules_without_tariff_are_refused_with_a_clear_reason(client, owner, clean_env, module):
    import ai_telemetry
    clean_env.delitem(ai_telemetry.TARIFF_USD_PER_1K, {"orcamentos_ia": "gpt-5.2", "cfo_ia": "gpt-5.4"}[module])
    d, h = _demo_ai(client, owner, clean_env)
    LLMSpy.calls = 0
    r = AI_CALLS[module](client, h)
    assert r.status_code == 503 and "tarifa" in r.json()["detail"] and LLMSpy.calls == 0
    assert _db(lambda x: x.demo_tenants.find_one({"_id": d["demo_id"]}))["ai_calls"] == 0


def test_input_size_ceilings_and_missing_length_fail_closed(client, owner, clean_env):
    d, h = _demo_ai(client, owner, clean_env)
    LLMSpy.calls = 0
    big_json = client.post("/api/contabilista/chat", json={"session_id": "s", "message": "x" * 40_000}, headers=h)
    assert big_json.status_code == 413 and LLMSpy.calls == 0
    big_file = client.post("/api/expenses/extract", files={"file": ("f.png", b"\x89PNG" + b"0" * (1_100_000), "image/png")}, headers=h)
    assert big_file.status_code == 413 and LLMSpy.calls == 0
    small = client.post("/api/contabilista/chat", json={"session_id": "s", "message": "Olá"}, headers=h)
    assert small.status_code == 200
    # sem Content-Length (corpo em pedaços) a demo recusa
    def gen():
        yield b'{"session_id":"s","message":"Ola"}'
    r = client.post("/api/contabilista/chat", content=gen(), headers={**h, "content-type": "application/json"})
    assert r.status_code == 411 and LLMSpy.calls == 1
    assert _db(lambda x: x.demo_tenants.find_one({"_id": d["demo_id"]}))["ai_calls"] == 1      # recusas por tamanho não gastam reserva


def test_cost_ceiling_is_reliable_with_worst_case_reservation(client, owner, clean_env):
    # teto de 0,10 €: um PDF/imagem reserva ~0,13 € no pior caso ⇒ recusado; texto reserva ~0,04 € ⇒ 2 chamadas e para
    d, h = _demo_ai(client, owner, clean_env, DEMO_AI_MAX_COST_EUR_PER_DEMO="0.10")
    LLMSpy.calls = 0
    assert AI_CALLS["despesas_ia"](client, h).status_code == 429 and LLMSpy.calls == 0
    ok = [client.post("/api/contabilista/chat", json={"session_id": "s", "message": "x"}, headers=h).status_code for _ in range(4)]
    assert ok.count(200) == 2 and ok.count(429) == 2 and LLMSpy.calls == 2


def test_provider_calls_in_a_demo_carry_output_and_time_ceilings(client, owner, clean_env, monkeypatch):
    seen = {}

    async def spy(self, message):
        seen["limits"] = ai_limits.DEMO_AI_CALL_LIMITS.get()
        return '{"price": 1}'
    from emergentintegrations.llm import chat as llm_chat
    monkeypatch.setattr(llm_chat.LlmChat, "send_message", spy)
    d, h = _demo_ai(client, owner, clean_env)
    assert client.post("/api/contabilista/chat", json={"session_id": "s", "message": "x"}, headers=h).status_code == 200
    assert seen["limits"] == {"max_output_tokens": 4096, "timeout_s": 60, "max_input_chars": 300000, "max_calls": 1, "used": 0}
    # cliente normal: sem limites impostos pela demo
    seen.clear()
    c = company_with(client, owner, "pro")
    assert client.post("/api/contabilista/chat", json={"session_id": "s", "message": "x"}, headers=c["headers"]).status_code == 200
    assert seen["limits"] is None


def test_compat_layer_applies_ceilings_only_when_the_demo_limits_are_set(monkeypatch):
    import asyncio
    from emergentintegrations.llm import chat as llm_chat
    captured = {}

    class FakeCompletions:
        async def create(self, **kwargs):
            captured["max_tokens"] = kwargs["max_tokens"]
            class M: content = "ok"
            class C: message = M()
            class R: choices = [C()]
            return R()

    class FakeClient:
        def __init__(self, api_key=None, base_url=None, timeout=None, **kw):
            captured["timeout"] = timeout
            class Chat: completions = FakeCompletions()
            self.chat = Chat()
    monkeypatch.setattr(llm_chat, "AsyncOpenAI", FakeClient)
    monkeypatch.setenv("NVIDIA_API_KEY", "k")
    async def run():
        chat = llm_chat.LlmChat(api_key="k", system_message="s")
        return (await chat._request(llm_chat.UserMessage(text="olá"))).choices[0].message.content   # camada real (o fornecedor é substituído por um falso acima)

    def go():
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(run())
        finally:
            loop.close()
    captured.clear(); assert go() == "ok" and captured == {"max_tokens": llm_chat.MAX_OUTPUT_TOKENS, "timeout": None}        # fora de demos: sem teto da demo
    tok = ai_limits.DEMO_AI_CALL_LIMITS.set({"max_output_tokens": 4096, "timeout_s": 60, "max_calls": 1, "used": 0})
    try:
        captured.clear(); assert go() == "ok" and captured == {"max_tokens": 4096, "timeout": 60}
    finally:
        ai_limits.DEMO_AI_CALL_LIMITS.reset(tok)


def test_provider_unavailable_is_a_clear_failure_not_a_fake_result(client, owner, clean_env, monkeypatch):
    from emergentintegrations.llm import chat as llm_chat

    async def boom(self, message):
        raise RuntimeError("provider down")
    monkeypatch.setattr(llm_chat.LlmChat, "send_message", boom)
    d, h = _demo_ai(client, owner, clean_env)
    r = client.post("/api/contabilista/chat", json={"session_id": "s", "message": "x"}, headers=h)
    assert r.status_code == 500 and "IA indisponível" in r.json()["detail"] and "response" not in r.json()


def test_ai_modules_never_expose_other_tenants_data(client, owner, clean_env):
    other = company_with(client, owner, "complete")
    client.post("/api/expenses", json={"description": "Despesa ALHEIA-SEGREDO", "amount": 10, "category": "Outros", "supplier": "Fornecedor Alheio", "date": "2026-12-01"}, headers=other["headers"])
    d, h = _demo_ai(client, owner, clean_env)
    seen = []
    from emergentintegrations.llm import chat as llm_chat
    orig = llm_chat.LlmChat.send_message

    async def spy(self, message):
        seen.append((self.system_message or "") + (message.text or ""))
        return await orig(self, message)
    llm_chat.LlmChat.send_message = spy
    try:
        for m in ("contabilista_ia", "despesas_ia", "faturas_ia"):
            AI_CALLS[m](client, h)
        client.post("/api/expenses/ai-categorize", headers=h)
    finally:
        llm_chat.LlmChat.send_message = orig
    assert seen and not any("ALHEIA-SEGREDO" in s or "Fornecedor Alheio" in s for s in seen)


def test_expiry_still_hard_for_real_ai_demos(client, owner, clean_env):
    import demo_core
    from datetime import datetime, timedelta, timezone
    d, h = _demo_ai(client, owner, clean_env)
    assert client.post("/api/contabilista/chat", json={"session_id": "s", "message": "x"}, headers=h).status_code == 200
    demo_core.set_clock(lambda: datetime.now(timezone.utc) + timedelta(hours=24, seconds=1))
    try:
        r = client.post("/api/contabilista/chat", json={"session_id": "s", "message": "x"}, headers=h)
        assert r.status_code == 401
    finally:
        demo_core.set_clock(None)


def test_provider_call_count_per_authorization_is_capped(monkeypatch):
    import asyncio
    from emergentintegrations.llm import chat as llm_chat

    captured = {}
    class FakeCompletions:
        async def create(self, **kwargs):
            captured["max_tokens"] = kwargs["max_tokens"]
            class M: content = "ok"
            class C: message = M()
            class R: choices = [C()]
            return R()

    class FakeClient:
        def __init__(self, api_key=None, base_url=None, timeout=None, **kw):
            captured["timeout"] = timeout
            class Chat: completions = FakeCompletions()
            self.chat = Chat()
    monkeypatch.setattr(llm_chat, "AsyncOpenAI", FakeClient)
    monkeypatch.setenv("NVIDIA_API_KEY", "k")
    async def run(n):
        out = []
        for _ in range(n):
            chat = llm_chat.LlmChat(api_key="k")
            try:
                out.append((await chat._request(llm_chat.UserMessage(text="x"))).choices[0].message.content)
            except RuntimeError as e:
                out.append(str(e))
        return out
    loop = asyncio.new_event_loop()
    tok = ai_limits.DEMO_AI_CALL_LIMITS.set({"max_output_tokens": 4096, "timeout_s": 60, "max_calls": 3, "used": 0})
    try:
        res = loop.run_until_complete(run(5))
    finally:
        ai_limits.DEMO_AI_CALL_LIMITS.reset(tok); loop.close()
    assert res[:3] == ["ok"] * 3 and all("Limite de chamadas" in r for r in res[3:])


def test_call_plan_covers_every_module_and_flags_unbounded_ones():
    from entitlements import AI_MODULES
    assert set(demo_ai.CALL_PLAN) == set(AI_MODULES)
    costs = {m: demo_ai._worst_case_eur(m) for m in AI_MODULES}
    assert all(costs[m] is not None for m in AI_MODULES)                                   # todos os modelos têm tarifa
    assert all(0 < costs[m] <= 0.15 for m in AI_MODULES if m != "cfo_ia") and 0.2 < costs["cfo_ia"] <= 0.35
    assert costs["analise_bancaria_ia"] > costs["importacao_propostas_ia"]                 # inclui os lotes de categorização


def test_oversized_text_context_is_refused_before_reaching_the_provider(monkeypatch):
    import asyncio
    from emergentintegrations.llm import chat as llm_chat
    monkeypatch.setenv("NVIDIA_API_KEY", "k")
    tok = ai_limits.DEMO_AI_CALL_LIMITS.set({"max_output_tokens": 4096, "timeout_s": 60, "max_input_chars": 300000, "max_calls": 3, "used": 0})
    loop = asyncio.new_event_loop()
    try:
        chat = llm_chat.LlmChat(api_key="k", system_message="s").with_model("openai", "gpt-5.4")
        with pytest.raises(RuntimeError, match="demasiado grande"):
            loop.run_until_complete(chat._request(llm_chat.UserMessage(text="x" * 300_001)))
    finally:
        ai_limits.DEMO_AI_CALL_LIMITS.reset(tok); loop.close()
