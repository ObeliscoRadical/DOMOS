"""
Demonstrações de 24 horas — núcleo SEM dependências da aplicação (importável de qualquer módulo).

Regras (impostas no SERVIDOR, a cada acesso, pelo relógio UTC; nada depende de um job a correr):
  • o prazo é ``demo.expires_at`` do documento da empresa, no máximo 24 h após a criação, nunca renovável;
  • no instante exato do prazo (``agora >= expires_at``) a demonstração está TERMINADA;
  • o marcador explícito é ``companies.is_demo == True`` + ``companies.demo_marker == DEMO_MARKER``.
"""
import os
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException

DEMO_MARKER = "DOMUS_DEMO_TENANT_V1"
DEMO_MAX_HOURS = 24
DEMO_EMAIL_DOMAIN = "demo.domus.invalid"      # domínio reservado (.invalid): nunca recebe e-mail real

# Relógio injetável (testes com relógio controlado). Em produção é sempre o relógio UTC do servidor.
_clock = lambda: datetime.now(timezone.utc)  # noqa: E731


def now_utc() -> datetime:
    return _clock()


def set_clock(fn=None):
    """Só para testes: substitui o relógio (``None`` repõe o real)."""
    global _clock
    _clock = fn or (lambda: datetime.now(timezone.utc))


def parse_dt(value) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def is_demo_company(company: Optional[dict]) -> bool:
    return bool(company) and company.get("is_demo") is True and company.get("demo_marker") == DEMO_MARKER


def demo_expires_at(company: Optional[dict]) -> Optional[datetime]:
    return parse_dt(((company or {}).get("demo") or {}).get("expires_at"))


def demo_expired(company: Optional[dict], now: Optional[datetime] = None) -> bool:
    """Uma empresa marcada como demonstração SEM prazo válido conta como terminada (falha fechada)."""
    if not is_demo_company(company):
        return False
    exp = demo_expires_at(company)
    created = parse_dt(((company or {}).get("demo") or {}).get("created_at"))
    if exp is None or created is None or exp > created + timedelta(hours=DEMO_MAX_HOURS):
        return True
    return (now or now_utc()) >= exp


def demo_state(company: Optional[dict], now: Optional[datetime] = None) -> Optional[dict]:
    """Resumo para o front-end (só para empresas de demonstração)."""
    if not is_demo_company(company):
        return None
    exp = demo_expires_at(company)
    n = now or now_utc()
    return {"is_demo": True, "demo_expires_at": exp.isoformat() if exp else None,
            "demo_seconds_left": max(0, int((exp - n).total_seconds())) if exp else 0}


def demo_ended_error() -> HTTPException:
    return HTTPException(status_code=401, detail="Esta demonstração terminou.", headers={"X-Domus-Demo-Ended": "true"})


# Bloqueio de saídas externas (Telegram, e-mail, push, calendário, IA real) durante um pedido de uma demonstração.
DEMO_OUTBOUND_BLOCKED: ContextVar[bool] = ContextVar("demo_outbound_blocked", default=False)


def outbound_blocked() -> bool:
    return DEMO_OUTBOUND_BLOCKED.get()


def demo_ai_enabled() -> bool:
    """IA real só se alguém a ativar explicitamente (credenciais validadas); por omissão a demonstração não usa IA real."""
    return (os.environ.get("DEMO_AI_ENABLED") or "").strip().lower() in ("true", "1")


async def assert_company_live(raw_db, company_id: Optional[str]) -> None:
    """Para pontos SEM sessão (links públicos, ficheiros): 404 se a empresa for uma demonstração terminada ou inexistente-de-demo."""
    if not company_id:
        return
    company = await raw_db.companies.find_one({"id": company_id}, {"_id": 0, "is_demo": 1, "demo_marker": 1, "demo": 1})
    if company and (company.get("is_demo") or company.get("demo")) and (not is_demo_company(company) or demo_expired(company)):
        raise HTTPException(status_code=404, detail="Link inválido ou expirado")


# Tamanho/tipo do pedido em curso (definido por middleware); usado pelo limite de entrada da IA das demonstrações.
REQUEST_INFO: ContextVar = ContextVar("REQUEST_INFO", default=None)
