"""
Modo NVIDIA da IA real nas demonstrações (explícito, desligado por omissão, falha fechada, sem fallback). Só dados fictícios.
O «fornecedor» é um httpx.MockTransport: NENHUMA chamada de rede nem ao vivo. Chave de teste fictícia.
Executar:  cd backend && python -m pytest tests/test_nvidia_demo.py -q
"""
import io
import json
import logging

import httpx
import pytest

from test_domus_plans_local import (  # noqa: F401
    client, owner, fake_llm, _cleanup_uploads, register, activate, company_with, _db, _auth, AI_CALLS, LLMSpy, server, PNG, _post_file,
)
from test_demo_tenants import _login, _real_clock  # noqa: F401
from test_recovery_and_demo_ai import ENV_OK, _enable, clean_env  # noqa: F401
import ai_limits
import demo_ai
import nvidia_demo
import ocr_local
import emergentintegrations.llm.chat as llm_chat

# Implementações REAIS capturadas na importação (o fixture autouse fake_llm substitui-as durante cada teste).
REAL = {n: llm_chat.LlmChat.__dict__[n] for n in ("send_message", "stream_message", "send_message_multimodal_response")}
FAKE_KEY = "nvapi-TESTE-FICTICIA-0000"
NV_ENV = {"DEMO_AI_PROVIDER": "nvidia", "NVIDIA_API_KEY": FAKE_KEY, "NVIDIA_DEMO_MODEL": "nvidia/modelo-ficticio-de-teste",
          "NVIDIA_DEMO_COST_BASIS": "trial_credits"}
GOOD = {"choices": [{"message": {"role": "assistant", "content": '{"price": 10, "supplier": "Fornecedor Ficticio", "lines": [], "items": []}'}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 12, "completion_tokens": 8}}
SEEN = []


@pytest.fixture(autouse=True)
def _few_demos():
    _db(lambda x: x.demo_tenants.delete_many({}))
    _db(lambda x: x.ai_usage_events.delete_many({}))
    yield


@pytest.fixture
def nv(monkeypatch, clean_env):
    """Modo NVIDIA ativo com transporte falso; qualquer chamada a OpenAI/Gemini rebenta o teste."""
    SEEN.clear()
    for k in ("DEMO_AI_PROVIDER", "NVIDIA_API_KEY", "NVIDIA_DEMO_MODEL", "NVIDIA_DEMO_COST_BASIS", "NVIDIA_DEMO_USD_PER_1M_INPUT", "NVIDIA_DEMO_USD_PER_1M_OUTPUT"):
        monkeypatch.delenv(k, raising=False)
    for n, f in REAL.items():
        monkeypatch.setattr(llm_chat.LlmChat, n, f)

    def boom(*a, **k):
        raise AssertionError("OpenAI/Gemini NÃO podem ser usados no modo NVIDIA")
    monkeypatch.setattr(llm_chat, "AsyncOpenAI", boom)
    monkeypatch.setattr(llm_chat.genai, "Client", boom)
    state = {"handler": lambda req: httpx.Response(200, json=GOOD)}

    def handle(req: httpx.Request):
        SEEN.append(req)
        return state["handler"](req)
    monkeypatch.setattr(nvidia_demo, "_transport", httpx.MockTransport(handle))
    _enable(monkeypatch, **{"DEMO_AI_MAX_CALLS_PER_DEMO": "30", "DEMO_AI_MAX_COST_EUR_PER_DEMO": "1.00", "DEMO_AI_GLOBAL_DAILY_CALLS": "200", **NV_ENV})
    return state


def _demo(client, owner, ai_real=True):
    d = client.post("/api/superadmin/demos", json={"ai_real": ai_real}, headers=owner).json(); client.cookies.clear()
    return d, _auth(_login(client, d).json()["access_token"])


def _text_pdf(lines=("Fatura FT 2026/001 Fornecedor Ficticio Lda NIF 500000000", "Cabo 3x2.5 20 m Total 160,00 EUR IVA 23%")):
    from reportlab.pdfgen import canvas
    buf = io.BytesIO(); c = canvas.Canvas(buf)
    for i, t in enumerate(lines):
        c.drawString(72, 760 - 20 * i, t)
    c.save()
    return buf.getvalue()


def _blank_pdf():
    from reportlab.pdfgen import canvas
    buf = io.BytesIO(); c = canvas.Canvas(buf); c.rect(50, 50, 100, 100); c.save()
    return buf.getvalue()


# ── configuração: desligado por omissão e falha fechada ───────────────────────
def test_off_by_default_and_incomplete_config_never_falls_back(monkeypatch, clean_env):
    for k in NV_ENV:
        monkeypatch.delenv(k, raising=False)
    assert nvidia_demo.requested() is False and nvidia_demo.config() is None and nvidia_demo.status() == {"requested": False}
    _enable(monkeypatch, **{"DEMO_AI_MAX_CALLS_PER_DEMO": "5", "DEMO_AI_MAX_COST_EUR_PER_DEMO": "1.00", "DEMO_AI_GLOBAL_DAILY_CALLS": "20"})
    assert demo_ai.config() is not None and demo_ai.status()["provider"] == "default"       # comportamento anterior intacto
    monkeypatch.setenv("DEMO_AI_PROVIDER", "nvidia")                                           # pedido mas incompleto ⇒ DESLIGADO (não recai nos outros)
    assert demo_ai.config() is None and demo_ai.status()["real_ai_available"] is False
    st = nvidia_demo.status()
    assert st["ready"] is False and set(st["missing_or_invalid"]) >= {"NVIDIA_API_KEY", "NVIDIA_DEMO_COST_BASIS"}
    monkeypatch.setenv("NVIDIA_API_KEY", FAKE_KEY); monkeypatch.setenv("NVIDIA_DEMO_MODEL", "nvidia/x"); monkeypatch.setenv("NVIDIA_DEMO_COST_BASIS", "tariff")
    assert nvidia_demo.config() is None                                                         # «tariff» sem tarifas ⇒ inválido
    monkeypatch.setenv("NVIDIA_DEMO_USD_PER_1M_INPUT", "1"); monkeypatch.setenv("NVIDIA_DEMO_USD_PER_1M_OUTPUT", "2")
    assert nvidia_demo.config()["basis"] == "tariff" and demo_ai.config() is not None
    for bad in ("tem espaço", "a\nb", ""):
        monkeypatch.setenv("NVIDIA_API_KEY", bad); assert nvidia_demo.config() is None
    monkeypatch.setenv("NVIDIA_API_KEY", FAKE_KEY); monkeypatch.setenv("NVIDIA_DEMO_MODEL", "mau modelo;rm")
    assert nvidia_demo.config() is None
    assert FAKE_KEY not in json.dumps(nvidia_demo.status()) and FAKE_KEY not in json.dumps(demo_ai.status())


def test_default_model_is_the_documented_ultra_id(monkeypatch, clean_env):
    for k in NV_ENV:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("DEMO_AI_PROVIDER", "nvidia"); monkeypatch.setenv("NVIDIA_API_KEY", FAKE_KEY); monkeypatch.setenv("NVIDIA_DEMO_COST_BASIS", "trial_credits")
    assert nvidia_demo.config()["model"] == "nvidia/nemotron-3-ultra-550b-a55b"


def test_endpoint_is_fixed_and_not_configurable(monkeypatch):
    monkeypatch.setenv("NVIDIA_BASE_URL", "https://evil.example.test/v1"); monkeypatch.setenv("OPENAI_BASE_URL", "https://evil.example.test/v1")
    assert nvidia_demo.API_URL.startswith("https://integrate.api.nvidia.com/") and "evil" not in nvidia_demo.API_URL


# ── validação de respostas (unidade) ──────────────────────────────────────────
@pytest.mark.parametrize("payload", [None, [], {}, {"choices": []}, {"choices": [None]}, {"choices": [{"message": None}]}, {"choices": [{"message": {"content": ""}}]},
                                     {"choices": [{"message": {"content": "   "}}]}, {"choices": [{"message": {"content": 5}}]},
                                     {"choices": [{"message": {"content": "parcial"}, "finish_reason": "length"}]}])
def test_invalid_responses_are_rejected(payload):
    with pytest.raises(nvidia_demo.NvidiaError):
        nvidia_demo.validate_response(payload)


def test_valid_response_and_usage_parsing():
    text, usage = nvidia_demo.validate_response(GOOD)
    assert text.startswith("{") and usage == {"prompt_tokens": 12, "completion_tokens": 8}
    assert nvidia_demo.validate_response({"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": -1, "completion_tokens": "x"}})[1] == {"prompt_tokens": None, "completion_tokens": None}


# ── texto local de documentos: o modelo nunca recebe binário ──────────────────
NO_OCR = {"images": False, "scanned_pdf": False}
HAS_OCR = ocr_local.available()["scanned_pdf"]
needs_ocr = pytest.mark.skipif(not HAS_OCR, reason="tesseract/pypdfium2 não instalados neste ambiente")


def _invoice_png():
    from PIL import Image, ImageDraw, ImageFont
    f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 28)
    img = Image.new("RGB", (1100, 300), "white"); d = ImageDraw.Draw(img)
    for i, t in enumerate(["Fatura FT 2026/001  Fornecedor Ficticio Lda  NIF 500000000", "Descrição: Instalação de cabo 3x2.5 (20 m)", "Total 160,00 EUR   IVA 23%"]):
        d.text((30, 40 + 60 * i), t, font=f, fill="black")
    buf = io.BytesIO(); img.save(buf, format="PNG")
    return buf.getvalue()


def _scanned_pdf():
    from PIL import Image
    buf = io.BytesIO(); Image.open(io.BytesIO(_invoice_png())).save(buf, format="PDF")
    return buf.getvalue()


def test_pdf_text_is_extracted_locally_without_ocr(tmp_path, monkeypatch):
    monkeypatch.setattr(ocr_local, "available", lambda: NO_OCR)
    ok = tmp_path / "a.pdf"; ok.write_bytes(_text_pdf())
    text, origin = nvidia_demo.extract_document_text(str(ok), "application/pdf")
    assert origin == "pdf_text" and "Fornecedor Ficticio" in text and "160,00" in text


def test_without_ocr_installed_images_and_scanned_pdfs_are_refused_clearly(tmp_path, monkeypatch):
    monkeypatch.setattr(ocr_local, "available", lambda: NO_OCR)
    bad, img = tmp_path / "b.pdf", tmp_path / "c.png"
    bad.write_bytes(_blank_pdf()); img.write_bytes(PNG)
    with pytest.raises(nvidia_demo.NvidiaError, match="não está instalado"):
        nvidia_demo.extract_document_text(str(bad), "application/pdf")
    with pytest.raises(nvidia_demo.NvidiaError, match="não está instalado"):
        nvidia_demo.extract_document_text(str(img), "image/png")
    z = tmp_path / "d.zip"; z.write_bytes(b"PK\x03\x04" + b"0" * 64)
    with pytest.raises(nvidia_demo.NvidiaError, match="Formato"):
        nvidia_demo.extract_document_text(str(z), "application/zip")


@needs_ocr
def test_ocr_reads_images_and_scanned_pdfs_into_text_only(tmp_path):
    img, pdf = tmp_path / "f.png", tmp_path / "f.pdf"
    img.write_bytes(_invoice_png()); pdf.write_bytes(_scanned_pdf())
    t1, o1 = nvidia_demo.extract_document_text(str(img), "image/png")
    t2, o2 = nvidia_demo.extract_document_text(str(pdf), "application/pdf")
    assert (o1, o2) == ("ocr_image", "ocr_pdf")
    for t in (t1, t2):
        assert "Fornecedor" in t and "160,00" in t and isinstance(t, str)


# ── os 8 módulos em NVIDIA: fluxo completo, sem OpenAI/Gemini, sem binário ────
TEXT_MODULES = ["contabilista_ia", "orcamentos_ia"]
PDF_CALLS = {
    "despesas_ia": lambda c, h: _post_file(c, "/api/expenses/extract", "f.pdf", _text_pdf(), "application/pdf", h),
    "faturas_ia": lambda c, h: _post_file(c, "/api/invoices/extract", "f.pdf", _text_pdf(), "application/pdf", h),
    "analise_bancaria_ia": lambda c, h: _post_file(c, "/api/bank-analysis/upload", "e.pdf", _text_pdf(("Extrato bancario fictício Banco Ficticio", "01-12-2026 Pagamento Fornecedor Ficticio -160,00 EUR saldo 840,00")), "application/pdf", h),
    "importacao_propostas_ia": lambda c, h: _post_file(c, "/api/proposal-import/extract", "p.pdf", _text_pdf(("Proposta Pintura de sala fictícia", "Pintura 40 m2 160,00 EUR")), "application/pdf", h),
    "importacao_faturas_stock_ia": lambda c, h: _post_file(c, "/api/materials/import-invoice/extract", "f.pdf", _text_pdf(), "application/pdf", h),
}
IMAGE_CALLS = {
    "despesas_ia": lambda c, h: _post_file(c, "/api/expenses/extract", "f.png", PNG, "image/png", h),
    "faturas_ia": lambda c, h: _post_file(c, "/api/invoices/extract", "f.png", PNG, "image/png", h),
    "importacao_faturas_stock_ia": lambda c, h: _post_file(c, "/api/materials/import-invoice/extract", "f.png", PNG, "image/png", h),
}


@pytest.mark.parametrize("module", TEXT_MODULES + sorted(PDF_CALLS))
def test_each_module_reaches_nvidia_only_with_text(client, owner, nv, module):
    d, h = _demo(client, owner)
    call = AI_CALLS[module] if module in TEXT_MODULES else PDF_CALLS[module]
    LLMSpy.calls = 0
    r = call(client, h)
    assert r.status_code not in (401, 402, 403, 413, 429, 503), (module, r.status_code, r.text[:200])
    if module == "analise_bancaria_ia":          # o extrato é processado em segundo plano (mesmo contexto da demo): esperar pelo pedido
        import time
        for _ in range(100):
            if SEEN:
                break
            time.sleep(0.05)
    assert len(SEEN) >= 1 and LLMSpy.calls == 0
    for req in SEEN:
        assert req.url.host == "integrate.api.nvidia.com" and req.url.path == "/v1/chat/completions" and req.method == "POST"
        assert req.headers["authorization"] == f"Bearer {FAKE_KEY}"
        body = json.loads(req.content)
        assert body["model"] == NV_ENV["NVIDIA_DEMO_MODEL"] and body["max_tokens"] == ai_limits.DEMO_MAX_OUTPUT_TOKENS and body["stream"] is False
        assert body["chat_template_kwargs"] == {"enable_thinking": False} and set(body) <= {"model", "messages", "temperature", "top_p", "max_tokens", "seed", "stream", "stop", "chat_template_kwargs"}
        assert all(isinstance(m["content"], str) and m["role"] in ("system", "context", "user", "assistant") for m in body["messages"])             # só texto, nunca partes binárias/imagens
        assert "%PDF" not in req.content.decode() and "data:image" not in req.content.decode()
    if module in PDF_CALLS:
        assert "Fornecedor Ficticio" in json.loads(SEEN[0].content)["messages"][-1]["content"] or "Pintura" in json.loads(SEEN[0].content)["messages"][-1]["content"] or "Extrato" in json.loads(SEEN[0].content)["messages"][-1]["content"]
    reg = _db(lambda x: x.demo_tenants.find_one({"_id": d["demo_id"]}))
    assert reg["ai_calls"] == 1 and reg["ai_cost_est_eur"] == 0.0                         # trial_credits: teto = nº de chamadas; € não somado


@pytest.mark.parametrize("module", sorted(IMAGE_CALLS))
def test_images_without_local_ocr_are_refused_before_any_request(client, owner, nv, monkeypatch, module):
    monkeypatch.setattr(ocr_local, "available", lambda: NO_OCR)
    d, h = _demo(client, owner)
    r = IMAGE_CALLS[module](client, h)
    assert len(SEEN) == 0 and LLMSpy.calls == 0                                          # nada enviado à NVIDIA nem a outro fornecedor
    assert "OCR" in r.text and "instalado" in r.text                                      # recusa clara; nenhum resultado inventado


def test_scanned_pdf_without_ocr_is_refused_without_request(client, owner, nv, monkeypatch):
    monkeypatch.setattr(ocr_local, "available", lambda: NO_OCR)
    d, h = _demo(client, owner)
    r = _post_file(client, "/api/invoices/extract", "f.pdf", _blank_pdf(), "application/pdf", h)
    assert len(SEEN) == 0 and LLMSpy.calls == 0 and "OCR" in r.text


@needs_ocr
@pytest.mark.parametrize("module", sorted(IMAGE_CALLS))
def test_image_modules_send_only_ocr_text_to_nvidia(client, owner, nv, module):
    png = _invoice_png()
    d, h = _demo(client, owner)
    url = {"despesas_ia": "/api/expenses/extract", "faturas_ia": "/api/invoices/extract", "importacao_faturas_stock_ia": "/api/materials/import-invoice/extract"}[module]
    r = _post_file(client, url, "f.png", png, "image/png", h)
    assert r.status_code not in (401, 402, 403, 413, 429, 503) and len(SEEN) == 1 and LLMSpy.calls == 0
    raw = SEEN[0].content
    body = json.loads(raw)
    assert all(isinstance(m["content"], str) for m in body["messages"])
    assert "Fornecedor" in body["messages"][-1]["content"] and "OCR" in body["messages"][-1]["content"]
    assert b"\x89PNG" not in raw and b"PNG" not in raw and "base64" not in raw.decode() and "data:image" not in raw.decode()


@needs_ocr
def test_scanned_pdf_reaches_nvidia_as_text_only(client, owner, nv):
    d, h = _demo(client, owner)
    r = _post_file(client, "/api/invoices/extract", "f.pdf", _scanned_pdf(), "application/pdf", h)
    assert r.status_code not in (401, 402, 403, 413, 429, 503) and len(SEEN) == 1
    raw = SEEN[0].content.decode()
    assert "160,00" in raw and "%PDF" not in raw and "base64" not in raw


def test_cfo_runs_on_nvidia_with_server_built_context_only(client, owner, nv):
    d, h = _demo(client, owner)
    r = AI_CALLS["cfo_ia"](client, h)
    assert r.status_code == 400 and "extrato" in r.json()["detail"] and len(SEEN) == 0     # sem extrato nem chega ao fornecedor (como antes)
    # com o contexto mínimo montado, o CFO usa o mesmo caminho de texto/NVIDIA (stream_message → resposta única)
    import cfo_virtual
    chunks = []

    async def go():
        with_lim = {"max_output_tokens": 4096, "timeout_s": 60, "max_input_chars": 300000, "max_calls": 1, "used": 0, "provider": "nvidia", "module": "cfo_ia"}
        tok = ai_limits.DEMO_AI_CALL_LIMITS.set(with_lim)
        try:
            return await cfo_virtual._run_llm_json("Responde JSON", "Contexto fictício")
        finally:
            ai_limits.DEMO_AI_CALL_LIMITS.reset(tok)
    import asyncio
    out = asyncio.new_event_loop().run_until_complete(go())
    assert isinstance(out, dict) and len(SEEN) == 1 and json.loads(SEEN[0].content)["messages"][-1]["content"] == "Contexto fictício"


# ── falhas do fornecedor: erro claro, sem fallback, sem segredos ──────────────
@pytest.mark.parametrize("status", [401, 402, 403, 404, 422, 429, 500, 503])
def test_provider_errors_are_clear_and_never_fall_back(client, owner, nv, caplog, status):
    nv["handler"] = lambda req: httpx.Response(status, text=f"corpo-com-segredo {FAKE_KEY} Bearer {FAKE_KEY}")
    d, h = _demo(client, owner)
    caplog.set_level(logging.DEBUG)
    r = AI_CALLS["contabilista_ia"](client, h)
    assert r.status_code >= 400 and LLMSpy.calls == 0 and len(SEEN) == 1               # uma só tentativa, sem retentativas nem outro fornecedor
    assert FAKE_KEY not in r.text and "corpo-com-segredo" not in r.text
    assert FAKE_KEY not in caplog.text and "corpo-com-segredo" not in caplog.text


@pytest.mark.parametrize("bad", [httpx.Response(200, text="não é json"), httpx.Response(200, json={"choices": []}),
                                 httpx.Response(200, json={"choices": [{"message": {"content": ""}}]}),
                                 httpx.Response(200, json={"choices": [{"message": {"content": "cortado"}, "finish_reason": "length"}]})])
def test_invalid_provider_payloads_fail_closed(client, owner, nv, bad):
    nv["handler"] = lambda req: bad
    d, h = _demo(client, owner)
    r = AI_CALLS["contabilista_ia"](client, h)
    assert r.status_code >= 400 and LLMSpy.calls == 0 and len(SEEN) == 1
    assert _db(lambda x: x.contabilista_chats.count_documents({"response": {"$in": ["", "cortado"]}})) == 0


def test_timeout_is_enforced_and_safe(client, owner, nv, caplog):
    def slow(req):
        raise httpx.ReadTimeout(f"timeout {FAKE_KEY}", request=req)
    nv["handler"] = slow
    d, h = _demo(client, owner)
    caplog.set_level(logging.DEBUG)
    r = AI_CALLS["contabilista_ia"](client, h)
    assert r.status_code >= 400 and "a tempo" in r.text and FAKE_KEY not in r.text and FAKE_KEY not in caplog.text and len(SEEN) == 1


def test_request_timeout_value_comes_from_demo_limits(monkeypatch, nv):
    captured = {}
    orig = httpx.AsyncClient

    class Spy(orig):
        def __init__(self, *a, **k):
            captured["timeout"] = k.get("timeout"); captured["redirects"] = k.get("follow_redirects"); super().__init__(*a, **k)
    monkeypatch.setattr(nvidia_demo.httpx, "AsyncClient", Spy)
    import asyncio
    lim = {"max_output_tokens": 4096, "timeout_s": ai_limits.DEMO_CALL_TIMEOUT_S}
    assert asyncio.new_event_loop().run_until_complete(nvidia_demo.complete("s", "u", lim)).startswith("{")
    assert captured["timeout"].read == ai_limits.DEMO_CALL_TIMEOUT_S and captured["redirects"] is False


# ── custo/quota, teto de chamadas, autorização, 24 h, sem checkout ────────────
def test_tariff_basis_reserves_worst_case_and_enforces_the_one_euro_ceiling(client, owner, nv, monkeypatch):
    monkeypatch.setenv("NVIDIA_DEMO_COST_BASIS", "tariff"); monkeypatch.setenv("NVIDIA_DEMO_USD_PER_1M_INPUT", "1.00"); monkeypatch.setenv("NVIDIA_DEMO_USD_PER_1M_OUTPUT", "2.00")
    d, h = _demo(client, owner)
    assert AI_CALLS["contabilista_ia"](client, h).status_code == 200
    reg = _db(lambda x: x.demo_tenants.find_one({"_id": d["demo_id"]}))
    expected = nvidia_demo.cost_eur(demo_ai.WORST_PROMPT_TOKENS["text"], ai_limits.DEMO_MAX_OUTPUT_TOKENS)
    assert reg["ai_cost_est_eur"] == pytest.approx(expected) and 0 < expected < 0.1
    monkeypatch.setenv("NVIDIA_DEMO_USD_PER_1M_INPUT", "40"); monkeypatch.setenv("NVIDIA_DEMO_USD_PER_1M_OUTPUT", "80")     # tarifa cara ⇒ teto de 1 € trava
    codes = [AI_CALLS["contabilista_ia"](client, h).status_code for _ in range(8)]
    assert 429 in codes and _db(lambda x: x.demo_tenants.find_one({"_id": d["demo_id"]}))["ai_cost_est_eur"] <= 1.0 + 1e-9


def test_trial_credits_cap_is_the_call_count_and_cost_is_unknown_not_zero(client, owner, nv, monkeypatch):
    monkeypatch.setenv("DEMO_AI_MAX_CALLS_PER_DEMO", "2")
    d, h = _demo(client, owner)
    codes = [AI_CALLS["contabilista_ia"](client, h).status_code for _ in range(4)]
    assert codes.count(200) == 2 and codes.count(429) == 2 and len(SEEN) == 2
    ev = _db(lambda x: x.ai_usage_events.find({"company_id": d["company_id"], "outcome": "allowed"}, {"_id": 0}).to_list(10))
    assert ev and all(e["provider"] == "nvidia" and e["model"] == NV_ENV["NVIDIA_DEMO_MODEL"] and e["cost_eur"] is None and e["cost_status"] == "unknown" for e in ev)


def test_only_authorized_demos_use_nvidia_and_unauthorized_ones_do_not_call_anything(client, owner, nv):
    d, h = _demo(client, owner, ai_real=False)
    r = AI_CALLS["contabilista_ia"](client, h)
    assert r.status_code == 503 and len(SEEN) == 0 and LLMSpy.calls == 0


def test_incomplete_nvidia_config_blocks_demos_instead_of_using_other_providers(client, owner, nv, monkeypatch):
    d, h = _demo(client, owner)
    monkeypatch.delenv("NVIDIA_API_KEY")
    r = AI_CALLS["contabilista_ia"](client, h)
    assert r.status_code == 503 and len(SEEN) == 0 and LLMSpy.calls == 0


def test_paid_flows_are_untouched_by_nvidia_mode(client, owner, nv, monkeypatch):
    for n in ("send_message", "stream_message", "send_message_multimodal_response"):     # volta o «fornecedor» falso dos fluxos pagos
        pass
    c = company_with(client, owner, "complete")
    called = {"n": 0}

    async def paid_send(self, message):
        called["n"] += 1
        assert self._nvidia_limits() is None                                          # ContextVar de demo ausente ⇒ caminho normal
        return "resposta normal"
    monkeypatch.setattr(llm_chat.LlmChat, "send_message", paid_send)
    monkeypatch.setenv("EMERGENT_LLM_KEY", "chave-ficticia-nao-usada")
    r = AI_CALLS["contabilista_ia"](client, c["headers"])
    assert r.status_code == 200 and called["n"] == 1 and len(SEEN) == 0


def test_llm_key_marker_is_only_used_inside_nvidia_demo_context(monkeypatch):
    monkeypatch.setenv("EMERGENT_LLM_KEY", "k-real-ficticia")
    assert ai_limits.llm_key() == "k-real-ficticia"
    tok = ai_limits.DEMO_AI_CALL_LIMITS.set({"provider": "nvidia"})
    try:
        assert ai_limits.llm_key() == ai_limits.NVIDIA_PLACEHOLDER_KEY and "k-real" not in ai_limits.llm_key()
    finally:
        ai_limits.DEMO_AI_CALL_LIMITS.reset(tok)
    tok = ai_limits.DEMO_AI_CALL_LIMITS.set({"max_calls": 1})
    try:
        assert ai_limits.llm_key() == "k-real-ficticia"
    finally:
        ai_limits.DEMO_AI_CALL_LIMITS.reset(tok)


def test_demo_rules_unchanged_no_checkout_and_24h_hard_expiry(client, owner, nv):
    d, h = _demo(client, owner)
    assert client.post("/api/billing/create-checkout-session", json={"plan_id": "pro"}, headers=h).json().get("code", "") == "demo_no_purchase" or client.post("/api/billing/create-checkout-session", json={"plan_id": "pro"}, headers=h).status_code == 403
    assert d["ai_real"] is True
    reg = _db(lambda x: x.demo_tenants.find_one({"_id": d["demo_id"]}))
    from datetime import datetime
    assert 23.5 * 3600 < (datetime.fromisoformat(reg["expires_at"]) - datetime.fromisoformat(reg["created_at"])).total_seconds() <= 24.01 * 3600
