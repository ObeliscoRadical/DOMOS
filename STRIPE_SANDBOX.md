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

## Pré-requisitos (iMac)
- Python 3.11+, Node 20+, npm, Git; Stripe CLI (`brew install stripe/stripe-cli/stripe`).
- Uma **conta sandbox do Stripe isolada** (a `obelisco-payments`): tem chaves, clientes e webhooks próprios, separados da conta live. Nunca use `--live` nem chaves `sk_live_`/`rk_live_` (o script e a prévia recusam-nas).
- Nenhuma chave em ficheiros, em argumentos de linha de comandos (ficam no histórico) ou no chat: só no terminal, via pedido sem eco.

## Ordem segura (3 terminais; 1 → 2 → 3, sem saltar)
**0. Uma vez — clonar e verificar (sem chaves, sem rede para o Stripe)**
```bash
git clone --branch claude/vibrant-davinci-dt8hof https://github.com/ObeliscoRadical/DOMOS.git domos-sandbox
cd domos-sandbox
bash preview/sandbox-preflight.sh
(cd preview/e2e && npm i playwright && npx playwright install chromium)
```
O `preflight` confirma branch, árvore limpa, versões, porta livre, Stripe CLI e que o terminal não tem chaves live. Resolva todos os «FALTA» antes de continuar.

**1. Terminal A — autenticar na conta SANDBOX e abrir o listener (primeiro)**
```bash
stripe login
stripe config --list
stripe listen --forward-to http://127.0.0.1:8001/api/billing/webhook --events checkout.session.completed,checkout.session.async_payment_succeeded,checkout.session.expired
```
- No `stripe login`, o navegador pede para autorizar: escolha a conta/sandbox **obelisco-payments** (não a conta live). Confirme em `stripe config --list` que o `account_id` é o do sandbox (o mesmo que o Dashboard mostra em modo de teste) e que não aparece nada de live.
- O `stripe listen` imprime `Ready! … Your webhook signing secret is whsec_…`. **Esse `whsec_` é do listener e é diferente do segredo de um endpoint do Dashboard.** Deixe o terminal aberto; mostra cada evento reencaminhado e a resposta HTTP (esperado 200). Enquanto a app não estiver em cima aparecem erros de ligação: é normal, só importam depois do passo 2.
- Se precisar de rever o segredo: `stripe listen --print-secret` (mostra-o só no seu terminal).

**2. Terminal B — arrancar o Domus local (a seguir ao listener)**
```bash
cd domos-sandbox
bash preview/run-sandbox.sh
```
O script pede, sem eco, `STRIPE_SECRET_KEY` (a chave **de teste** do sandbox: `sk_test_…` ou restrita `rk_test_…` com *Checkout Sessions: Write*; Dashboard do sandbox → Developers → API keys) e `STRIPE_WEBHOOK_SECRET` (o `whsec_…` do passo 1). Na primeira vez instala dependências e compila o front (alguns minutos). Está pronto quando aparecer «DOMOS API iniciada».
```bash
curl -s http://127.0.0.1:8001/__sandbox__/status    # sem chaves; deve mostrar "sandbox": true e "stripe_key_mode": "test"
```

**3. Terminal C — teste guiado (só depois de B pronto)**
```bash
cd domos-sandbox/preview/e2e
BASE=http://127.0.0.1:8001 node sandbox-checkout.js start pro complete
```
Abre o navegador; no Checkout do Stripe use o cartão de teste `4242 4242 4242 4242`, data futura, CVC `123`. O script espera o `checkout.session.completed` encaminhado pelo listener e verifica a ativação automática (Start sem IA, Pro 4 módulos, Complete 8) e que `needs_review` fica a 0. Cada plano é pago uma vez, com cartões de teste: nenhuma cobrança real.

**Encerrar:** `Ctrl+C` em C, B e A (por esta ordem). A base é em memória: reiniciar apaga as empresas fictícias (as sessões de teste ficam só no sandbox do Stripe).

## Se algo falhar
- `SANDBOX recusado…` → chave não é de teste ou `whsec_` em falta.
- Checkout não abre / 409 `checkout_creation_unconfirmed` → chave sem permissão *Checkout Sessions: Write* ou sem rede para `api.stripe.com`; a compra fica reservada de propósito (use «Verificar de novo» na página de Planos; não cria outra cobrança).
- Pago mas não ativa → o `stripe listen` não está a reencaminhar para a **mesma porta**, ou o `whsec_` colado é de outro listener; veja a resposta HTTP no Terminal A (400 = segredo errado, 503 = app sem segredo).
- Porta 8001 ocupada → `PORT=8002 bash preview/run-sandbox.sh` e `--forward-to http://127.0.0.1:8002/…` e `BASE=http://127.0.0.1:8002`.

## Verificações adicionais (opcionais)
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


---

## Opção B — QA local com a sessão OAuth da Stripe CLI (sem copiar chaves)

Para quem já fez `stripe login` **na conta sandbox** e não quer colocar chaves no Terminal. Vive só em `preview/`
(`stripe_cli_adapter.py`, `run-cli-sandbox.sh`, modo `PREVIEW_STRIPE=cli` em `serve.py`); nenhum módulo de produção muda,
e a Opção A (SDK, `PREVIEW_STRIPE=sandbox`, `run-sandbox.sh`) continua igual.

**Como funciona:** o servidor local executa `stripe checkout sessions create|retrieve|list|expire` (com `--idempotency domus-checkout-<attempt_id>`)
e `stripe get /v1/account`, com `STRIPE_*` removido do ambiente do subprocesso (assim nenhuma chave de ambiente substitui o OAuth).
O segredo de assinatura vem de `stripe listen --print-secret` e fica só em memória; o webhook local valida a assinatura real do listener.

**Salvaguardas:** exige confirmar o ID do sandbox (`acct_…`) e recusa se `stripe get /v1/account` devolver outro; nunca usa `--live` nem `--api-key`;
sem túneis nem dados reais; recusa qualquer objeto com `livemode` verdadeiro; recusa arrancar se existir `STRIPE_SECRET_KEY/API_KEY/WEBHOOK_SECRET` no ambiente;
nenhuma credencial em argumentos, saída ou registos (mensagens da CLI passam por redação); erros ambíguos (tempo limite, saída ilegível, 5xx) são «indeterminados» —
o comportamento de não libertar a reserva mantém-se.

**Ordem:**
1. Terminal A: `stripe config --list` (confirmar projeto) e `stripe listen --forward-to http://127.0.0.1:8001/api/billing/webhook --events checkout.session.completed,checkout.session.async_payment_succeeded,checkout.session.expired`
2. Terminal B: `STRIPE_SANDBOX_ACCOUNT_ID=acct_… bash preview/run-cli-sandbox.sh` (se omitir, pergunta o ID — não é segredo). Opcional: `STRIPE_CLI_PATH`, `STRIPE_CLI_PROJECT`.
3. Terminal C: `cd preview/e2e && BASE=http://127.0.0.1:8001 node sandbox-checkout.js start pro complete`

**Pressuposto a verificar:** o `whsec_` de `listen --print-secret` é o mesmo do listener em execução. Se o webhook devolver 400 no listener, o segredo diverge — pare e reporte.

**Testes do adaptador (CLI falsa, sem rede):** `preview/.venv/bin/python -m pytest preview/tests -q` — cobre sintaxe dos parâmetros, idempotência
(repetição devolve a mesma sessão; corpo diferente → `IdempotencyError`), retrieve/list com paginação/expire, mapeamento de erros e classificação definitivo/indeterminado,
recusa de `livemode`, ID de conta errado, ausência de `--live/--api-key/STRIPE_*`, sem segredos na saída, e arranque ponta a ponta de `serve.py` com webhook assinado.

> **Aviso:** este teste via CLI **não substitui validar a configuração do SDK de produção** (variáveis de ambiente, chave restrita com Checkout Sessions Write,
> versão da API, `STRIPE_WEBHOOK_SECRET` do endpoint real). A Opção A é a que exercita o caminho de código de produção. Dados de payout (Santander) continuam por confirmar no dashboard.
