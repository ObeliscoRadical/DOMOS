"""
Modo NVIDIA INTERNO (teste do operador): TODAS as chamadas de IA das contas autorizadas vão (só) para a NVIDIA.

Pensado para avaliação interna (termos «Trial» da NVIDIA): NÃO é para clientes. Desligado por omissão e restrito a uma LISTA de contas:
  NVIDIA_INTERNAL_ENABLED=true
  NVIDIA_API_KEY=<segredo só no ambiente do serviço (Render); nunca em código, logs, respostas ou base de dados>
  NVIDIA_INTERNAL_COMPANY_IDS=<ids de empresa, separados por vírgulas>   e/ou   NVIDIA_INTERNAL_EMAILS=<e-mails de utilizador, separados por vírgulas>
  NVIDIA_INTERNAL_MODEL=<opcional; por omissão nvidia/nemotron-3-ultra-550b-a55b (ou NVIDIA_DEMO_MODEL)>
  NVIDIA_INTERNAL_MAX_OUTPUT_TOKENS (4096, máx. 8192) · NVIDIA_INTERNAL_TIMEOUT_S (90, máx. 120) · NVIDIA_INTERNAL_MAX_CALLS_PER_REQUEST (8, máx. 20)
  NVIDIA_INTERNAL_DAILY_CALLS (200, máx. 1000; contador por processo, por empresa)
Sem lista, sem chave ou com valores inválidos ⇒ desligado (as contas seguem o fluxo normal, nunca há mistura). Contas fora da lista e demonstrações nunca entram
por aqui. Os planos/módulos continuam a ser decididos pelo servidor (ai_gate): este modo só troca o FORNECEDOR, nunca o direito de acesso.
Só texto: PDFs → texto local; imagens/PDF digitalizado → OCR local limitado (ver nvidia_demo/ocr_local). Sem retorno a outro fornecedor: falha = erro claro.
Custo: créditos da conta NVIDIA (desconhecido, nunca somado como zero).
"""
import os
import re
import threading
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Set

HARD = {"output": 8192, "timeout": 120, "calls": 20, "daily": 1000}
_DAILY: Dict[str, Any] = {"day": None, "per_company": {}}
_LOCK = threading.Lock()


def _env(n: str) -> str:
    return (os.environ.get(n) or "").strip()


def _csv(n: str) -> Set[str]:
    return {x.strip().lower() for x in _env(n).split(",") if x.strip()}


def _int(n: str, default: int, hard: int) -> int:
    try:
        v = int(_env(n))
    except ValueError:
        return default
    return v if 0 < v <= hard else default


def requested() -> bool:
    return _env("NVIDIA_INTERNAL_ENABLED").lower() in ("true", "1")


def config() -> Optional[Dict[str, Any]]:
    """Configuração válida ou None (desligado). Não devolve nem regista a chave."""
    if not requested():
        return None
    import nvidia_demo
    key = _env("NVIDIA_API_KEY")
    if not key or len(key) > nvidia_demo.MAX_KEY_LEN or re.search(r"\s", key):
        return None
    model = _env("NVIDIA_INTERNAL_MODEL") or _env("NVIDIA_DEMO_MODEL") or nvidia_demo.DEFAULT_MODEL
    if not nvidia_demo._MODEL_RE.match(model):
        return None
    companies, emails = _csv("NVIDIA_INTERNAL_COMPANY_IDS"), _csv("NVIDIA_INTERNAL_EMAILS")
    if not companies and not emails:
        return None          # sem lista de contas autorizadas nunca liga (nada de «todos»)
    return {"model": model, "basis": "trial_credits", "companies": companies, "emails": emails,
            "max_output_tokens": _int("NVIDIA_INTERNAL_MAX_OUTPUT_TOKENS", 4096, HARD["output"]),
            "timeout_s": _int("NVIDIA_INTERNAL_TIMEOUT_S", 90, HARD["timeout"]),
            "max_calls": _int("NVIDIA_INTERNAL_MAX_CALLS_PER_REQUEST", 8, HARD["calls"]),
            "daily_calls": _int("NVIDIA_INTERNAL_DAILY_CALLS", 200, HARD["daily"])}


def status() -> Dict[str, Any]:
    """Estado público sem segredos (nunca lista e-mails nem ids)."""
    if not requested():
        return {"requested": False}
    cfg = config()
    missing = []
    if not _env("NVIDIA_API_KEY"):
        missing.append("NVIDIA_API_KEY")
    if not _csv("NVIDIA_INTERNAL_COMPANY_IDS") and not _csv("NVIDIA_INTERNAL_EMAILS"):
        missing.append("NVIDIA_INTERNAL_COMPANY_IDS|NVIDIA_INTERNAL_EMAILS")
    return {"requested": True, "ready": cfg is not None, "model": cfg["model"] if cfg else None,
            "authorized_accounts": (len(cfg["companies"]) + len(cfg["emails"])) if cfg else 0,
            "missing_or_invalid": [] if cfg else (missing or ["NVIDIA_INTERNAL_MODEL"])}


def applies(user: Optional[Dict[str, Any]]) -> bool:
    """Esta sessão está na lista autorizada (e não é uma demonstração)?"""
    cfg = config()
    if not cfg or not user or user.get("is_demo"):
        return False
    return (str(user.get("company_id") or "").lower() in cfg["companies"]) or (str(user.get("email") or "").lower() in cfg["emails"])


def limits_for(user: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Dicionário para ai_limits.DEMO_AI_CALL_LIMITS (mesmo canal já usado pelo modo NVIDIA das demos) ou None."""
    cfg = config()
    if not cfg or not applies(user):
        return None
    return {"provider": "nvidia", "internal": True, "company_id": str(user.get("company_id") or ""),
            "max_output_tokens": cfg["max_output_tokens"], "timeout_s": cfg["timeout_s"], "max_input_chars": 300_000,
            "max_calls": cfg["max_calls"], "used": 0, "module": "interno"}


def count_daily_call(company_id: str) -> None:
    """Teto diário por empresa (em memória, por processo). Lança RuntimeError (mensagem segura) ao exceder."""
    cfg = config()
    if not cfg:
        raise RuntimeError("O modo NVIDIA interno não está configurado.")
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with _LOCK:
        if _DAILY["day"] != day:
            _DAILY["day"], _DAILY["per_company"] = day, {}
        n = _DAILY["per_company"].get(company_id, 0)
        if n >= cfg["daily_calls"]:
            raise RuntimeError("Limite diário de chamadas NVIDIA do modo interno atingido.")
        _DAILY["per_company"][company_id] = n + 1


def reset_for_tests() -> None:
    with _LOCK:
        _DAILY["day"], _DAILY["per_company"] = None, {}
