"""Limites de chamada ao fornecedor de IA aplicados SÓ a demonstrações (ContextVar definida em demo_ai.reserve).
Não altera fornecedores nem modelos: apenas limita tokens de saída e duração de cada chamada feita no mesmo pedido."""
from contextvars import ContextVar
from typing import Optional, Dict

DEMO_AI_CALL_LIMITS: ContextVar[Optional[Dict[str, int]]] = ContextVar("DEMO_AI_CALL_LIMITS", default=None)
DEMO_MAX_OUTPUT_TOKENS = 4096     # inclui «raciocínio» nos modelos que o contam
DEMO_CALL_TIMEOUT_S = 60
DEMO_MAX_INPUT_CHARS = 300_000       # ≈100 000 tokens (≥3 caracteres/token): teto do texto enviado numa chamada (inclui contexto montado no servidor, ex. CFO)


NVIDIA_PLACEHOLDER_KEY = "demo-nvidia"   # marcador NÃO secreto: só satisfaz as verificações «há chave?» dos módulos; a chave real é lida em nvidia_demo


def llm_key(name: str = "EMERGENT_LLM_KEY", default: str = "") -> str:
    """Chave do fornecedor habitual; numa demonstração em modo NVIDIA devolve o marcador (a chamada nunca usa outro fornecedor)."""
    lim = DEMO_AI_CALL_LIMITS.get()
    if lim is not None and lim.get("provider") == "nvidia":
        return NVIDIA_PLACEHOLDER_KEY
    import os
    return os.environ.get(name, default)
