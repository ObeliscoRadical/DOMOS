"""
Modo NVIDIA da IA real nas demonstrações: EXPLÍCITO, desligado por omissão, só para demonstrações autorizadas (``ai_real``).

Nada aqui altera os fluxos pagos: o modo só entra em ação quando ``demo_ai.reserve`` marca a chamada com ``provider="nvidia"``
(ContextVar de ``ai_limits``), o que só acontece em demonstrações. Nesse caso NENHUMA chamada vai para OpenAI/Gemini
e NÃO há retorno (fallback) a outro fornecedor: qualquer falha NVIDIA é erro claro.

Ativação (todas as condições, senão desligado e as demos recusam com 503):
  DEMO_AI_PROVIDER=nvidia
  NVIDIA_API_KEY=<segredo no cofre/ambiente; nunca lido para logs, respostas ou base de dados>
  NVIDIA_DEMO_MODEL=<opcional; por omissão o modelo da referência oficial: nvidia/nemotron-3-ultra-550b-a55b>
  NVIDIA_DEMO_COST_BASIS=tariff | trial_credits
      tariff         ⇒ exige NVIDIA_DEMO_USD_PER_1M_INPUT e NVIDIA_DEMO_USD_PER_1M_OUTPUT (tarifa verificada pelo operador):
                       o teto de custo por demonstração (≤ 1 €) é aplicado com reserva do pior caso, como nos outros modelos;
      trial_credits  ⇒ créditos/quota da conta NVIDIA (sem tarifa em euros): o teto por demonstração é o número de chamadas
                       (DEMO_AI_MAX_CALLS_PER_DEMO) e o custo fica «desconhecido» (nunca somado como zero).
  + os limites já existentes de demo_ai (DEMO_AI_ENABLED, DEMO_AI_COST_AUTHORIZATION, DEMO_AI_MAX_CALLS_PER_DEMO,
    DEMO_AI_MAX_COST_EUR_PER_DEMO, DEMO_AI_GLOBAL_DAILY_CALLS).

O modelo recebe SÓ TEXTO. PDFs têm o texto extraído localmente; imagens usam OCR local (binário ``tesseract``) se existir;
PDFs digitalizados e imagens JPG/PNG passam por OCR local limitado (ocr_local.py: processo separado, memória/tempo/páginas/pixéis limitados);
sem OCR instalado ou acima dos limites são RECUSADOS (falha fechada) com mensagem clara, nunca enviados em binário.
"""
import asyncio
import logging
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx

import ocr_local

logger = logging.getLogger("domos.nvidia_demo")

# Endpoint fixo (não configurável por ambiente: a chave nunca pode ser enviada para outro anfitrião).
API_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
USD_TO_EUR = 0.92
MAX_PDF_PAGES = 30
MIN_TEXT_CHARS_PER_DOC = 40           # abaixo disto o PDF é tratado como digitalizado (sem camada de texto)
MAX_KEY_LEN = 512
# Referência oficial (build.nvidia.com/nvidia/nemotron-3-ultra-550b-a55b/apireference, lida em 2026-12-17): POST /v1/chat/completions,
# Bearer, mensagens SÓ de texto (roles system|context|user|assistant, content string), entrada «Text», contexto 1 048 576 tokens,
# finish_reason stop|length, usage {prompt,completion,total}_tokens, sem «structured output»; o raciocínio vem ligado por omissão
# (conta para max_tokens) ⇒ desligado com chat_template_kwargs {"enable_thinking": false} como nos exemplos oficiais.
DEFAULT_MODEL = "nvidia/nemotron-3-ultra-550b-a55b"
_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-/]{0,120}$")

# Injetável em testes (httpx.MockTransport). Em produção é None ⇒ transporte real.
_transport: Optional[httpx.AsyncBaseTransport] = None


class NvidiaError(RuntimeError):
    """Erro seguro para mostrar ao utilizador: nunca contém chave, cabeçalhos nem corpo do fornecedor."""


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def requested() -> bool:
    """O operador pediu explicitamente o modo NVIDIA (mesmo que a configuração esteja incompleta ⇒ então fica DESLIGADO, sem fallback)."""
    return _env("DEMO_AI_PROVIDER").lower() == "nvidia"


def _pos_float(name: str) -> Optional[float]:
    try:
        v = float(_env(name))
    except ValueError:
        return None
    return v if v > 0 else None


def _internal_call() -> bool:
    """Esta chamada pertence ao modo NVIDIA INTERNO (conta autorizada; ver nvidia_internal.py)?"""
    try:
        import ai_limits
        lim = ai_limits.DEMO_AI_CALL_LIMITS.get()
    except Exception:
        return False
    return bool(lim is not None and lim.get("provider") == "nvidia" and lim.get("internal"))


def config() -> Optional[Dict[str, Any]]:
    """Configuração NVIDIA válida ou None. Não devolve nem regista o valor da chave."""
    if _internal_call():
        import nvidia_internal
        return nvidia_internal.config()
    if not requested():
        return None
    key = _env("NVIDIA_API_KEY")
    if not key or len(key) > MAX_KEY_LEN or re.search(r"\s", key):
        return None
    model = _env("NVIDIA_DEMO_MODEL") or DEFAULT_MODEL
    if not _MODEL_RE.match(model):
        return None
    basis = _env("NVIDIA_DEMO_COST_BASIS").lower()
    if basis == "tariff":
        tin, tout = _pos_float("NVIDIA_DEMO_USD_PER_1M_INPUT"), _pos_float("NVIDIA_DEMO_USD_PER_1M_OUTPUT")
        if tin is None or tout is None:
            return None
        return {"model": model, "basis": basis, "usd_per_1m_in": tin, "usd_per_1m_out": tout}
    if basis == "trial_credits":
        return {"model": model, "basis": basis}
    return None


def status() -> Dict[str, Any]:
    """Estado público sem segredos (o painel mostra só se está pronto e porquê não)."""
    if not requested():
        return {"requested": False}
    cfg = config()
    missing = []
    if not _env("NVIDIA_API_KEY"):
        missing.append("NVIDIA_API_KEY")
    if not _MODEL_RE.match(_env("NVIDIA_DEMO_MODEL") or DEFAULT_MODEL):
        missing.append("NVIDIA_DEMO_MODEL")
    if _env("NVIDIA_DEMO_COST_BASIS").lower() not in ("tariff", "trial_credits"):
        missing.append("NVIDIA_DEMO_COST_BASIS")
    return {"requested": True, "ready": cfg is not None, "model": cfg["model"] if cfg else None,
            "cost_basis": cfg["basis"] if cfg else None, "missing_or_invalid": [] if cfg else (missing or ["tariff"]),
            "ocr_local": ocr_local.available(), "input": "text_only"}


def cost_eur(prompt_tokens: int, completion_tokens: int) -> Optional[float]:
    """Custo em euros só com tarifa verificada pelo operador; senão None (desconhecido, nunca zero)."""
    cfg = config()
    if not cfg or cfg["basis"] != "tariff":
        return None
    usd = prompt_tokens / 1e6 * cfg["usd_per_1m_in"] + completion_tokens / 1e6 * cfg["usd_per_1m_out"]
    return round(usd * USD_TO_EUR, 6)


# ------------------------------------------------------------------ texto de documentos (local, sem binário para o modelo)

def ocr_available() -> bool:
    """OCR local de imagens disponível (tesseract + Pillow); o de PDF digitalizado exige também pypdfium2 (ver ocr_local.available)."""
    return bool(ocr_local.available()["images"])


def _pdf_text(path: str) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as e:  # pragma: no cover
        raise NvidiaError("Leitura local de PDF indisponível neste servidor.") from e
    try:
        reader = PdfReader(path)
        if reader.is_encrypted:
            raise NvidiaError("PDF protegido por palavra-passe: não é possível ler o texto localmente.")
        parts = []
        for page in reader.pages[:MAX_PDF_PAGES]:
            parts.append((page.extract_text() or "").strip())
        return "\n\n".join(p for p in parts if p)
    except NvidiaError:
        raise
    except Exception as e:
        raise NvidiaError("Não foi possível ler o texto do PDF localmente.") from e


def extract_document_text(path: str, mime_type: Optional[str]) -> Tuple[str, str]:
    """(texto, origem) com origem ∈ {pdf_text, ocr_pdf, ocr_image}. Falha fechada: sem texto utilizável ⇒ NvidiaError.
    PDF com camada de texto ⇒ texto; PDF digitalizado e imagens JPG/PNG ⇒ OCR local limitado (ocr_local), só texto sai daqui."""
    mime = (mime_type or "").lower()
    ext = os.path.splitext(path)[1].lower()
    is_pdf = mime == "application/pdf" or ext == ".pdf"
    is_image = mime in ("image/png", "image/jpeg", "image/jpg") or ext in (".png", ".jpg", ".jpeg")
    if not (is_pdf or is_image):
        raise NvidiaError("Formato de ficheiro não suportado no modo NVIDIA (só PDF, JPG ou PNG).")
    if is_pdf:
        text = _pdf_text(path)
        if len(text.strip()) >= MIN_TEXT_CHARS_PER_DOC:
            return text, "pdf_text"
    try:
        text, origin = ocr_local.ocr_file(path, mime_type)
    except ocr_local.OcrError as e:
        raise NvidiaError(str(e)) from None
    return text, origin


# ------------------------------------------------------------------ chamada ao fornecedor

def _safe_status_message(status_code: int) -> str:
    if status_code in (401, 403):
        return "A NVIDIA recusou as credenciais configuradas para a demonstração."
    if status_code == 402:
        return "A quota/créditos NVIDIA da demonstração esgotou-se."
    if status_code == 404:
        return "Modelo NVIDIA não encontrado ou sem acesso (verificar NVIDIA_DEMO_MODEL)."
    if status_code == 422 or status_code == 400:
        return "A NVIDIA recusou o pedido (parâmetros ou tamanho)."
    if status_code == 429:
        return "Limite de pedidos da NVIDIA atingido; tente mais tarde."
    if status_code >= 500:
        return "O serviço NVIDIA está indisponível neste momento."
    return f"Resposta inesperada da NVIDIA (estado {status_code})."


def validate_response(payload: Any) -> Tuple[str, Dict[str, Optional[int]]]:
    """Valida o formato OpenAI-compatível; devolve (texto, uso). Qualquer desvio ⇒ NvidiaError (sem aproveitar respostas parciais)."""
    if not isinstance(payload, dict):
        raise NvidiaError("Resposta NVIDIA inválida (formato).")
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise NvidiaError("Resposta NVIDIA inválida (sem escolhas).")
    first = choices[0]
    msg = first.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    if not isinstance(content, str) or not content.strip():
        raise NvidiaError("Resposta NVIDIA vazia.")
    if first.get("finish_reason") == "length":
        raise NvidiaError("Resposta NVIDIA truncada pelo limite de saída da demonstração.")
    usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
    def _i(v):
        return v if isinstance(v, int) and v >= 0 else None
    return content, {"prompt_tokens": _i(usage.get("prompt_tokens")), "completion_tokens": _i(usage.get("completion_tokens"))}


async def complete(system_message: str, user_text: str, lim: Dict[str, Any], module_hint: str = "") -> str:
    """Uma chamada de texto ao modelo NVIDIA. Sem retentativas, sem fallback, tempo e saída limitados."""
    cfg = config()
    if cfg is None:
        raise NvidiaError("O modo NVIDIA das demonstrações não está configurado.")
    key = _env("NVIDIA_API_KEY")
    messages: List[Dict[str, str]] = []
    if system_message:
        messages.append({"role": "system", "content": system_message})
    messages.append({"role": "user", "content": user_text})
    body = {"model": cfg["model"], "messages": messages, "max_tokens": int(lim["max_output_tokens"]), "temperature": 0.2, "stream": False,
            "chat_template_kwargs": {"enable_thinking": False}}
    headers = {"Authorization": f"Bearer {key}", "Accept": "application/json", "Content-Type": "application/json"}
    t0 = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(float(lim["timeout_s"])), transport=_transport, follow_redirects=False) as client:
            resp = await client.post(API_URL, json=body, headers=headers)
    except httpx.TimeoutException as e:
        logger.warning("nvidia demo: timeout module=%s after=%.1fs", module_hint, time.monotonic() - t0)
        raise NvidiaError("A NVIDIA não respondeu a tempo (limite da demonstração).") from None
    except httpx.HTTPError as e:
        logger.warning("nvidia demo: erro de rede module=%s type=%s", module_hint, type(e).__name__)
        raise NvidiaError("Não foi possível contactar a NVIDIA.") from None
    elapsed = time.monotonic() - t0
    if resp.status_code != 200:
        logger.warning("nvidia demo: http=%s module=%s elapsed=%.1fs", resp.status_code, module_hint, elapsed)
        raise NvidiaError(_safe_status_message(resp.status_code))
    try:
        payload = resp.json()
    except ValueError:
        raise NvidiaError("Resposta NVIDIA inválida (não é JSON).") from None
    text, usage = validate_response(payload)
    logger.info("nvidia demo: ok module=%s elapsed=%.1fs prompt_tokens=%s completion_tokens=%s",
                module_hint, elapsed, usage["prompt_tokens"], usage["completion_tokens"])
    return text


async def build_user_text(text: str, file_contents: List[Any], file_cls) -> Tuple[str, List[str]]:
    """Junta o texto do pedido com o texto extraído localmente dos ficheiros. Imagens base64 (ImageContent) são recusadas."""
    sources: List[str] = []
    chunks = [text or ""]
    for item in file_contents or []:
        if isinstance(item, file_cls):
            doc, origin = await asyncio.to_thread(extract_document_text, item.file_path, item.mime_type)
            sources.append(origin)
            note = " — obtido por OCR local, pode conter erros de leitura" if origin.startswith("ocr") else ""
            chunks.append(f"\n\n[Texto extraído localmente do documento ({origin}){note}]\n{doc}")
        else:
            raise NvidiaError("Conteúdo binário recusado no modo NVIDIA: o modelo só recebe texto.")
    return "".join(chunks), sources
