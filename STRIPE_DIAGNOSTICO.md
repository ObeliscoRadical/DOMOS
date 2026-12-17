# Diagnóstico Stripe de execução única (sem cobrança, vendas fechadas)

Objetivo: provar, no serviço **existente** e com a chave Stripe que **já está no ambiente**, que (1) a chave consegue criar e expirar uma sessão Checkout, (2) o webhook recebe uma entrega **assinada** de `checkout.session.expired` e (3) nenhum plano, reserva ou tentativa mudou. **Nada foi chamado ao vivo a partir da sessão de desenvolvimento**: tudo abaixo foi testado com Stripe falso.

Código: `backend/stripe_diagnostic.py` (+ 3 linhas em `billing.py` e 3 em `server.py`). **Não há nova rota.** Separável da NVIDIA/OCR: está num commit só seu e não depende deles.

## O que faz (uma vez por `run_id`)
1. Pré-condições (falha fechada, sem tocar no Stripe): `run_id` válido (`a-z0-9-`, 8–40), `STRIPE_MODE` explícito, chave de prefixo coerente com o modo, `STRIPE_WEBHOOK_SECRET` presente, `FRONTEND_URL`, e **confirmação de modo** igual ao `STRIPE_MODE`.
2. Grava a marca do `run_id` em `stripe_diagnostics` **antes** de qualquer chamada ao Stripe (cada `run_id` corre no máximo uma vez; reinícios não repetem).
3. Resumo SHA-256 do estado que um pagamento alteraria (subscrições das empresas, reservas e nº de tentativas de checkout).
4. `Checkout.Session.create`: `mode=payment`, 1 linha de 0,50 € (mínimo do Stripe em EUR, **nunca cobrado** porque a sessão nunca é aberta), **sem** `customer`, `customer_email`, `payment_method_types` nem dados de cartão; metadados só `domos_diagnostic=true` e `run_id` (**sem `company_id`/`plan`**); `expires_at` a 30 min como rede de segurança; chave de idempotência `domos-diag-<run_id>`.
5. **A `url` nunca é lida, registada, gravada nem devolvida** (só se usa o `id`; guardado mascarado `cs_test_…abc123`).
6. `Session.expire` imediato (2 tentativas) e `Session.retrieve`: exige `status=expired`, `payment_status=unpaid`, `mode=payment`, `livemode` igual ao `STRIPE_MODE`, sem customer nem payment_intent.
7. Espera até 120 s pela entrega assinada do evento no webhook **existente**, que (depois de validar assinatura e `livemode`) só regista a entrega para sessões de diagnóstico e responde `{"received":true,"diagnostic":true}`; não toca em empresas, planos nem reservas.
8. Repete o resumo e compara. Estados finais: `passed`, `completed_without_webhook` (sessão criada/expirada mas o evento não chegou) ou `failed` (com o passo e só metadados do erro: classe, estado HTTP, código, request-id — nunca a mensagem do Stripe, que pode citar parte da chave).

## Menor caminho seguro no Render Free (sem shell)
1. Promover/instalar a versão com este commit (decisão tua; **não fiz merge nem deploy**).
2. **Antes de correr**, no painel Stripe (modo certo) abrir o endpoint do webhook e **subscrever também `checkout.session.expired`** (a documentação do repositório só lista `completed` e `async_payment_succeeded`; sem isto o resultado será `completed_without_webhook`, que ainda assim prova chave+criação+expiração).
3. No Render, definir **só** estas duas variáveis (não são segredos) e guardar (reinicia o serviço):
   - `STRIPE_DIAGNOSTIC_RUN_ID=<identificador novo, ex. diag-2026-12-18-a>`
   - `STRIPE_DIAGNOSTIC_MODE_CONFIRM=<o mesmo valor de STRIPE_MODE: test ou live>`
   `CHECKOUT_ENABLED` **não** se toca (vendas continuam fechadas).
4. Esperar ≈ 2 min após o arranque; recolher a evidência abaixo; **remover as duas variáveis**. (Um novo teste exige um `run_id` novo.)
5. Com shell (noutro ambiente): `python -m stripe_diagnostic --run-id <id> --confirm-mode <modo>` imprime o resumo.

## Evidência verificável (três fontes independentes, sem segredos)
- **Logs do Render** (linhas `STRIPE_DIAG run=<id> step=…`): `session_created`, `expired ok=True`, `finished state=passed webhook=True unchanged=True`.
- **MongoDB** `stripe_diagnostics` (`_id=<run_id>`): `state`, `session` (mascarada), `session_check`, `expired_event{event_id, received_at, signature_verified:true, livemode}`, `digest_before == digest_after`, `state_unchanged:true`.
- **Painel Stripe**: *Payments → Checkout sessions* (ou *Developers → Events*): sessão de 0,50 € com metadado `run_id`, estado **Expired**, sem cliente nem pagamento; *Webhooks → endpoint → Recent deliveries*: `checkout.session.expired` com resposta **200** e corpo `{"received":true,"diagnostic":true}`. Nenhum pagamento nem customer novo.

## Garantias testadas (`backend/tests/test_stripe_diagnostic.py`, Stripe falso, 21 testes)
- parâmetros exatos (payment, 50 cêntimos, sem customer/e-mail/cartão, metadados sem empresa/plano, expiração imediata antes de qualquer outra coisa);
- entrega **assinada** pelo webhook real da app; assinatura errada/ausente → 400; evento de outro modo → 400; evento de outra sessão ou repetido → não regista;
- planos/reservas intactos (inclusive com metadados maliciosos no evento) e `CHECKOUT_ENABLED` continua desligado;
- a URL da sessão, a chave, o segredo do webhook e o id completo da sessão **nunca** aparecem em BD, resposta, logs ou stdout;
- falhas (criação, expiração, modo errado, plano alterado a meio) → `failed` com explicação e só metadados; cada `run_id` corre uma vez; sem variável o arranque não faz nada; nenhuma rota nova.

## Limites honestos
- Só testado com Stripe falso; o comportamento real do Stripe (p. ex. `expires_at`, versão da API) só se confirma na execução real.
- Se `Session.expire` falhar nas 2 tentativas, a sessão fica aberta **até 30 min** (a `url` nunca foi aberta nem guardada) e o resumo diz-o em `note`.
- Em modo `live` cria-se uma sessão live de 0,50 € que **nunca** é aberta nem paga; não há cobrança possível sem abrir a `url`.
- O resumo de estado lê as empresas (pequeno nº); se alguém ativar um plano manualmente durante os ~2 min, o resultado fica `failed` (inconclusivo) e repete-se com novo `run_id`.
