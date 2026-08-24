"""
DOMOS Country Engine — Localização Regional & Internacionalização (2026).
Suporte a Portugal (PT), Espanha (ES) e Brasil (BR).
Metadados, moedas, regimes fiscais, normas técnicas e regras de cobrança.
"""
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone
import logging
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

logger = logging.getLogger(__name__)

country_router = APIRouter(prefix="/api/country-engine", tags=["country-engine"])

# Países Suportados
COUNTRY_PT = "PT"
COUNTRY_ES = "ES"
COUNTRY_BR = "BR"

SUPPORTED_COUNTRIES = [COUNTRY_PT, COUNTRY_ES, COUNTRY_BR]

COUNTRIES_METADATA: Dict[str, Dict[str, Any]] = {
    COUNTRY_PT: {
        "code": COUNTRY_PT,
        "name": "Portugal",
        "flag": "🇵🇹",
        "currency": {
            "code": "EUR",
            "symbol": "€",
            "format": "{val} €",
            "stripe_currency": "eur",
        },
        "default_locale": "pt-PT",
        "tax_identification": {
            "label": "NIF",
            "name": "Número de Identificação Fiscal",
            "placeholder": "Ex: 508123456 (empresa) ou 123456789 (particular)",
            "length": 9,
            "regex": r"^\d{9}$",
        },
        "tax_system": {
            "name": "IVA (Imposto sobre o Valor Acrescentado)",
            "standard_rate": 23.0,
            "intermediate_rate": 13.0,
            "reduced_rate": 6.0,
            "rates": [23.0, 13.0, 6.0, 0.0],
            "special_regimes": [
                {
                    "key": "reverse_charge",
                    "label": "Autoliquidação de IVA (Construção Civil)",
                    "legal_mention": "IVA autoliquidado pelo adquirente nos termos do Art.º 2.º, n.º 1, al. j) do CIVA",
                    "rate": 0.0,
                },
                {
                    "key": "reduced_rehab",
                    "label": "IVA 6% Reabilitação Urbana",
                    "legal_mention": "Taxa reduzida de IVA de 6% — Empreitadas de reabilitação urbana (Lista I do CIVA)",
                    "rate": 6.0,
                },
            ],
        },
        "technical_regulations": {
            "eletricidade": "Regras Técnicas das Instalações Elétricas de Baixa Tensão (RTIEBT) / DGEG",
            "ited": "Manual ITED 4.ª Edição / ANACOM",
            "cctv": "Lei n.º 34/2013 (Segurança Privada) / CNPD",
            "avac": "Regulamento de Desempenho Energético dos Edifícios de Habitação (REH) / TIM",
            "canalizacao": "Regulamento Geral dos Sistemas Públicos e Prediais de Água e Drenagem de Águas Residuais",
            "solar": "Decreto-Lei n.º 15/2022 (Autoconsumo e UPAC) / DGEG",
            "manutencao": "Decreto-Lei n.º 101-D/2020 (Edifícios) e Normas NP EN 13306",
            "outra": "Legislação e Regulamentos Técnicos Nacionais Aplicáveis",
        },
        "pricing": {
            "currency": "EUR",
            "symbol": "€",
            "start": {"monthly": 9.90, "yearly": 99.00, "cents_monthly": 990, "cents_yearly": 9900},
            "pro": {"monthly": 29.90, "yearly": 299.00, "cents_monthly": 2990, "cents_yearly": 29900},
            "complete": {"monthly": 59.90, "yearly": 599.00, "cents_monthly": 5990, "cents_yearly": 59900},
        },
    },
    COUNTRY_ES: {
        "code": COUNTRY_ES,
        "name": "España",
        "flag": "🇪🇸",
        "currency": {
            "code": "EUR",
            "symbol": "€",
            "format": "{val} €",
            "stripe_currency": "eur",
        },
        "default_locale": "es-ES",
        "tax_identification": {
            "label": "NIF / CIF / NIE",
            "name": "Número de Identificación Fiscal / Código de Identificación Fiscal",
            "placeholder": "Ej: B12345678 (empresa) o 12345678Z (autónomo)",
            "length": 9,
            "regex": r"^[A-Z0-9]{9}$",
        },
        "tax_system": {
            "name": "IVA (Impuesto sobre el Valor Añadido)",
            "standard_rate": 21.0,
            "intermediate_rate": 10.0,
            "reduced_rate": 4.0,
            "rates": [21.0, 10.0, 4.0, 0.0],
            "special_regimes": [
                {
                    "key": "inversion_sujeto_pasivo",
                    "label": "Inversión del Sujeto Pasivo (Construcción)",
                    "legal_mention": "Operación con inversión del sujeto pasivo conforme al Art. 84.Uno.2º.f de la Ley 37/1992 del IVA",
                    "rate": 0.0,
                },
                {
                    "key": "rehabilitacion_vivienda",
                    "label": "IVA Reducido 10% (Renovación y Reparación Vivienda)",
                    "legal_mention": "Tipo reducido del 10% de IVA aplicable a obras de renovación y reparación de viviendas particulares",
                    "rate": 10.0,
                },
                {
                    "key": "retencion_irpf",
                    "label": "Retención IRPF Autónomos (15% o 7%)",
                    "legal_mention": "Retención de IRPF aplicable en facturas entre profesionales",
                    "rate": -15.0,
                },
            ],
        },
        "technical_regulations": {
            "eletricidade": "Reglamento Electrotécnico para Baja Tensión (REBT) / Real Decreto 842/2002",
            "ited": "Reglamento Regulador de las Infraestructuras Comunes de Telecomunicaciones (ICT-2)",
            "cctv": "Reglamento General de Protección de Datos (RGPD) / AEPD y Ley de Seguridad Privada",
            "avac": "Reglamento de Instalaciones Térmicas en los Edificios (RITE) / RD 1027/2007",
            "canalizacao": "Código Técnico de la Edificación (CTE DB-HS Salubridad / Suministro de agua)",
            "solar": "Real Decreto 244/2019 (Autoconsumo Eléctrico) y CTE DB-HE Ahorro de Energía",
            "manutencao": "Normas UNE-EN 13306 y Prevención de Riesgos Laborales (PRL - Ley 31/1995)",
            "outra": "Código Técnico de la Edificación (CTE) y normativa autonómica aplicable",
        },
        "pricing": {
            "currency": "EUR",
            "symbol": "€",
            "start": {"monthly": 9.90, "yearly": 99.00, "cents_monthly": 990, "cents_yearly": 9900},
            "pro": {"monthly": 29.90, "yearly": 299.00, "cents_monthly": 2990, "cents_yearly": 29900},
            "complete": {"monthly": 59.90, "yearly": 599.00, "cents_monthly": 5990, "cents_yearly": 59900},
        },
    },
    COUNTRY_BR: {
        "code": COUNTRY_BR,
        "name": "Brasil",
        "flag": "🇧🇷",
        "currency": {
            "code": "BRL",
            "symbol": "R$",
            "format": "R$ {val}",
            "stripe_currency": "brl",
        },
        "default_locale": "pt-BR",
        "tax_identification": {
            "label": "CNPJ / CPF",
            "name": "Cadastro Nacional da Pessoa Jurídica / Cadastro de Pessoas Físicas",
            "placeholder": "Ex: 12.345.678/0001-90 (PJ) ou 123.456.789-00 (PF)",
            "length": 18,
            "regex": r"^(\d{2}\.\d{3}\.\d{3}\/\d{4}\-\d{2}|\d{3}\.\d{3}\.\d{3}\-\d{2}|\d{11}|\d{14})$",
        },
        "tax_system": {
            "name": "ISS / Regime Tributário Brasileiro (Simples Nacional / Presumido)",
            "standard_rate": 5.0,  # Média ISS municipal
            "intermediate_rate": 3.0,
            "reduced_rate": 2.0,
            "rates": [5.0, 3.0, 2.0, 0.0],
            "special_regimes": [
                {
                    "key": "simples_nacional",
                    "label": "Simples Nacional (Anexo III ou IV)",
                    "legal_mention": "Documento emitido por ME ou EPP optante pelo Simples Nacional — LC 123/2006",
                    "rate": 0.0,
                },
                {
                    "key": "retencao_inss_11",
                    "label": "Retenção de INSS na Fonte (11% Cessão de Mão de Obra)",
                    "legal_mention": "Retenção de 11% de INSS na fonte conforme Instrução Normativa RFB nº 2.110/2022",
                    "rate": 11.0,
                },
                {
                    "key": "retencao_iss_fonte",
                    "label": "ISS Retido na Fonte pelo Tomador",
                    "legal_mention": "ISS retido na fonte pelo tomador conforme legislação municipal vigente",
                    "rate": 5.0,
                },
            ],
        },
        "technical_regulations": {
            "eletricidade": "NR-10 (Segurança em Instalações e Serviços em Eletricidade) e NBR 5410 (ABNT)",
            "ited": "Normas NBR 14565 (Cabeamento Estruturado) e Anatel",
            "cctv": "Lei Geral de Proteção de Dados (LGPD - Lei 13.709/2018) e NBR 5410",
            "avac": "PMOC (Plano de Manutenção, Operação e Controle - Lei 13.589/2018) e NBR 16401",
            "canalizacao": "NBR 5626 (Instalação Predial de Água Fria) e NBR 8160 (Esgoto Sanitário)",
            "solar": "Resolução Normativa ANEEL nº 1.000/2021 e NR-35 (Trabalho em Altura)",
            "manutencao": "NR-18 (Condições e Meio Ambiente de Trabalho na Indústria da Construção) e ART/CREA",
            "outra": "Normas Regulamentadoras MTE e ABNT aplicáveis",
        },
        "pricing": {
            "currency": "BRL",
            "symbol": "R$",
            "start": {"monthly": 49.90, "yearly": 499.00, "cents_monthly": 4990, "cents_yearly": 49900},
            "pro": {"monthly": 149.90, "yearly": 1490.00, "cents_monthly": 14990, "cents_yearly": 149000},
            "complete": {"monthly": 299.90, "yearly": 2990.00, "cents_monthly": 29990, "cents_yearly": 299000},
        },
    },
}

def resolve_country(code_or_doc: Optional[str]) -> str:
    """Normaliza o código do país ou resolve pelo documento (NIF/CNPJ)."""
    if not code_or_doc:
        return COUNTRY_PT
    clean = code_or_doc.strip().upper()
    if clean in SUPPORTED_COUNTRIES:
        return clean
    if "/" in clean or "-" in clean or len(clean) in (11, 14, 18):
        return COUNTRY_BR
    return COUNTRY_PT

def get_country_config(country_code: str = COUNTRY_PT) -> Dict[str, Any]:
    code = resolve_country(country_code)
    return COUNTRIES_METADATA.get(code, COUNTRIES_METADATA[COUNTRY_PT])

class CountryUpdateInput(BaseModel):
    country: str

def create_country_router(db, get_current_user, raw_db):

    @country_router.get("/config")
    async def get_current_country_config(user=Depends(get_current_user)):
        """Retorna a configuração completa do país da empresa autenticada."""
        company_id = user.get("company_id")
        company = await raw_db.companies.find_one({"id": company_id}, {"_id": 0}) if company_id else None
        country_code = (company or {}).get("country") or COUNTRY_PT
        config = get_country_config(country_code)
        return {
            "current_country": country_code,
            "config": config,
            "available_countries": [
                {"code": c["code"], "name": c["name"], "flag": c["flag"], "currency": c["currency"]["code"]}
                for c in COUNTRIES_METADATA.values()
            ],
        }

    @country_router.put("/country")
    async def update_company_country(input: CountryUpdateInput, user=Depends(get_current_user)):
        """Atualiza o país de operação da empresa."""
        company_id = user.get("company_id")
        if not company_id:
            raise HTTPException(status_code=400, detail="Empresa não identificada")

        country_code = resolve_country(input.country)
        if country_code not in SUPPORTED_COUNTRIES:
            raise HTTPException(status_code=400, detail="País não suportado")

        await raw_db.companies.update_one(
            {"id": company_id},
            {"$set": {
                "country": country_code,
                "country_updated_at": datetime.now(timezone.utc).isoformat(),
            }}
        )
        logger.info("Empresa %s atualizou país para %s", company_id, country_code)
        return {
            "success": True,
            "country": country_code,
            "config": get_country_config(country_code),
            "message": f"País de operação atualizado para {COUNTRIES_METADATA[country_code]['name']} {COUNTRIES_METADATA[country_code]['flag']}",
        }

    return country_router
