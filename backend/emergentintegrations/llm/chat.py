import os
import asyncio
import base64
import mimetypes
from dataclasses import dataclass, field
from typing import Any, List, Optional

from openai import AsyncOpenAI
from google import genai
from google.genai import types

try:    # limites só para demonstrações (ver ai_limits.py); sem o módulo não há limites e nada muda
    from ai_limits import DEMO_AI_CALL_LIMITS
except ImportError:  # pragma: no cover
    DEMO_AI_CALL_LIMITS = None

try:    # modo NVIDIA das demonstrações (ver nvidia_demo.py): só é usado quando demo_ai.reserve marca provider="nvidia"
    import nvidia_demo
except ImportError:  # pragma: no cover
    nvidia_demo = None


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


class LlmChat:
    """
    Camada de compatibilidade para substituir emergentintegrations.llm.chat.

    Mantém a interface utilizada pelo DOMOS, mas executa as chamadas
    diretamente através dos SDKs oficiais da OpenAI e Google Gemini.
    """

    def __init__(
        self,
        api_key: str = "",
        session_id: str = "",
        system_message: str = "",
    ):
        self.api_key = api_key
        self.session_id = session_id
        self.system_message = system_message or ""

        self.provider = None
        self.model = None
        self.params = {}

    # ---------------------------------------------------------
    # CONFIGURAÇÃO
    # ---------------------------------------------------------

    def with_model(self, provider: str, model: str):
        self.provider = provider.lower()
        self.model = model
        return self

    def with_params(self, **kwargs):
        self.params.update(kwargs)
        return self

    # ---------------------------------------------------------
    # API KEYS
    # ---------------------------------------------------------

    def _get_openai_key(self):
        return (
            os.getenv("OPENAI_API_KEY")
            or self.api_key
        )

    def _get_gemini_key(self):
        return (
            os.getenv("GEMINI_API_KEY")
            or os.getenv("GOOGLE_API_KEY")
            or self.api_key
        )

    # ---------------------------------------------------------
    # SEND MESSAGE
    # ---------------------------------------------------------

    def _nvidia_limits(self):
        """Limites da demonstração se ESTA chamada deve ir (só) para a NVIDIA; senão None (fluxo normal, inalterado)."""
        lim = DEMO_AI_CALL_LIMITS.get() if DEMO_AI_CALL_LIMITS is not None else None
        return lim if (lim is not None and lim.get("provider") == "nvidia") else None

    async def _send_nvidia(self, message: UserMessage, lim):
        """Modo NVIDIA (só demonstrações): só texto, ficheiros convertidos localmente, sem retorno a OpenAI/Gemini."""
        if nvidia_demo is None:
            raise RuntimeError("Modo NVIDIA indisponível.")
        try:
            text, _sources = await nvidia_demo.build_user_text(message.text or "", message.file_contents, FileContentWithMimeType)
            lim = _demo_limits(len(self.system_message or "") + len(text))
            if lim.get("internal"):
                import nvidia_internal
                nvidia_internal.count_daily_call(lim.get("company_id", ""))
            return await nvidia_demo.complete(self.system_message or "", text, lim, module_hint=lim.get("module", ""))
        except nvidia_demo.NvidiaError as e:
            raise RuntimeError(str(e)) from None

    async def send_message(self, message: UserMessage):
        _nv = self._nvidia_limits()
        if _nv is not None:
            return await self._send_nvidia(message, _nv)

        if self.provider == "openai":
            return await self._send_openai(message)

        if self.provider == "gemini":
            return await self._send_gemini(message)

        raise ValueError(
            f"Provider de IA não suportado: {self.provider}"
        )

    # ---------------------------------------------------------
    # OPENAI
    # ---------------------------------------------------------

    async def _send_openai(self, message: UserMessage):
        api_key = self._get_openai_key()

        if not api_key:
            raise ValueError(
                "OPENAI_API_KEY não configurada."
            )

        lim = _demo_limits(len(self.system_message or '') + len(message.text or ''))
        client = AsyncOpenAI(
            api_key=api_key,
            **({"timeout": lim["timeout_s"], "max_retries": 0} if lim else {}),
        )

        messages = []

        if self.system_message:
            messages.append(
                {
                    "role": "system",
                    "content": self.system_message,
                }
            )

        messages.append(
            {
                "role": "user",
                "content": message.text,
            }
        )

        response = await client.chat.completions.create(
            model=self.model,
            messages=messages,
            **({"max_completion_tokens": lim["max_output_tokens"]} if lim else {}),
        )

        return (
            response.choices[0].message.content
            or ""
        )

    # ---------------------------------------------------------
    # GEMINI
    # ---------------------------------------------------------

    async def _send_gemini(self, message: UserMessage):
        api_key = self._get_gemini_key()

        if not api_key:
            raise ValueError(
                "GEMINI_API_KEY não configurada."
            )

        lim = _demo_limits(len(self.system_message or '') + len(message.text or ''))
        client = genai.Client(
            api_key=api_key,
            **({"http_options": types.HttpOptions(timeout=int(lim["timeout_s"]) * 1000)} if lim else {}),
        )

        contents = []

        if message.text:
            contents.append(
                types.Part.from_text(
                    text=message.text
                )
            )

        # -----------------------------------------------------
        # ARQUIVOS / PDFs / IMAGENS
        # -----------------------------------------------------

        for item in message.file_contents or []:

            if isinstance(
                item,
                FileContentWithMimeType
            ):
                mime_type = (
                    item.mime_type
                    or mimetypes.guess_type(
                        item.file_path
                    )[0]
                    or "application/octet-stream"
                )

                with open(
                    item.file_path,
                    "rb"
                ) as file:
                    file_bytes = file.read()

                contents.append(
                    types.Part.from_bytes(
                        data=file_bytes,
                        mime_type=mime_type,
                    )
                )

            elif isinstance(
                item,
                ImageContent
            ):
                try:
                    raw = base64.b64decode(
                        item.data
                    )

                    contents.append(
                        types.Part.from_bytes(
                            data=raw,
                            mime_type="image/png",
                        )
                    )

                except Exception:
                    pass

        config = types.GenerateContentConfig()
        if lim:
            config.max_output_tokens = int(lim["max_output_tokens"])

        if self.system_message:
            config.system_instruction = (
                self.system_message
            )

        response = await asyncio.to_thread(
            client.models.generate_content,
            model=self.model,
            contents=contents,
            config=config,
        )

        return response.text or ""

    # ---------------------------------------------------------
    # STREAMING
    # Usado pelo CFO Virtual
    # ---------------------------------------------------------

    async def stream_message(
        self,
        message: UserMessage
    ):
        _nv = self._nvidia_limits()
        if _nv is not None:      # modo NVIDIA: resposta única (sem streaming) e sem OpenAI/Gemini
            text = await self._send_nvidia(message, _nv)
            if text:
                yield TextDelta(content=text)
            yield StreamDone()
            return

        if self.provider == "openai":

            api_key = self._get_openai_key()

            if not api_key:
                raise ValueError(
                    "OPENAI_API_KEY não configurada."
                )

            lim = _demo_limits(len(self.system_message or '') + len(message.text or ''))
            client = AsyncOpenAI(
                api_key=api_key,
                **({"timeout": lim["timeout_s"], "max_retries": 0} if lim else {}),
            )

            messages = []

            if self.system_message:
                messages.append(
                    {
                        "role": "system",
                        "content": self.system_message,
                    }
                )

            messages.append(
                {
                    "role": "user",
                    "content": message.text,
                }
            )

            stream = (
                await client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    stream=True,
                    **({"max_completion_tokens": lim["max_output_tokens"]} if lim else {}),
                )
            )

            async for chunk in stream:

                if not chunk.choices:
                    continue

                delta = (
                    chunk.choices[0]
                    .delta
                    .content
                )

                if delta:
                    yield TextDelta(
                        content=delta
                    )

            yield StreamDone()
            return

        # Gemini:
        # para manter compatibilidade com o código atual,
        # enviamos a resposta como um único TextDelta.

        text = await self.send_message(
            message
        )

        if text:
            yield TextDelta(
                content=text
            )

        yield StreamDone()

    # ---------------------------------------------------------
    # RESPOSTA MULTIMODAL
    # Texto + geração de imagens
    # ---------------------------------------------------------

    async def send_message_multimodal_response(
        self,
        message: UserMessage
    ):
        if self._nvidia_limits() is not None:
            raise RuntimeError("Resposta multimodal não suportada no modo NVIDIA das demonstrações.")

        if self.provider != "gemini":

            text = await self.send_message(
                message
            )

            return text, []

        api_key = self._get_gemini_key()

        if not api_key:
            raise ValueError(
                "GEMINI_API_KEY não configurada."
            )

        client = genai.Client(
            api_key=api_key
        )

        contents = []

        if message.text:
            contents.append(
                types.Part.from_text(
                    text=message.text
                )
            )

        # -----------------------------------------------------
        # INPUT MULTIMODAL
        # -----------------------------------------------------

        for item in message.file_contents or []:

            if isinstance(
                item,
                FileContentWithMimeType
            ):

                mime_type = (
                    item.mime_type
                    or mimetypes.guess_type(
                        item.file_path
                    )[0]
                    or "application/octet-stream"
                )

                with open(
                    item.file_path,
                    "rb"
                ) as file:
                    file_bytes = file.read()

                contents.append(
                    types.Part.from_bytes(
                        data=file_bytes,
                        mime_type=mime_type,
                    )
                )

            elif isinstance(
                item,
                ImageContent
            ):

                raw = base64.b64decode(
                    item.data
                )

                contents.append(
                    types.Part.from_bytes(
                        data=raw,
                        mime_type="image/png",
                    )
                )

        # -----------------------------------------------------
        # CONFIGURAÇÃO DA RESPOSTA
        # -----------------------------------------------------

        config_kwargs = {}

        if self.system_message:
            config_kwargs[
                "system_instruction"
            ] = self.system_message

        if "modalities" in self.params:

            modalities = []

            for modality in self.params[
                "modalities"
            ]:

                value = str(
                    modality
                ).lower()

                if value == "image":
                    modalities.append(
                        "IMAGE"
                    )

                elif value == "text":
                    modalities.append(
                        "TEXT"
                    )

            if modalities:
                config_kwargs[
                    "response_modalities"
                ] = modalities

        config = (
            types.GenerateContentConfig(
                **config_kwargs
            )
        )

        # -----------------------------------------------------
        # CHAMADA GEMINI
        # -----------------------------------------------------

        response = await asyncio.to_thread(
            client.models.generate_content,
            model=self.model,
            contents=contents,
            config=config,
        )

        text_parts = []
        images = []

        # -----------------------------------------------------
        # PROCESSAR RESULTADO
        # -----------------------------------------------------

        if response.candidates:

            for candidate in response.candidates:

                if not candidate.content:
                    continue

                for part in (
                    candidate.content.parts
                ):

                    if getattr(
                        part,
                        "text",
                        None
                    ):
                        text_parts.append(
                            part.text
                        )

                    inline_data = getattr(
                        part,
                        "inline_data",
                        None
                    )

                    if (
                        inline_data
                        and inline_data.data
                    ):

                        image_data = (
                            inline_data.data
                        )

                        if isinstance(
                            image_data,
                            bytes
                        ):
                            image_data = (
                                base64.b64encode(
                                    image_data
                                ).decode(
                                    "utf-8"
                                )
                            )

                        images.append(
                            {
                                "data": image_data,
                                "mime_type": (
                                    inline_data.mime_type
                                ),
                            }
                        )

        return (
            "".join(text_parts),
            images,
        )
