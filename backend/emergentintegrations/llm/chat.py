import asyncio
import base64
import io
import os
from dataclasses import dataclass, field
from typing import Any, List, Optional

from openai import AsyncOpenAI

try:    # limites só para demonstrações (ver ai_limits.py); sem o módulo não há limites e nada muda
    from ai_limits import DEMO_AI_CALL_LIMITS
except ImportError:  # pragma: no cover
    DEMO_AI_CALL_LIMITS = None

# Fornecedor único de IA: NVIDIA (API compatível com OpenAI).
NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"
TEXT_MODEL = "nvidia/nemotron-3-ultra-550b-a55b"
VISION_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"   # imagens e páginas de PDF
MAX_PDF_PAGES = 10
MAX_IMAGE_SIDE = 1800
MAX_OUTPUT_TOKENS = 16384


def _demo_limits(size_chars: int = 0):
    """Limites da demonstração (ou None). Conta a chamada ao fornecedor e recusa as que excedem o plano da autorização
    ou o teto de texto enviado (o custo reservado assume ≤100 000 tokens de entrada)."""
    lim = DEMO_AI_CALL_LIMITS.get() if DEMO_AI_CALL_LIMITS is not None else None
    if lim is not None:
        if size_chars > lim.get("max_input_chars", 300_000):
            raise RuntimeError("Entrada demasiado grande para a demonstração (limite de custo).")
        lim["used"] = lim.get("used", 0) + 1
        if lim["used"] > lim["max_calls"]:
            raise RuntimeError("Limite de chamadas ao fornecedor de IA por pedido atingido (demonstração).")
    return lim


@dataclass
class FileContentWithMimeType:
    file_path: str
    mime_type: Optional[str] = None


@dataclass
class ImageContent:
    data: str


@dataclass
class UserMessage:
    text: str
    file_contents: List[Any] = field(default_factory=list)


@dataclass
class TextDelta:
    content: str


@dataclass
class StreamDone:
    content: str = ""


def _image_part(image) -> dict:
    image = image.convert("RGB")
    image.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=85)
    data = base64.b64encode(buffer.getvalue()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}"}}


def _file_parts(item) -> List[dict]:
    """Converte um ficheiro (PDF ou imagem) em partes de imagem para o modelo de visão."""
    from PIL import Image

    if isinstance(item, ImageContent):
        return [_image_part(Image.open(io.BytesIO(base64.b64decode(item.data))))]

    with open(item.file_path, "rb") as handle:
        raw = handle.read()

    if raw[:5] == b"%PDF-" or item.mime_type == "application/pdf":
        import pypdfium2

        pdf = pypdfium2.PdfDocument(raw)
        try:
            if len(pdf) > MAX_PDF_PAGES:
                # nunca cortar páginas em silêncio: num extrato isso perdia movimentos
                raise RuntimeError(f"PDF com {len(pdf)} páginas; o máximo para leitura por IA é {MAX_PDF_PAGES}.")
            return [_image_part(pdf[i].render(scale=2).to_pil()) for i in range(len(pdf))]
        finally:
            pdf.close()

    return [_image_part(Image.open(io.BytesIO(raw)))]


class LlmChat:
    """
    Camada de compatibilidade com emergentintegrations.llm.chat.

    Todas as chamadas vão para a NVIDIA com NVIDIA_API_KEY. O fornecedor e o modelo
    pedidos em with_model() são ignorados de propósito.
    """

    def __init__(self, api_key: str = "", session_id: str = "", system_message: str = ""):
        self.api_key = api_key
        self.session_id = session_id
        self.system_message = system_message or ""
        self.provider = None
        self.model = None
        self.params = {}

    def with_model(self, provider: str, model: str):
        self.provider = provider.lower()
        self.model = model
        return self

    def with_params(self, **kwargs):
        self.params.update(kwargs)
        return self

    async def _request(self, message: UserMessage, **extra):
        api_key = os.getenv("NVIDIA_API_KEY")
        if not api_key:
            raise ValueError("NVIDIA_API_KEY não configurada.")

        lim = _demo_limits(len(self.system_message or "") + len(message.text or ""))

        content: Any = message.text
        model = TEXT_MODEL
        if message.file_contents:
            parts = [{"type": "text", "text": message.text or ""}]
            for item in message.file_contents:
                parts.extend(await asyncio.to_thread(_file_parts, item))
            content, model = parts, VISION_MODEL

        messages = [{"role": "system", "content": self.system_message}] if self.system_message else []
        messages.append({"role": "user", "content": content})

        client = AsyncOpenAI(
            api_key=api_key,
            base_url=NVIDIA_BASE_URL,
            **({"timeout": lim["timeout_s"], "max_retries": 0} if lim else {}),
        )
        return await client.chat.completions.create(
            model=model,
            messages=messages,
            max_tokens=lim["max_output_tokens"] if lim else MAX_OUTPUT_TOKENS,
            **extra,
        )

    async def send_message(self, message: UserMessage):
        response = await self._request(message)
        return response.choices[0].message.content or ""

    # Usado pelo CFO Virtual
    async def stream_message(self, message: UserMessage):
        stream = await self._request(message, stream=True)
        async for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                yield TextDelta(content=chunk.choices[0].delta.content)
        yield StreamDone()

    async def send_message_multimodal_response(self, message: UserMessage):
        return await self.send_message(message), []
