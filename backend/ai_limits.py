"""Limites de chamada ao fornecedor de IA aplicados SÓ a demonstrações (ContextVar definida em demo_ai.reserve).
Não altera fornecedores nem modelos: apenas limita tokens de saída e duração de cada chamada feita no mesmo pedido."""
from contextvars import ContextVar
from typing import Optional, Dict

DEMO_AI_CALL_LIMITS: ContextVar[Optional[Dict[str, int]]] = ContextVar("DEMO_AI_CALL_LIMITS", default=None)
DEMO_MAX_OUTPUT_TOKENS = 4096     # inclui «raciocínio» nos modelos que o contam
DEMO_CALL_TIMEOUT_S = 60
DEMO_MAX_INPUT_CHARS = 300_000       # ≈100 000 tokens (≥3 caracteres/token): teto do texto enviado numa chamada (inclui contexto montado no servidor, ex. CFO)
