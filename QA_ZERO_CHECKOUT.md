# Checkout Stripe live de 0 € (QA, só Start) — percurso separado

Objetivo: o Diego fazer **ele próprio** um Checkout Stripe live de total 0 €, para o plano **Start**, numa **conta nova**, sem
cobrança e sem abrir as vendas públicas. Código em `backend/qa_zero_checkout.py`; o checkout público e a sua validação não mudam.

## Garantias (todas no servidor)
- **Desligado por omissão.** Só funciona com `QA_ZERO_CHECKOUT_ENABLED=true` **e** configuração Stripe válida (`STRIPE_MODE` explícito
  coerente com a chave e `STRIPE_WEBHOOK_SECRET`). Não depende de `CHECKOUT_ENABLED` (as vendas públicas podem ficar fechadas).
  Desligado, todas as rotas respondem 404 e o webhook ignora sessões marcadas QA.
- **Token privado aleatório de uso único** (`qz_` + 256 bits), criado por Super Admin; só o SHA-256 fica guardado e o token em
  claro é mostrado uma vez. Expira (24 h por omissão, máx. 72 h) e pode ser revogado.
- **Reivindicado após login** e amarrado **atomicamente** ao primeiro utilizador/empresa: a troca `issued → claimed` é um
  `find_one_and_update`; uma empresa e um utilizador só se amarram uma vez. Só é aceite uma conta **criada depois da emissão do
  token**, sem plano, sem pagamentos/reservas/tentativas, não demo, administradora e com uma única empresa. Super Admin não reivindica.
  Falhas repetidas (5/hora) dão 429; todas as recusas têm a mesma mensagem.
- **Origem:** se o pedido trouxer `Origin`, tem de ser um dos `FRONTEND_URL`.
- **Cupão:** criado pelo servidor (`percent_off=100`, `duration=once`, `max_redemptions=1`, id derivado do token). Sem `customer_email`
  (o Stripe pede o e-mail na página). Sessão `mode=payment`, EUR, 15,90 €, metadados `qa_zero`.
- **Webhook** (depois de assinatura e `livemode` do evento **e** da sessão): só ativa o Start se coincidirem token em
  `session_created`, tenant, tentativa, reserva (`session_id`), `client_reference_id`, EUR, `amount_subtotal == 1590`,
  `amount_total == 0`, `payment_status == no_payment_required` **e** o Stripe (retrieve com `total_details.breakdown`) confirmar o
  desconto do cupão esperado (1590) e o cupão ser 100 % / 1 uso / `once`. Qualquer divergência → `needs_review`, nada ativado.
  Falha a verificar no Stripe → 503 (o Stripe reenvia). Ativação idempotente (`stripe_payments` único por sessão + claim de Start).
- Fora deste percurso um total 0 **continua a não ativar nada** (`not_paid` / `amount_mismatch`). Sem bypass para contas pagas ou demo.

## Revogação e expiração (efetivas durante a criação e a conclusão)
- Todas as transições são condicionais (`find_one_and_update`/`update_one` com filtro de estado e validade): `issued → claimed → session_created → redeeming → redeemed`.
  `revoked` só se aplica a `issued/claimed/session_created`; nenhuma gravação posterior sobrescreve `revoked`.
- **Criação:** a sessão Stripe leva `expires_at = min(validade do token − 1 min, agora + 2 h)` (o token precisa de ≥ 35 min; o Stripe exige ≥ 30 min)
  e a resposta do Stripe é validada **antes** de entregar o URL: EUR, subtotal 1590, **total 0**, desconto 1590 do nosso cupão e `expires_at` ≤ validade do token.
  Se falhar, a sessão é expirada, a reserva libertada e nenhum link é entregue. Se o token for revogado/expirar durante a criação, a gravação condicional falha,
  a sessão é expirada e nada é entregue.
- **Revogação:** expira a sessão no Stripe e liberta a reserva; um pagamento tardio acaba em `needs_review` (`token_revoked`).
- **Webhook:** a validade é confirmada no momento do evento autenticado (relógio do servidor e `event.created`) e a passagem a `redeeming` é condicional
  (estado vivo + não expirado); a revogação/expiração que chegue a meio vence. Depois de `redeeming` já não se revoga.
- **Falhas transitórias:** só `DuplicateKeyError` conta como duplicado. Qualquer outro erro (DB, rede) → 503 e o Stripe reenvia; o registo `processing` fica
  `interrupted` e o reenvio **retoma-o** (também se ficar `processing` > 120 s). A ativação e a conclusão são idempotentes (uma só `plan_activations`).

## Resume / recuperação de checkout
Uma reserva aberta **nunca** é devolvida pelo URL guardado. Antes de entregar qualquer link o servidor revalida no Stripe: sessão `open`, EUR, subtotal 1590,
total 0, desconto do **nosso** cupão (100 % / 1 uso / `once`), metadados/tentativa/empresa/token, `client_reference_id`, `expires_at` ≤ token e URL igual ao da
sessão associada; e só depois associa a sessão ao token com transição condicional (token vivo). Reserva que não é deste percurso (p.ex. checkout público) → 409
`qa_checkout_not_resumable`; sessão que falha a revalidação é expirada e não entregue (409); Stripe indisponível → 503 sem link; sessão expirada/completa → 409.
A recuperação depois de uma resposta de criação perdida usa o mesmo caminho (encontra a sessão pela tentativa, revalida, associa).

## SDK fixado (requirements.txt: `stripe==14.4.1`, API 2026-02-25.clover) vs 17.x
- 14.4.1: `StripeObject` **é** dict (`.get` existe, deprecado) e `to_dict()` **não** converte os itens de listas; 17.x: **não** é dict (sem `.get`). A validação usa
  uma conversão profunda própria (`_plain`) que funciona nos dois; há fixture explícita sem `.get` (17.x) e teste de contrato com o SDK instalado
  (corre a verificação da versão fixada quando o SDK instalado é o fixado). Suite corrida com 14.4.1 **e** com 17.1.0. Nenhuma dependência global foi alterada.
- O retrieve usa a API fixada do SDK (clover); eventos de endpoints noutra versão (dahlia) só identificam a sessão — a prova vem sempre do retrieve.

## Formato Stripe (SDK `stripe` 17.1.0, API 2026-11-18.endive; 14.4.1/clover igual quanto a `source.coupon`)
- Os objetos do SDK **não são dict** (sem `.get`): a validação converte para dict (`to_dict()`); há teste de regressão.
- `session.total_details.breakdown.discounts[].discount` é o objeto Discount: formato atual `discount.source = {type: "coupon", coupon: <id|objeto>}`;
  formato legado `discount.coupon` (eventos de endpoints com versão antiga). Ambos são aceites; `session.discounts[]` (`coupon`/`promotion_code`) tem de ser só o nosso cupão.
- As fixtures dos testes são construídas com `construct_from` segundo os tipos gerados do SDK (a mesma especificação OpenAPI). **Não** foram descarregadas as
  fixtures do `stripe-mock`/`stripe/openapi` (sem acesso a esse repositório nesta sessão): confirmar contra o Stripe real na primeira execução.

## Como usar (Diego)
1. Configurar (Render): `QA_ZERO_CHECKOUT_ENABLED=true` (o resto da configuração live já existe; `CHECKOUT_ENABLED` pode ficar `false`).
   O endpoint de webhook já subscreve `checkout.session.completed` (o evento de total 0 é o mesmo).
2. Como Super Admin: **Painel Super Admin → separador «Checkout QA 0 €» → «Emitir token»** (a UI mostra o token uma vez, com «Copiar»; também revoga). Não é preciso extrair palavra-passe nem token de sessão. *(Equivalente por API: `POST /api/superadmin/qa-zero/tokens`.)*
   *(Alternativa sem rota: `QA_ZERO_TOKEN_SHA256=<sha256 hex>` + `QA_ZERO_NOT_BEFORE` + `QA_ZERO_EXPIRES_AT` em ISO-8601 com fuso.)*
3. **Depois** de emitido o token, registar uma conta nova e fazer login.
4. Abrir `/qa-start`, colar o token, «Reivindicar», «Abrir checkout de 0 €» e concluir no Stripe.
5. Confirmar: Start ativo na conta (sem módulos de IA). Desligar `QA_ZERO_CHECKOUT_ENABLED` no fim.

## Não verificado contra o Stripe real
Testado só com Stripe falso. A confirmar na primeira execução: que uma sessão `payment` com cupão 100 % fecha sem cartão e que
`checkout.session.completed` chega com `payment_status = no_payment_required`, `amount_subtotal = 1590`, `amount_total = 0`, e que
`total_details.breakdown.discounts[].discount.coupon.id` existe no retrieve expandido. Se o Stripe devolver outra forma, o webhook
recusa (`needs_review`) sem ativar; nesse caso o Super Admin pode ativar o Start manualmente.
