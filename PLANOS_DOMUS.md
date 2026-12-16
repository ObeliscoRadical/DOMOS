# Planos Domus — notas de implementação (branch de prévia)

## Modelo comercial
| Plano | Preço | Cobrança | Módulos de IA |
|---|---|---|---|
| Domus Start | 15,90 € | uma única vez | 0 (tudo manual) |
| Domus Pro | +14,90 € | 30 dias, renovação **manual** | 4 |
| Domus Complete | +29,90 € | 30 dias, renovação **manual** | 8 |

Pro e Complete são alternativas adicionais ao Start (não se acumulam). Ao fim dos 30 dias o acesso volta a Start e os dados mantêm-se.

Módulos de IA (cada um corresponde a um ponto real de chamada ao modelo no servidor):
- **Pro e Complete:** `contabilista_ia`, `despesas_ia`, `faturas_ia`, `orcamentos_ia`
- **Só Complete:** `cfo_ia`, `analise_bancaria_ia`, `importacao_propostas_ia`, `importacao_faturas_stock_ia`

Fonte única da verdade: `backend/entitlements.py`. Autorização no servidor: `backend/ai_gate.py` (`require_ai_module`), chamada **antes** de qualquer leitura de ficheiro ou chamada ao modelo.

| Rota | Módulo |
|---|---|
| `POST /api/contabilista/chat` | contabilista_ia |
| `POST /api/expenses/extract`, `POST /api/expenses/ai-categorize` | despesas_ia |
| `POST /api/invoices/extract` | faturas_ia |
| `POST /api/price-lookup` | orcamentos_ia |
| `POST /api/cfo-virtual/analyze`, `/simulator` | cfo_ia |
| `POST /api/bank-analysis/upload` (PDF e categorização por IA; CSV/Excel/OFX seguem por regras, sem IA) | analise_bancaria_ia |
| `POST /api/proposal-import/extract` | importacao_propostas_ia |
| `POST /api/materials/import-invoice/extract` | importacao_faturas_stock_ia |

## Ativação (sem Stripe, sem cobrança)
Único caminho: `PUT /api/superadmin/companies/{id}/plan` com `{"plan": "start"|"pro"|"complete", "days": 1..31}` por um Super Admin **persistido** (`users.is_superadmin: true`).
- Start primeiro (pagamento único); Pro/Complete exigem Start ativado.
- Repetir o mesmo plano ainda válido prolonga a partir do fim atual (renovação manual); mudar de plano começa um período novo.
- A expiração é avaliada no momento de cada pedido (`resolve_effective_plan`): sem data de fim ou com data passada, nunca há acesso pago.
- Os utilizadores só podem `POST /api/billing/request-activation` (regista um pedido; não cobra nem contacta ninguém).
- Stripe: `create-checkout-session` devolve 503, `webhook` devolve 410, o portal é simulado. Nenhuma chamada ao Stripe.

## Testes locais (sem rede, sem Stripe, sem IA real)
```bash
cd backend
pip install mongomock-motor pytest httpx   # além do requirements.txt
python -m pytest tests/test_billing.py tests/test_superadmin.py tests/test_domus_plans_local.py -q
```
Usam Mongo simulado em memória e substituem o `LlmChat` por um contador, para provar que sem direito **não há nenhuma chamada** ao modelo.
