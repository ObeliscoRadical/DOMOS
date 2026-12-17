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

## Ativação
Duas vias, ambas com a mesma lógica (`backend/plan_activation.py`): Start primeiro (pagamento único); Pro/Complete exigem Start ativado; repetir o mesmo plano válido prolonga a partir do fim atual; mudar de plano começa um período novo; expiração avaliada a cada pedido (`resolve_effective_plan`).
1. **Stripe (automática):** `POST /api/billing/create-checkout-session {plan_id}` (só admin da empresa; preço sempre do servidor) → Checkout de pagamento único → `POST /api/billing/webhook` (assinatura obrigatória; `checkout.session.completed`/`async_payment_succeeded`, `payment_status=paid`, valor e moeda iguais aos do servidor; idempotente por sessão em `stripe_payments`; casos estranhos ficam `needs_review`, sem ativar). Precisa de `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET` e `FRONTEND_URL`; sem eles o checkout devolve 503 e o webhook 503.
2. **Manual:** `PUT /api/superadmin/companies/{id}/plan` com `{"plan", "days": 1..31}` por um Super Admin **persistido** (`users.is_superadmin: true`).
- Não existe pedido manual de ativação (`/api/billing/request-activation` foi removido). Com vendas fechadas (`CHECKOUT_ENABLED` desligado) a página de Planos mostra «Compras indisponíveis de momento» e nada é registado; um pedido antigo gravado na empresa não é lido nem bloqueia «Comprar». O plano só é ativado pelo webhook assinado do Stripe com `payment_status == paid` (ou ação explícita do Super Admin).
- Nenhuma subscrição recorrente: cada renovação é um novo pagamento.

## Testes locais (sem rede, Stripe simulado com assinatura real, sem IA real)
```bash
cd backend
pip install mongomock-motor pytest httpx   # além do requirements.txt
python -m pytest tests/test_billing.py tests/test_superadmin.py tests/test_domus_plans_local.py -q
```
Usam Mongo simulado em memória e substituem o `LlmChat` por um contador, para provar que sem direito **não há nenhuma chamada** ao modelo.
