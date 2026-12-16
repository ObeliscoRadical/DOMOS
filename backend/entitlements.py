"""
DOMUS / DOMOS — Motor de direitos (entitlements) e modelo comercial.

Modelo comercial (única fonte de verdade, usada pelo servidor e espelhada no front-end):

  • Start     — 15,90 € uma única vez. Funcionalidades manuais, sem qualquer chamada a IA.
  • Pro       — 14,90 € por 30 dias, renovação MANUAL (sem renovação automática).
                4 módulos de IA.
  • Complete  — 29,90 € por 30 dias, renovação MANUAL (sem renovação automática).
                8 módulos de IA (os 4 do Pro + 4 exclusivos).

Pro e Complete são alternativas adicionais ao Start (não cumulativas). Quando os 30 dias
terminam, a empresa volta ao acesso Start e conserva todos os dados.

A autorização real acontece no servidor (``require_ai_module`` em ``ai_gate.py``); o front-end
apenas espelha estes direitos.
"""
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

PLAN_START = "start"
PLAN_PRO = "pro"
PLAN_COMPLETE = "complete"

PLAN_ALIASES = {
    "starter": PLAN_START,
    "start": PLAN_START,
    "basico": PLAN_START,
    "pro": PLAN_PRO,
    "professional": PLAN_PRO,
    "complete": PLAN_COMPLETE,
    "enterprise": PLAN_COMPLETE,
    "master": PLAN_COMPLETE,
}

PLAN_RANK = {PLAN_START: 1, PLAN_PRO: 2, PLAN_COMPLETE: 3}

# Duração de cada período pago (dias). Start é pagamento único, sem expiração.
PERIOD_DAYS = 30
MAX_ACTIVATION_DAYS = 31  # teto defensivo para a ativação administrativa

# ── MÓDULOS DE IA ─────────────────────────────────────────────────────────────
# Cada módulo corresponde a um ponto de chamada real a um modelo de IA no servidor.
AI_MODULES: Dict[str, Dict[str, Any]] = {
    # --- Incluídos no Pro e no Complete ---
    "contabilista_ia": {
        "min_plan": PLAN_PRO,
        "name": "Contabilista IA",
        "benefit": "Assistente que responde a dúvidas fiscais e contabilísticas de Portugal (IVA, IRC, IRS, TSU). Confirme sempre com o seu contabilista.",
        "route": "/contabilista",
    },
    "despesas_ia": {
        "min_plan": PLAN_PRO,
        "name": "Despesas com IA",
        "benefit": "Lê a fatura de uma despesa (PDF ou imagem) e preenche fornecedor, NIF, valor, IVA e data; sugere categorias.",
        "route": "/despesas",
    },
    "faturas_ia": {
        "min_plan": PLAN_PRO,
        "name": "Faturas com IA",
        "benefit": "Lê faturas emitidas (PDF ou imagem) e pré-preenche os dados para registo, que revê antes de guardar.",
        "route": "/faturas",
    },
    "orcamentos_ia": {
        "min_plan": PLAN_PRO,
        "name": "Orçamentos com base em IA",
        "benefit": "Estima preço de compra, margem e mão de obra de um item para o orçamento. São estimativas de IA, não preços de lojas ou fornecedores.",
        "route": "/orcamentos",
    },
    # --- Exclusivos do Complete ---
    "cfo_ia": {
        "min_plan": PLAN_COMPLETE,
        "name": "CFO IA",
        "benefit": "Gera diagnóstico e ordens do dia a partir do seu extrato bancário e dos seus dados, e simula fôlego financeiro (requer um extrato carregado).",
        "route": "/cfo-virtual",
    },
    "analise_bancaria_ia": {
        "min_plan": PLAN_COMPLETE,
        "name": "Análise Bancária com IA",
        "benefit": "Lê extratos bancários em PDF e categoriza com IA os movimentos que as regras não reconhecem. CSV, Excel e OFX continuam disponíveis sem IA.",
        "route": "/analise-bancaria",
    },
    "importacao_propostas_ia": {
        "min_plan": PLAN_COMPLETE,
        "name": "Importação de Propostas com IA",
        "benefit": "Importa uma proposta em PDF e extrai os itens para revisão antes de guardar.",
        "route": "/propostas",
    },
    "importacao_faturas_stock_ia": {
        "min_plan": PLAN_COMPLETE,
        "name": "Importação de Faturas para Stock com IA",
        "benefit": "Lê uma fatura de compra e propõe a atualização do stock de materiais, que confirma antes de aplicar.",
        "route": "/materiais",
    },
}

PRO_AI_MODULES: List[str] = [k for k, v in AI_MODULES.items() if v["min_plan"] == PLAN_PRO]
COMPLETE_ONLY_AI_MODULES: List[str] = [k for k, v in AI_MODULES.items() if v["min_plan"] == PLAN_COMPLETE]
COMPLETE_AI_MODULES: List[str] = PRO_AI_MODULES + COMPLETE_ONLY_AI_MODULES

# ── PLANOS ────────────────────────────────────────────────────────────────────
PLANS_METADATA: Dict[str, Dict[str, Any]] = {
    PLAN_START: {
        "id": PLAN_START,
        "name": "Domus Start",
        "tagline": "O essencial para gerir a sua operação, sem IA.",
        "price": 15.90,
        "price_label": "15,90 €",
        "billing": "one_time",
        "billing_label": "uma única vez",
        "duration_days": None,
        "auto_renew": False,
        "currency": "EUR",
        "badge": "Entrada",
        "is_popular": False,
        "ai_modules": [],
        "highlights": [
            "Orçamento manual com catálogo de materiais e cálculo automático de margens",
            "Propostas com assinatura digital e exportação em PDF",
            "Clientes, agenda, obras e pedidos de serviço",
            "Despesas e faturas com registo manual",
            "Stock e movimentos de materiais",
            "Nenhuma ação consome IA",
        ],
    },
    PLAN_PRO: {
        "id": PLAN_PRO,
        "name": "Domus Pro",
        "tagline": "Acrescenta 4 módulos de IA ao seu Start.",
        "price": 14.90,
        "price_label": "14,90 €",
        "billing": "period",
        "billing_label": "por 30 dias",
        "duration_days": PERIOD_DAYS,
        "auto_renew": False,
        "currency": "EUR",
        "badge": "Recomendado",
        "is_popular": True,
        "ai_modules": PRO_AI_MODULES,
        "highlights": [],  # preenchido a partir de AI_MODULES no front-end/servidor
    },
    PLAN_COMPLETE: {
        "id": PLAN_COMPLETE,
        "name": "Domus Complete",
        "tagline": "Os 8 módulos de IA do Domus.",
        "price": 29.90,
        "price_label": "29,90 €",
        "billing": "period",
        "billing_label": "por 30 dias",
        "duration_days": PERIOD_DAYS,
        "auto_renew": False,
        "currency": "EUR",
        "badge": "Todos os módulos",
        "is_popular": False,
        "ai_modules": COMPLETE_AI_MODULES,
        "highlights": [],
    },
}


def normalize_plan_name(plan_str: Optional[str]) -> str:
    """Normaliza nomes de planos para 'start', 'pro' ou 'complete' (desconhecido → start)."""
    if not plan_str:
        return PLAN_START
    return PLAN_ALIASES.get(str(plan_str).lower().strip(), PLAN_START)


def get_plan_rank(plan_name: Optional[str]) -> int:
    return PLAN_RANK.get(normalize_plan_name(plan_name), 1)


def _parse_dt(value: Any) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def resolve_effective_plan(subscription: Optional[Dict[str, Any]], now: Optional[datetime] = None) -> Dict[str, Any]:
    """
    Plano efetivo de uma empresa a partir do documento ``subscription``.

    Regras:
      • Sem subscrição ativada (plan vazio / pending_plan / suspensa) → ``activated`` False.
      • Pro/Complete só valem com ``status == 'active'`` E ``current_period_end`` no futuro.
        Sem data de fim, NÃO valem (nunca há acesso pago ilimitado por omissão).
      • Pro/Complete expirados → acesso Start (dados conservados).
    """
    now = now or datetime.now(timezone.utc)
    sub = subscription or {}
    raw_plan = sub.get("plan")
    status = sub.get("status")
    activated = bool(raw_plan) and status in ("active", "trialing", "expired")
    stored_plan = normalize_plan_name(raw_plan) if raw_plan else None

    if not activated or stored_plan is None:
        return {"plan": PLAN_START, "stored_plan": stored_plan, "activated": False, "expired": False,
                "period_end": None, "days_left": None}

    if stored_plan == PLAN_START:
        return {"plan": PLAN_START, "stored_plan": PLAN_START, "activated": True, "expired": False,
                "period_end": None, "days_left": None}

    end = _parse_dt(sub.get("current_period_end"))
    valid = status == "active" and end is not None and end > now
    if valid:
        days_left = max(0, int((end - now).total_seconds() // 86400))
        return {"plan": stored_plan, "stored_plan": stored_plan, "activated": True, "expired": False,
                "period_end": end.isoformat(), "days_left": days_left}
    return {"plan": PLAN_START, "stored_plan": stored_plan, "activated": True, "expired": True,
            "period_end": end.isoformat() if end else None, "days_left": 0}


def ai_modules_for_plan(plan_name: Optional[str]) -> List[str]:
    plan = normalize_plan_name(plan_name)
    return list(PLANS_METADATA[plan]["ai_modules"])


def is_ai_module_allowed(module_key: str, plan_name: Optional[str]) -> bool:
    return module_key in ai_modules_for_plan(plan_name)


def is_feature_allowed_for_plan(feature_key: str, plan_name: str) -> bool:
    """Compatibilidade: só módulos de IA têm restrição; tudo o resto é manual e livre."""
    if feature_key in AI_MODULES:
        return is_ai_module_allowed(feature_key, plan_name)
    return True


def get_plan_entitlements(subscription: Optional[Dict[str, Any]], now: Optional[datetime] = None) -> Dict[str, Any]:
    """Payload completo de direitos para o front-end (e para testes)."""
    eff = resolve_effective_plan(subscription, now)
    plan = eff["plan"]
    meta = PLANS_METADATA[plan]
    allowed = set(ai_modules_for_plan(plan))
    modules = {}
    for key, m in AI_MODULES.items():
        modules[key] = {
            "allowed": key in allowed,
            "name": m["name"],
            "benefit": m["benefit"],
            "min_plan": m["min_plan"],
            "min_plan_name": PLANS_METADATA[m["min_plan"]]["name"],
            "route": m["route"],
        }
    return {
        "plan": plan,
        "plan_name": meta["name"],
        "plan_badge": meta["badge"],
        "stored_plan": eff["stored_plan"],
        "activated": eff["activated"],
        "expired": eff["expired"],
        "period_end": eff["period_end"],
        "days_left": eff["days_left"],
        "auto_renew": False,
        "ai_modules": modules,
        "ai_modules_allowed": sorted(allowed),
        # alias usado pelo front-end legado (canAccess)
        "features": {k: (k in allowed) for k in AI_MODULES},
        "features_details": {
            k: {
                "allowed": k in allowed,
                "min_plan": AI_MODULES[k]["min_plan"],
                "min_plan_name": PLANS_METADATA[AI_MODULES[k]["min_plan"]]["name"],
                "name": AI_MODULES[k]["name"],
                "description": AI_MODULES[k]["benefit"],
                "upsell_title": AI_MODULES[k]["name"],
                "upsell_desc": AI_MODULES[k]["benefit"],
            }
            for k in AI_MODULES
        },
        "is_start": plan == PLAN_START,
        "is_pro": plan == PLAN_PRO,
        "is_complete": plan == PLAN_COMPLETE,
    }
