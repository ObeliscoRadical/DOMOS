# Lançamento de pagamentos — configuração, flag e transição de clientes antigos

## Variáveis (servidor)
| Variável | Valor | Efeito |
|---|---|---|
| `STRIPE_MODE` | `test` ou `live` — **explícita, obrigatória** | Nunca deduzida da chave. Sem ela (ou inválida) nada do Stripe funciona: novas compras 503, webhook 503. |
| `STRIPE_SECRET_KEY` | `sk_/rk_` + `test_/live_` | O prefixo tem de coincidir com `STRIPE_MODE`, senão a configuração é inválida (tudo fechado). |
| `STRIPE_WEBHOOK_SECRET` | `whsec_` do endpoint desse modo | Sem ele, webhook e checkout ficam fechados. |
| `CHECKOUT_ENABLED` | `true` ou `1` | **Abre NOVAS compras.** Desligada por omissão (qualquer outro valor = desligada). |
| `FRONTEND_URL`, `CORS_ORIGINS` | URLs do site | `success_url`/`cancel_url` usam o 1.º valor de `FRONTEND_URL`. |

## Invariantes (testados em `backend/tests/test_domus_plans_local.py`)
- Com chaves e modo válidos mas **sem** `CHECKOUT_ENABLED`: `POST /api/billing/create-checkout-session` → 503 `new_checkouts_disabled`; o Stripe nem é contactado; `GET /api/billing/plans` → `online_payments_enabled:false`.
- Desligar `CHECKOUT_ENABLED` **não bloqueia** o que já foi iniciado: o webhook assinado continua a ativar o plano pago, `checkout.session.expired` continua a libertar a reserva, e `verify-checkout`/`cancel-checkout` continuam a funcionar (`payments_reconciliation_enabled:true`; o front mostra «Verificar de novo»/«Cancelar» por este campo).
- Modo do Stripe: o webhook recusa (400, nada processado) eventos ou sessões cujo `livemode` esteja ausente, não seja booleano ou difira de `STRIPE_MODE`. Sessões criadas/lidas/expiradas/listadas com modo diferente **nunca** são prova (não libertam reservas nem são entregues ao cliente: criação → 409 `checkout_creation_unconfirmed`).
- Clientes antigos: nenhuma ativação por suposição, manual ou automática. Empresa sem `subscription`, `pending_plan`, `past_due`, `canceled` etc. continua sem acesso (402 do Start gate) até pagar o Start ou até uma ação **explícita** do Super Admin. Pro/Complete antigos sem data de fim valem só como Start; alias de nomes antigos mantêm-se.
- O sandbox/preview habilita explicitamente `STRIPE_MODE=test` e `CHECKOUT_ENABLED=true` em `preview/serve.py`; nada disto vem por omissão em produção.

## Auditoria agregada e somente leitura (antes do deploy)
`MONGO_URL=… DB_NAME=… python tools/audit_legacy_plans.py [--json] [--min-bucket 3]`
Só lê (`find` com projeção); imprime contagens por resultado (sem subscrição / não ativado / Start ativo / pago válido / pago sem validade), por plano+estado (valores desconhecidos como «outro»), quantas empresas o Start gate bloquearia e quantas têm campos Stripe na subscrição. Sem nomes, e-mails, NIF, ids, URLs, chaves; nunca imprime a ligação. Idealmente com um utilizador Mongo só de leitura.

## Sequência reversível sugerida (não executada)
1. Snapshot/backup da base e registo das variáveis e do deploy atuais.
2. Correr a auditoria; decidir (fora do código) o que fazer com cada grupo não ativado; decidir também o que fazer com subscrições recorrentes antigas no Stripe (o webhook novo ignora-as).
3. Deploy backend + frontend **sem** `CHECKOUT_ENABLED` e sem chaves live; confirmar `online_payments_enabled:false` e o comportamento das empresas legadas.
4. Definir `STRIPE_MODE=live`, chave e `STRIPE_WEBHOOK_SECRET` do endpoint live (checkout continua fechado). `POST` ao webhook sem assinatura → 400 (prova que o segredo foi carregado).
5. Abrir (`CHECKOUT_ENABLED=true`) só depois de confirmados repasses/IBAN e a política de legados; primeira compra real controlada pelo Diego.
6. Rollback: `CHECKOUT_ENABLED` removida = novas compras fechadas imediatamente (o que já foi iniciado continua a ser confirmado/reconciliado); depois, se preciso, redeploy da versão anterior. Os dados novos (`stripe_payments`, `checkout_locks`, `checkout_attempts`, `checkout_audit`, `entitlement_claims`) são aditivos.

> Os testes do sandbox (SDK ou CLI) provam o código, não a configuração real de produção.
