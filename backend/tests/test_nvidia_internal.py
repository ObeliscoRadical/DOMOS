"""
Modo NVIDIA INTERNO (teste do operador): todas as chamadas de IA de contas autorizadas vão (só) para a NVIDIA.
Desligado por omissão; lista de contas obrigatória; demos e contas fora da lista nunca entram; os planos/módulos continuam decididos pelo servidor.
«Fornecedor» = httpx.MockTransport (sem rede). Chave de teste fictícia. Executar:  cd backend && python -m pytest tests/test_nvidia_internal.py -q
"""
import json

import httpx
import pytest

from test_domus_plans_local import (  # noqa: F401
    client, owner, fake_llm, _cleanup_uploads, register, activate, company_with, _db, _auth, AI_CALLS, LLMSpy, server, _post_file,
)
from test_recovery_and_demo_ai import clean_env  # noqa: F401
from test_nvidia_demo import REAL, GOOD, FAKE_KEY, SEEN, PDF_CALLS, TEXT_MODULES, _demo, _few_demos  # noqa: F401
import nvidia_demo
import nvidia_internal
import emergentintegrations.llm.chat as llm_chat

MODEL = "nvidia/modelo-interno-de-teste"
ENV_KEYS = ("NVIDIA_INTERNAL_ENABLED", "NVIDIA_API_KEY", "NVIDIA_INTERNAL_COMPANY_IDS", "NVIDIA_INTERNAL_EMAILS", "NVIDIA_INTERNAL_MODEL",
            "NVIDIA_INTERNAL_MAX_OUTPUT_TOKENS", "NVIDIA_INTERNAL_TIMEOUT_S", "NVIDIA_INTERNAL_MAX_CALLS_PER_REQUEST", "NVIDIA_INTERNAL_DAILY_CALLS",
            "DEMO_AI_PROVIDER", "NVIDIA_DEMO_MODEL")


@pytest.fixture
def nvi(monkeypatch):
    """Transporte NVIDIA falso; o fornecedor «normal» continua o fake_llm (conta quantas vezes é usado)."""
    SEEN.clear()
    nvidia_internal.reset_for_tests()
    for k in ENV_KEYS:
        monkeypatch.delenv(k, raising=False)
    for n, f in REAL.items():          # a camada real (chat.py) é que decide o fornecedor; OpenAI/Gemini só se chegarem a ser chamados
        monkeypatch.setattr(llm_chat.LlmChat, n, f)
    state = {"handler": lambda req: httpx.Response(200, json=GOOD), "openai": 0}

    def handle(req):
        SEEN.append(req)
        return state["handler"](req)
    monkeypatch.setattr(nvidia_demo, "_transport", httpx.MockTransport(handle))

    def boom(*a, **k):
        state["openai"] += 1
        raise AssertionError("OpenAI/Gemini não podem ser usados por uma conta do modo interno")
    monkeypatch.setattr(llm_chat, "AsyncOpenAI", boom)
    monkeypatch.setattr(llm_chat.genai, "Client", boom)
    state["env"] = monkeypatch
    return state


def _on(nvi, company_ids="", emails="", **extra):
    mp = nvi["env"]
    mp.setenv("NVIDIA_INTERNAL_ENABLED", "true"); mp.setenv("NVIDIA_API_KEY", FAKE_KEY); mp.setenv("NVIDIA_INTERNAL_MODEL", MODEL)
    if company_ids:
        mp.setenv("NVIDIA_INTERNAL_COMPANY_IDS", company_ids)
    if emails:
        mp.setenv("NVIDIA_INTERNAL_EMAILS", emails)
    for k, v in extra.items():
        mp.setenv(k, v)


def test_off_by_default_and_needs_key_and_an_account_list(nvi):
    assert nvidia_internal.config() is None and nvidia_internal.status() == {"requested": False}
    mp = nvi["env"]
    mp.setenv("NVIDIA_INTERNAL_ENABLED", "true")
    assert nvidia_internal.config() is None and nvidia_internal.status()["ready"] is False
    mp.setenv("NVIDIA_API_KEY", FAKE_KEY)
    assert nvidia_internal.config() is None                                 # sem lista de contas NUNCA liga (não há «todos»)
    assert set(nvidia_internal.status()["missing_or_invalid"]) == {"NVIDIA_INTERNAL_COMPANY_IDS|NVIDIA_INTERNAL_EMAILS"}
    mp.setenv("NVIDIA_INTERNAL_COMPANY_IDS", "abc")
    cfg = nvidia_internal.config()
    assert cfg["model"] == "nvidia/nemotron-3-ultra-550b-a55b" and cfg["basis"] == "trial_credits"
    mp.setenv("NVIDIA_INTERNAL_MODEL", "mau modelo;rm")
    assert nvidia_internal.config() is None
    mp.setenv("NVIDIA_INTERNAL_MODEL", MODEL)
    for bad in ("tem espaço", "a\nb"):
        mp.setenv("NVIDIA_API_KEY", bad); assert nvidia_internal.config() is None
    mp.setenv("NVIDIA_API_KEY", FAKE_KEY)
    assert FAKE_KEY not in json.dumps(nvidia_internal.status()) and "abc" not in json.dumps(nvidia_internal.status())
    mp.setenv("NVIDIA_INTERNAL_MAX_OUTPUT_TOKENS", "999999"); mp.setenv("NVIDIA_INTERNAL_MAX_CALLS_PER_REQUEST", "500")
    c = nvidia_internal.config()
    assert c["max_output_tokens"] == 4096 and c["max_calls"] == 8                 # acima do teto ⇒ valor por omissão (nunca o inválido)


@pytest.mark.parametrize("module", TEXT_MODULES + sorted(PDF_CALLS))
def test_every_ai_module_of_an_authorized_company_goes_only_to_nvidia(client, owner, nvi, module):
    c = company_with(client, owner, "complete")
    _on(nvi, company_ids=c["company_id"])
    call = AI_CALLS[module] if module in TEXT_MODULES else PDF_CALLS[module]
    LLMSpy.calls = 0
    r = call(client, c["headers"])
    assert r.status_code not in (401, 402, 403, 413, 429, 503), (module, r.status_code, r.text[:200])
    if module == "analise_bancaria_ia":
        import time
        for _ in range(100):
            if SEEN:
                break
            time.sleep(0.05)
    assert len(SEEN) >= 1 and LLMSpy.calls == 0 and nvi["openai"] == 0
    for req in SEEN:
        assert req.url.host == "integrate.api.nvidia.com" and req.headers["authorization"] == f"Bearer {FAKE_KEY}"
        body = json.loads(req.content)
        assert body["model"] == MODEL and body["max_tokens"] == 4096 and body["stream"] is False
        assert all(isinstance(m["content"], str) for m in body["messages"])
        assert "%PDF" not in req.content.decode() and "data:image" not in req.content.decode()


def test_accounts_outside_the_list_and_demos_use_the_normal_provider(client, owner, nvi):
    inside, outside = company_with(client, owner, "complete"), company_with(client, owner, "complete")
    _on(nvi, company_ids=inside["company_id"])
    LLMSpy.calls = 0
    r = AI_CALLS["contabilista_ia"](client, outside["headers"])
    assert len(SEEN) == 0                                                  # nada foi para a NVIDIA
    assert nvidia_internal.applies({"company_id": outside["company_id"], "email": outside["email"]}) is False
    assert nvidia_internal.applies({"company_id": inside["company_id"], "is_demo": True}) is False       # demonstração nunca
    assert nvidia_internal.applies({"company_id": inside["company_id"], "email": "x@example.test"}) is True


def test_email_allowlist_works_and_is_case_insensitive(client, owner, nvi):
    c = company_with(client, owner, "complete")
    _on(nvi, emails=c["email"].upper())
    r = AI_CALLS["contabilista_ia"](client, c["headers"])
    assert r.status_code not in (401, 402, 403, 503) and len(SEEN) == 1


def test_plan_gate_is_unchanged_start_only_account_is_still_blocked(client, owner, nvi):
    c = company_with(client, owner, "start")
    _on(nvi, company_ids=c["company_id"])
    r = AI_CALLS["contabilista_ia"](client, c["headers"])
    assert r.status_code in (402, 403) and len(SEEN) == 0                       # o servidor decide o acesso; o modo só troca o fornecedor


def test_nvidia_failure_is_a_clear_error_without_fallback(client, owner, nvi):
    c = company_with(client, owner, "complete")
    _on(nvi, company_ids=c["company_id"])
    nvi["handler"] = lambda req: httpx.Response(401, json={"detail": "segredo-do-fornecedor"})
    r = AI_CALLS["contabilista_ia"](client, c["headers"])
    assert len(SEEN) == 1 and nvi["openai"] == 0 and LLMSpy.calls == 0
    assert FAKE_KEY not in r.text and "segredo-do-fornecedor" not in r.text


def test_daily_cap_per_company_is_enforced(client, owner, nvi):
    c = company_with(client, owner, "complete")
    _on(nvi, company_ids=c["company_id"], NVIDIA_INTERNAL_DAILY_CALLS="2")
    for _ in range(4):
        AI_CALLS["contabilista_ia"](client, c["headers"])
    assert len(SEEN) == 2                                                      # a 3.ª e a 4.ª não chegaram à NVIDIA


def test_internal_mode_does_not_change_demos_or_telemetry_cost_unknown(client, owner, nvi):
    c = company_with(client, owner, "complete")
    _on(nvi, company_ids=c["company_id"])
    _db(lambda x: x.ai_usage_events.delete_many({}))
    AI_CALLS["contabilista_ia"](client, c["headers"])
    ev = _db(lambda x: x.ai_usage_events.find({"company_id": c["company_id"]}).to_list(10))
    assert ev and all(e["provider"] == "nvidia" and e["model"] == MODEL and e["cost_eur"] is None for e in ev)       # custo desconhecido, nunca zero
