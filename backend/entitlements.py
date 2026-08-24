"""
DOMOS Entitlement Engine & Monetization Layer (2026).
Definição única da verdade para Planos, Limites, Features, Upsell e Regras de Negócio.
Suporta Start (€9,90/mês), Pro (€29,90/mês) e Complete (€59,90/mês).
"""
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone
import logging

logger = logging.getLogger(__name__)

# ── DEFINIÇÃO DOS PLANOS E PREÇOS ─────────────────────────────────────────────
PLAN_START = "start"
PLAN_PRO = "pro"
PLAN_COMPLETE = "complete"

# Mapeamento e retrocompatibilidade de nomes de planos antigos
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

PLANS_METADATA: Dict[str, Dict[str, Any]] = {
    PLAN_START: {
        "id": PLAN_START,
        "name": "DOMOS Start",
        "tagline": "A porta de entrada simples e funcional para profissionais e pequenos prestadores",
        "price_monthly": 9.90,
        "price_yearly": 99.00,
        "currency": "EUR",
        "badge": "Entrada",
        "is_popular": False,
        "description": "Comece a organizar os seus clientes, agenda, intervenções e orçamentos essenciais com baixo investimento.",
        "max_activities": 1,
        "limits": {
            "max_users": 2,
            "max_active_works": 5,
            "max_activities": 1,
            "max_ai_invoices_per_month": 20,
            "max_storage_mb": 1000,
        },
        "highlights": [
            "1 Atividade Profissional personalizada",
            "Até 2 utilizadores / técnicos",
            "Gestão de Clientes e Agenda",
            "Pedidos de Serviço & Intervenções Essenciais",
            "Orçamentos e Propostas com assinatura digital",
            "Dashboard Operacional Básico",
            "Exportação de relatórios PDF",
        ],
    },
    PLAN_PRO: {
        "id": PLAN_PRO,
        "name": "DOMOS Pro",
        "tagline": "Gerencie a sua operação com controle profissional de obras, materiais e equipas",
        "price_monthly": 29.90,
        "price_yearly": 299.00,
        "currency": "EUR",
        "badge": "Recomendado",
        "is_popular": True,
        "description": "Ideal para empresas técnicas que precisam de gestão de obras, controlo de custos, materiais e equipas em campo.",
        "max_activities": 3,
        "limits": {
            "max_users": 10,
            "max_active_works": 25,
            "max_activities": 3,
            "max_ai_invoices_per_month": 150,
            "max_storage_mb": 10000,
        },
        "highlights": [
            "Tudo do plano Start",
            "Até 3 Atividades Profissionais simultâneas",
            "Até 10 utilizadores / técnicos",
            "Gestão Completa de Obras e Caixa da Obra",
            "Gestão de Materiais, Stock e Preços de Compra",
            "Ponto com GPS & Portal do Técnico em tempo real",
            "Manutenção Preventiva & Gestão de Ativos",
            "KPIs Operacionais e Guias de Transporte AT",
            "Exportação de OCR de Talão para Obra",
        ],
    },
    PLAN_COMPLETE: {
        "id": PLAN_COMPLETE,
        "name": "DOMOS Complete",
        "tagline": "Todo o poder e inteligência do DOMOS para administrar e expandir a sua empresa",
        "price_monthly": 59.90,
        "price_yearly": 599.00,
        "currency": "EUR",
        "badge": "Plataforma Total",
        "is_popular": False,
        "description": "O DOMOS inteiro sem restrições: multisserviços ilimitados, CFO Virtual com IA, Contabilista, Análise Bancária e Salários.",
        "max_activities": 99,
        "limits": {
            "max_users": 9999,
            "max_active_works": 9999,
            "max_activities": 99,
            "max_ai_invoices_per_month": 9999,
            "max_storage_mb": 100000,
        },
        "highlights": [
            "Tudo do plano Pro",
            "Todas as Atividades Profissionais ilimitadas",
            "Utilizadores e Obras ilimitadas",
            "CFO Virtual com IA Preditiva de Fluxo de Caixa",
            "Contabilista IA com validação fiscal Portugal",
            "Análise e Reconciliação Bancária automatizada",
            "Processamento Salarial, Créditos e Custos Fixos",
            "Ponto de Equilíbrio e Pipeline de Negociação 360°",
            "Suporte prioritário e onboarding dedicado",
        ],
    },
}

# ── MATRIZ CENTRALIZADA DE FEATURES (ENTITLEMENTS) ────────────────────────────
# Mínimo plano requerido: 'start' | 'pro' | 'complete'
# Se start => disponível em todos. Se pro => pro + complete. Se complete => apenas complete.
FEATURE_MATRIX: Dict[str, Dict[str, Any]] = {
    # Módulo Clientes / Operação Básica
    "dashboard_basic": {
        "min_plan": PLAN_START,
        "module": "dashboard",
        "name": "Dashboard Básico",
        "description": "Visão geral de ordens de serviço, clientes e agenda.",
    },
    "clients": {
        "min_plan": PLAN_START,
        "module": "obras",
        "name": "Gestão de Clientes",
        "description": "Fichas de clientes, contactos e histórico essencial.",
    },
    "agenda": {
        "min_plan": PLAN_START,
        "module": "agenda",
        "name": "Agenda de Intervenções",
        "description": "Calendário de agendamento de serviços.",
    },
    "service_orders_basic": {
        "min_plan": PLAN_START,
        "module": "obras",
        "name": "Pedidos de Serviço Essenciais",
        "description": "Abertura e conclusão de pedidos de assistência técnica.",
    },
    "orcamentos_basic": {
        "min_plan": PLAN_START,
        "module": "orcamentos",
        "name": "Orçamentos & Propostas Básicas",
        "description": "Criação de orçamentos e envio com assinatura digital.",
    },
    "single_industry": {
        "min_plan": PLAN_START,
        "module": "configuracoes",
        "name": "1 Setor Profissional",
        "description": "Personalização dinâmica para 1 setor de atividade.",
    },

    # Módulo Pro: Gestão Profissional de Obras e Campo
    "multi_industry_3": {
        "min_plan": PLAN_PRO,
        "module": "configuracoes",
        "name": "Até 3 Setores Profissionais",
        "description": "Combinação simultânea de até 3 especialidades técnicas.",
        "upsell_title": "Expanda para Multisserviços",
        "upsell_desc": "Atue em até 3 especialidades em simultâneo (ex: Eletricidade + CCTV + AVAC) sem trocar de conta.",
    },
    "works_management": {
        "min_plan": PLAN_PRO,
        "module": "obras",
        "name": "Gestão Avançada de Obras",
        "description": "Acompanhamento detalhado de obras, fases e despesas.",
        "upsell_title": "Controle Obras de Ponta a Ponta",
        "upsell_desc": "Faça o acompanhamento integral de obras, etapas de execução e rentabilidade.",
    },
    "caixa_obra": {
        "min_plan": PLAN_PRO,
        "module": "obras",
        "name": "Caixa da Obra & Custos Reais",
        "description": "Registo de despesas e materiais imputados diretamente por obra.",
        "upsell_title": "Rentabilidade e Caixa da Obra",
        "upsell_desc": "Saiba o lucro exato de cada obra em tempo real e associe compras automaticamente.",
    },
    "materials_catalog": {
        "min_plan": PLAN_PRO,
        "module": "materiais",
        "name": "Catálogo de Materiais e Stock",
        "description": "Base de dados de materiais, custos de compra e histórico.",
        "upsell_title": "Controlo Profissional de Materiais",
        "upsell_desc": "Faça gestão de stock, listas de preços de fornecedores e margens de venda.",
    },
    "tech_portal_gps": {
        "min_plan": PLAN_PRO,
        "module": "tech_portal",
        "name": "Portal do Técnico & Ponto GPS",
        "description": "Aplicação de campo para técnicos com picagem de ponto GPS e rota ao cliente.",
        "upsell_title": "Equipas de Campo Conectadas",
        "upsell_desc": "Dê acesso aos seus técnicos para consultar ordens de trabalho e registar tempos no telemóvel.",
    },
    "transport_guides": {
        "min_plan": PLAN_PRO,
        "module": "transporte_guias",
        "name": "Guias de Transporte AT",
        "description": "Emissão de guias de transporte de mercadorias em conformidade.",
        "upsell_title": "Guias de Transporte",
        "upsell_desc": "Emita guias para transporte de materiais e ferramentas em viaturas de serviço.",
    },
    "preventive_maintenance": {
        "min_plan": PLAN_PRO,
        "module": "obras",
        "name": "Manutenção Preventiva & Ativos",
        "description": "Planeamento de rondas preventivas, checklists e gestão de equipamentos.",
        "upsell_title": "Manutenção Preventiva e Ativos",
        "upsell_desc": "Controle contratos com SLAs, inspeções periódicas e histórico por equipamento.",
    },
    "kpis_operacionais": {
        "min_plan": PLAN_PRO,
        "module": "relatorios",
        "name": "KPIs Operacionais & Relatórios",
        "description": "Indicadores de produtividade, tempos de resposta e custos de mão de obra.",
        "upsell_title": "KPIs e Relatórios de Gestão",
        "upsell_desc": "Visualize métricas operacionais para otimizar o rendimento da sua equipa.",
    },

    # Módulo Complete: CFO, Inteligência Financeira e Contabilidade Total
    "multi_industry_unlimited": {
        "min_plan": PLAN_COMPLETE,
        "module": "configuracoes",
        "name": "Multisserviços Ilimitados",
        "description": "Todos os setores de atividade combinados sem qualquer restrição.",
        "upsell_title": "Plataforma Total Multitécnica",
        "upsell_desc": "Ative quantos ramos de atividade precisar sem qualquer limite.",
    },
    "cfo_virtual": {
        "min_plan": PLAN_COMPLETE,
        "module": "financeiro",
        "name": "CFO Virtual com IA",
        "description": "Previsão de tesouraria, alerta de insolvência e análise de risco.",
        "upsell_title": "CFO Virtual com Inteligência Financeira",
        "upsell_desc": "Tenha um diretor financeiro com IA a monitorizar a liquidez e alertar riscos de caixa.",
    },
    "contabilista_ia": {
        "min_plan": PLAN_COMPLETE,
        "module": "contabilista",
        "name": "Contabilista IA",
        "description": "Validação de regras fiscais de Portugal, autoliquidação e enquadramento de IVA.",
        "upsell_title": "Assistente Contabilista IA",
        "upsell_desc": "Automatize a triagem de documentos fiscais e garanta conformidade fiscal.",
    },
    "bank_analysis": {
        "min_plan": PLAN_COMPLETE,
        "module": "financeiro",
        "name": "Análise & Reconciliação Bancária",
        "description": "Importação de extratos bancários e reconciliação automática com faturas.",
        "upsell_title": "Reconciliação Bancária Automática",
        "upsell_desc": "Conecte ou importe extratos e concilie recebimentos e pagamentos num clique.",
    },
    "salarios_rh": {
        "min_plan": PLAN_COMPLETE,
        "module": "salarios",
        "name": "Processamento Salarial & RH",
        "description": "Gestão de vencimentos, subsídios de alimentação, faltas e adiantamentos.",
        "upsell_title": "Gestão Completa de Salários e RH",
        "upsell_desc": "Automatize o cálculo de vencimentos, horas extras e créditos da equipa.",
    },
    "breakeven_pipeline": {
        "min_plan": PLAN_COMPLETE,
        "module": "ponto_equilibrio",
        "name": "Ponto de Equilíbrio & Pipeline 360°",
        "description": "Cálculo exato de custos fixos/variáveis para margem de segurança e pipeline.",
        "upsell_title": "Ponto de Equilíbrio & Pipeline",
        "upsell_desc": "Descubra quanto a sua empresa precisa faturar por dia para cobrir custos e lucrar.",
    },
    "financial_dashboard_advanced": {
        "min_plan": PLAN_COMPLETE,
        "module": "financeiro",
        "name": "Dashboard Financeiro Avançado",
        "description": "Contas previstas, custos recorrentes e análise de margem líquida global.",
        "upsell_title": "Visão Financeira Total",
        "upsell_desc": "Relatórios consolidados de tesouraria, margens operacionais e projeções.",
    },
}

PLAN_RANK = {
    PLAN_START: 1,
    PLAN_PRO: 2,
    PLAN_COMPLETE: 3,
}

def normalize_plan_name(plan_str: Optional[str]) -> str:
    """Normaliza nomes de planos para 'start', 'pro' ou 'complete'."""
    if not plan_str:
        return PLAN_START
    clean = str(plan_str).lower().strip()
    return PLAN_ALIASES.get(clean, PLAN_START)

def get_plan_rank(plan_name: str) -> int:
    norm = normalize_plan_name(plan_name)
    return PLAN_RANK.get(norm, 1)

def is_feature_allowed_for_plan(feature_key: str, plan_name: str) -> bool:
    """Verifica se uma feature é permitida no plano."""
    feature = FEATURE_MATRIX.get(feature_key)
    if not feature:
        # Feature não listada é considerada padrão/livre
        return True
    min_plan = feature.get("min_plan", PLAN_START)
    return get_plan_rank(plan_name) >= get_plan_rank(min_plan)

def get_plan_entitlements(plan_name: str, company: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Gera o payload completo de entitlements para o frontend e backend.
    """
    normalized_plan = normalize_plan_name(plan_name)
    plan_meta = PLANS_METADATA.get(normalized_plan, PLANS_METADATA[PLAN_START])
    
    # Avalia cada feature da matriz
    features_access: Dict[str, bool] = {}
    features_details: Dict[str, Dict[str, Any]] = {}
    for f_key, f_data in FEATURE_MATRIX.items():
        allowed = is_feature_allowed_for_plan(f_key, normalized_plan)
        features_access[f_key] = allowed
        min_p = f_data["min_plan"]
        features_details[f_key] = {
            "allowed": allowed,
            "min_plan": min_p,
            "min_plan_name": PLANS_METADATA.get(min_p, {}).get("name", min_p),
            "name": f_data.get("name"),
            "description": f_data.get("description"),
            "upsell_title": f_data.get("upsell_title"),
            "upsell_desc": f_data.get("upsell_desc"),
        }

    return {
        "plan": normalized_plan,
        "plan_name": plan_meta["name"],
        "plan_badge": plan_meta["badge"],
        "price_monthly": plan_meta["price_monthly"],
        "max_activities": plan_meta["max_activities"],
        "limits": plan_meta["limits"],
        "features": features_access,
        "features_details": features_details,
        "is_start": normalized_plan == PLAN_START,
        "is_pro": normalized_plan == PLAN_PRO,
        "is_complete": normalized_plan == PLAN_COMPLETE,
    }
