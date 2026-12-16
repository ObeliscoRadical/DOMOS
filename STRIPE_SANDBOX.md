# Teste do Checkout e do webhook no sandbox do Stripe (local, sem cobrança real)

Base: branch de revisão `claude/vibrant-davinci-dt8hof`. Tudo corre **na sua máquina**: Domus local (Mongo em memória, dados fictícios, IA e canais de saída falsos) + Stripe **em modo de teste**. Sem serviços Render, sem túnel público, sem `main`/produção.

## Rota real e eventos que o código aceita
- **Webhook:** `POST /api/billing/webhook` (localmente `http://127.0.0.1:8001/api/billing/webhook`). Exige `Stripe-Signature` válida (HMAC com `STRIPE_WEBHOOK_SECRET`); sem segredo → 503, sem assinatura/errada → 400.
- **Eventos tratados:**
  - `checkout.session.completed` e `checkout.session.async_payment_succeeded` → ativam o plano **só se** `payment_status == paid`, valor e moeda iguais aos do servidor (Start 1590 / Pro 1490 / Complete 2990 cêntimos, EUR) e `metadata.company_id`/`metadata.plan` válidos; idempotente por `session.id`. Casos duvidosos (valor errado, 2.º Start, extras sobrepostos) ficam `needs_review`, sem ativar.
  - `checkout.session.expired` → liberta a reserva de compra em aberto dessa sessão.
  - Qualquer outro tipo → `200 {"ignored": …}` (não é preciso subscrevê-los).
- **Checkout:** `POST /api/billing/create-checkout-session` (modo `payment`, EUR, pagamento único). A chave usada precisa de **Checkout Sessions: Write** (criar, consultar, listar e expirar sessões — o código faz as quatro operações para reconciliar compras).
- **Retorno:** `FRONTEND_URL/planos?checkout=success|cancel` (a prévia define `FRONTEND_URL` = origem local).

## Como correr (reprodutível)
Num terminal seu (as chaves nunca passam pelo chat nem ficam em ficheiros):
```bash
# Terminal A — Stripe CLI (uma vez: stripe login, conta Obelisco, modo de teste/sandbox «obelisco-payments»)
stripe listen --forward-to http://127.0.0.1:8001/api/billing/webhook   # mostra o whsec_… (guarde-o só no terminal)
```
```bash
# Terminal B — Domus local (pede as chaves sem eco; recusa sk_live_/rk_live_)
git clone --branch claude/vibrant-davinci-dt8hof https://github.com/ObeliscoRadical/DOMOS.git domos-sandbox
cd domos-sandbox && git checkout e082c62 && bash preview/run-sandbox.sh   # e082c62 já inclui o modo sandbox; commits seguintes só mexem em documentação
```
```bash
# Terminal C — passo a passo guiado (abre o navegador; cartão de teste 4242 4242 4242 4242)
cd preview/e2e && npm i playwright && BASE=http://127.0.0.1:8001 node sandbox-checkout.js start pro complete
```
- Estado seguro (sem chaves): `http://127.0.0.1:8001/__sandbox__/status` (modo, rota, eventos aceites, contadores de pagamentos e `needs_review`).
- Auto-teste da rota do webhook sem falar com o Stripe: `STRIPE_WEBHOOK_SECRET=whsec_… BASE=http://127.0.0.1:8001 node preview/e2e/sandbox-webhook-selftest.js`.
- Idempotência real: `stripe events resend evt_…` e confirmar que `stripe_payments` não aumenta.
- Pagamento assíncrono (opcional): método de teste assíncrono dispara `async_payment_succeeded`.
- Expiração: no Dashboard de teste, expirar uma sessão aberta → `checkout.session.expired` liberta a reserva.

## Já provado sem credenciais (nesta preparação)
Com segredos fictícios locais: arranque em modo sandbox, recusa sem chaves / com chave live, `/__sandbox__/status`, e a rota real do webhook (assinatura errada/ausente → 400, evento ignorado, valor errado → `needs_review`, Start assinado ativa, reentrega idempotente, 2.º Start → `needs_review`).

## O que falta (só com credenciais, na máquina do Diego)
1. `STRIPE_SECRET_KEY` de **teste** (`sk_test_…`, ou restrita `rk_test_…` com Checkout Sessions: Write) do sandbox `obelisco-payments`.
2. `STRIPE_WEBHOOK_SECRET` (`whsec_…`) do `stripe listen` acima.
3. Executar o passo C e anotar: redirecionamento para `checkout.stripe.com` com `cs_test_…`, ativação automática, `needs_review == 0`, reenvio idempotente.
Fica de fora, como combinado: endpoint de webhook no Dashboard (exige URL pública), produção e Render, repasses para o Santander (confirmar no painel; não foram presumidos).
