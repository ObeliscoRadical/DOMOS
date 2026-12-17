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

## Regresso do Stripe e rewrite do site estático (Render)
**Problema:** o site existente (`https://domos-app.onrender.com/`) responde 200 em `/` mas **404** em `/planos` (e em qualquer rota interna) quando o pedido chega diretamente ao servidor: é um site estático sem fallback para `index.html`.

**Correção no código (sem depender do rewrite):** `success_url`/`cancel_url` passam a ser `FRONTEND_URL/?checkout=success|cancel` (a raiz existe sempre). O router (`RootRoute` em `frontend/src/App.js`, `lib/checkoutReturn.js`) redireciona **no cliente** para `/planos?checkout=…`; a navegação interna para `/planos` mantém-se. Sem sessão (expirada), guarda só o destino (`sessionStorage`, 2 h, só os dois valores válidos), vai para `/login` e, após o login, regressa a `/planos?checkout=…`; um login normal não herda destino. Valores como `?checkout=hack` são ignorados. **A query nunca é prova de pagamento:** a página só consulta o servidor (webhook assinado, `/billing/subscription`, `verify-checkout`); `cancel` apenas pede ao servidor para fechar a compra em aberto.
Alternativa menor considerada: manter `/planos` e exigir só o rewrite. Rejeitada porque faria o pagamento depender de uma configuração manual fora do código; a raiz funciona nos dois casos.

**Regressão:** `preview/e2e/checkout-return-static.js` serve o build com um servidor SEM fallback (só ficheiros existentes; `/planos`, `/login`, `/orcamentos` → 404) e cobre success, cancel, sucesso sem pagamento (nada é ativado), pagamento + webhook, sessão expirada → login → destino, login normal, valor inválido e a navegação interna para `/planos`. `backend/tests/test_domus_plans_local.py` confirma as URLs enviadas ao Stripe.

**As outras URLs têm a mesma necessidade?** Sim, para **abrir/recarregar diretamente**: `/login` (e o cadastro, que é um separador de `/login`), `/planos`, `/orcamentos`, … dão 404 ao recarregar (F5), ao usar marcadores ou ao abrir ligações externas. Entrar no site pela raiz e navegar funciona sem rewrite. Os links enviados a clientes — `/public/sign/<token>` (assinatura de propostas), `/pedido-servico`, `/privacidade` — **precisam do rewrite** para abrir.

**Ajuste no Render a aplicar no lançamento** (Static Site → Redirects/Rewrites no painel, ou `routes` no blueprint): regra **Rewrite**, Source `/*`, Destination `/index.html` (como já está na prévia em `render.yaml`). O rewrite não deve ser aplicado a `/api` — a API é outro serviço (`REACT_APP_BACKEND_URL`). Depois de aplicar: abrir `/planos`, `/login` e `/public/sign/x` diretamente e confirmar 200 com a SPA. Nada disto foi aplicado nesta etapa.
