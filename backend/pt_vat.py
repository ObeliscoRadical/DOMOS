"""
Módulo: Deteção automática de IVA especial Portugal (Construção Civil).

Regras implementadas:
1. Autoliquidação IVA (Art.º 2.º, n.º 1, al. j) CIVA):
   - Empresa de construção civil adquire serviços
   - IVA = 0 com menção legal obrigatória na fatura
2. IVA 6% Reabilitação Urbana (Lista I do CIVA, verba 2.23):
   - Empreitadas em imóveis para habitação / reabilitação urbana
   - IVA = 6% em vez de 23%
"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from typing import Optional

pt_vat_router = APIRouter(prefix="/api/pt-vat", tags=["pt-vat"])

CONSTRUCTION_KEYWORDS = [
    "constru", "remodelac", "remodelação", "instalac", "instalação",
    "elétric", "eletric", "canaliza", "pintura", "carpint",
    "alvenaria", "serralharia", "telhado", "coberturas", "pavimentac",
    "pavimentação", "impermeabilizac", "isolamento", "climatizac",
    "avac", "hvac", "soldadura", "betão", "betonagem", "escavação",
    "demolição", "revestimento", "fachada", "estrutura metálica"
]

REHAB_KEYWORDS = [
    "reabilit", "restauro", "renovac", "renovação", "habitac", "habitação",
    "moradia", "apartamento", "residenci", "vivenda", "andar", "r/c",
    "cave", "habitacional", "prédio", "imóvel habitacional"
]


class VatCheckInput(BaseModel):
    client_name: Optional[str] = None
    client_nif: Optional[str] = None
    client_activity: Optional[str] = None
    work_description: Optional[str] = None
    work_type: Optional[str] = None
    is_company: Optional[bool] = None


class VatCheckResult(BaseModel):
    vat_rate: float
    vat_type: str
    legal_mention: Optional[str] = None
    alert_title: str
    alert_message: str
    confidence: str
    show_alert: bool


def _is_company_nif(nif: str) -> bool:
    if not nif:
        return False
    clean = nif.replace(" ", "").replace("-", "")
    if len(clean) != 9 or not clean.isdigit():
        return False
    return clean[0] in "56789"


def _matches_keywords(text: str, keywords: list) -> bool:
    if not text:
        return False
    t = text.lower()
    return any(kw in t for kw in keywords)


def create_pt_vat_router(get_current_user):
    @pt_vat_router.post("/check", response_model=VatCheckResult)
    async def check_vat(input: VatCheckInput, user=Depends(get_current_user)):
        """Analisa contexto e sugere regime de IVA correto para Portugal."""
        client_is_company = input.is_company
        if client_is_company is None and input.client_nif:
            client_is_company = _is_company_nif(input.client_nif)

        combined_text = " ".join(filter(None, [
            input.client_activity,
            input.work_description,
            input.work_type,
        ]))

        is_construction_work = _matches_keywords(combined_text, CONSTRUCTION_KEYWORDS)

        # Prioridade 1: Autoliquidação
        if client_is_company and is_construction_work:
            return VatCheckResult(
                vat_rate=0,
                vat_type="reverse_charge",
                legal_mention="IVA autoliquidado pelo adquirente nos termos do Art.º 2.º, n.º 1, al. j) do Código do IVA",
                alert_title="⚖️ Autoliquidação de IVA aplicável",
                alert_message="O cliente é uma empresa de construção/instalação. NÃO liquide IVA nesta fatura — aplique a menção legal de autoliquidação. O IVA é liquidado pelo adquirente.",
                confidence="high",
                show_alert=True,
            )

        # Prioridade 2: IVA 6% Reabilitação Urbana
        is_rehab = _matches_keywords(combined_text, REHAB_KEYWORDS)
        if is_rehab and not client_is_company:
            return VatCheckResult(
                vat_rate=6,
                vat_type="reduced",
                legal_mention="Taxa reduzida de IVA de 6% — Empreitadas de reabilitação urbana (Lista I do CIVA, verba 2.23)",
                alert_title="🏠 IVA 6% — Reabilitação Urbana",
                alert_message="Esta obra parece ser reabilitação/renovação em habitação. Poderá aplicar a taxa reduzida de 6% de IVA. Confirme os requisitos legais com o seu contabilista.",
                confidence="medium",
                show_alert=True,
            )

        # Default: 23%
        return VatCheckResult(
            vat_rate=23,
            vat_type="standard",
            legal_mention=None,
            alert_title="IVA 23% (taxa standard)",
            alert_message="Taxa de IVA standard de 23% aplicável.",
            confidence="high",
            show_alert=False,
        )

    return pt_vat_router
