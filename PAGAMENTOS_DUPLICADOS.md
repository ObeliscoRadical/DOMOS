# Prevenção de cobrança duplicada (Stripe Checkout, pagamento único)

Verificado só com **Stripe falso**, dados fictícios, sem chaves e sem cobranças reais.

## Problema encontrado (reteste do SHA `1e9a0df`)
Reabrir a compra do Start enquanto a primeira estava pendente criava uma 2.ª sessão. Se o ambiente de teste marcava as
duas como pagas, ambas eram aceites, apesar de só existir um direito de Start. A causa era dupla: o checkout não tinha
memória da compra em aberto e o webhook aceitava qualquer pagamento de Start, mesmo com o Start já ativo.

## Comportamento atual (decidido no servidor; a interface só o reflete)
| Situação | Resultado |
|---|---|
| Pedir a mesma compra com uma aberta | **Retoma** a sessão aberta (mesmo URL, `resumed: true`). Nada é criado no Stripe. |
| Pedidos simultâneos (duplo clique, 2 separadores, API em paralelo) | Reserva atómica (`checkout_locks`, `_id` único por empresa+grupo): 1 sessão, os restantes retomam-na. |
| Grupos | `start` e `extra`. Pro e Complete são alternativas: só uma compra de extra em aberto por empresa. |
| Complete com Pro em aberto (ou vice-versa) | `409 other_checkout_open` com a compra em aberto; retomar ou cancelar primeiro. |
| Cancelar (`POST /billing/cancel-checkout`) ou voltar do Stripe com `checkout=cancel` | Fecha a sessão **no Stripe** e só então liberta a reserva. Nova tentativa → sessão nova. |
| Reserva caducada (30 min, `CHECKOUT_TTL_SECONDS`) | Antes de abrir outra, consulta o Stripe: aberta → fecha-a e abre outra; já paga → `409 payment_being_confirmed`, **não** abre outra. |
| Stripe sem resposta / estado desconhecido | `409 checkout_state_uncertain`: **nenhuma** nova cobrança é iniciada; o utilizador carrega «Verificar de novo». Cancelar sem confirmação também não liberta. |
| Falha ao criar a sessão | `502`, nada reservado, nada repetido sozinho. |
| Compra legítima depois de expirar o Pro/Complete | Permitida (a reserva foi libertada com o pagamento). |
| Renovação antecipada deliberada (nova compra depois da anterior paga) | Permitida: soma 30 dias (30 + 30). |

### Defesa no webhook (também protege sessões antigas ou criadas por fora)
- **Start**: se o Start já está ativo, ou já foi reclamado por outra sessão paga (`entitlement_claims`, `_id` único), o pagamento fica
  `needs_review` (`duplicate_start_payment`): **não** ativa nem altera direitos; fica para reembolso/revisão.
- **Extras**: um pagamento de uma sessão que esteve aberta ao mesmo tempo que outro pagamento de extra já ativado da mesma empresa
  fica `needs_review` (`overlapping_extra_payment`). Não soma dias.
- Reentrega do mesmo evento: idempotente (índice único em `stripe_payments.session_id`).
- `checkout.session.expired` (opcional): liberta a reserva. Sem este evento, o prazo + consulta ao Stripe tratam do assunto.
- Ativação manual pelo Super Admin fecha a reserva em aberto do mesmo grupo; se a sessão ainda for paga, o webhook trata-a como duplicada.
- Serialização por empresa dentro do processo + reivindicação única do Start na base de dados (vale entre processos).

## Criação da sessão com resultado indeterminado (reforço sobre `62b39f2`)
**Falha encontrada na revisão independente:** se o Stripe aceitava criar a sessão e a resposta se perdia, a criação não tinha chave de
idempotência persistida e o tratamento genérico apagava a reserva; um novo clique abria uma 2.ª sessão (e, em `needs_review`, dois pagamentos).
Além disso, «sem `session_id`» era tratado como «compra fechada» ao cancelar e ao caducar a reserva.

**Identidade estável da tentativa.** Antes de falar com o Stripe grava-se em `checkout_attempts`: `attempt_id`, `idempotency_key`
(`domus-checkout-<attempt_id>`), os parâmetros EXATOS que serão enviados (incluindo o `expires_at`, calculado uma só vez e o `attempt_id`
na metadata) e `stripe_expires_at`. Qualquer repetição usa a mesma chave e os mesmos parâmetros (o Stripe devolve a mesma sessão; parâmetros
diferentes dariam erro de idempotência, que também é tratado como indeterminado). Cada tentativa nova (renovação legítima, nova compra) tem chave nova.

| Resultado da chamada de criação | O que acontece |
|---|---|
| Sucesso e retorno gravado | `ready`; o URL é entregue. |
| **Rejeição definitiva** (Stripe 400/401/402/403/404/422/429: pedido recusado, nada criado) | Reserva libertada, tentativa `rejected`, `502` «nada foi cobrado». Nova tentativa = identidade nova. |
| **Indeterminado** (timeout, ligação perdida, 5xx, 409/`IdempotencyError`, erro desconhecido, resposta perdida) | Reserva e tentativa **preservadas** (`creating`, `unresolved`); `409 checkout_creation_unconfirmed`. Nenhuma 2.ª sessão. |
| Sessão criada mas **retorno não gravado** (falha de escrita) | Reserva e tentativa preservadas; `503 checkout_result_not_saved`; a próxima verificação reconcilia. |
| Falha a gravar a tentativa **antes** de chamar o Stripe | Nada foi enviado → liberta com segurança; `503`. |
| Reinício do processo a meio | A reserva e a tentativa estão na base de dados: a próxima verificação reconcilia. Reserva sem tentativa gravada ⇒ nada foi enviado ⇒ liberta. |

**Reconciliação** (ao «Verificar de novo», ao pedir de novo ou ao cancelar), por esta ordem, sem nunca abrir outra sessão antes:
1. repetir o pedido com a **mesma chave e parâmetros**, só enquanto a janela de idempotência está garantida (23 h; o Stripe garante ≥ 24 h) e o `expires_at` não passou;
2. **procurar no Stripe** a sessão com o nosso `attempt_id` (`checkout.session.list`): aberta → retoma; paga → `payment_being_confirmed`; expirada → liberta;
3. só quando o `expires_at` que enviámos (+ 5 min de folga) já passou é que nenhuma sessão desta tentativa pode ser paga: a tentativa fica `abandoned_unconfirmed` e a reserva é libertada.
Até lá a compra fica bloqueada (no máximo ≈ 36 min com o TTL por omissão, que é de 30 min e está limitado a 30 min–20 h) e a interface mostra «Verificar de novo».

**Expiração da garantia de idempotência.** Passadas 23 h a repetição com a mesma chave deixa de ser garantida e não é tentada: reconcilia-se só por procura (2) e por expiração (3).
**Cancelar** uma compra sem `session_id` reconcilia primeiro; nunca a dá por fechada. Um pagamento que chegue ao webhook por uma sessão cujo retorno nunca foi gravado
é associado à tentativa pelo `attempt_id` (metadata), ativa uma só vez e liberta a reserva.

## Na interface (`/planos`)
«Retomar pagamento» + «Cancelar esta compra» · «A confirmar o pagamento…» · «Verificar de novo» (com a nota «nenhuma nova cobrança foi
iniciada») · extra alternativo desativado com o motivo · todos os botões de compra ficam desativados enquanto uma ação decorre.

## Ação necessária no painel Stripe (quando houver sandbox)
Acrescentar o evento `checkout.session.expired` ao endpoint do webhook (além dos dois já listados em `STRIPE_VERIFICACAO.md`). Opcional.
Itens `needs_review` não são reembolsados automaticamente: exigem decisão humana no painel.

## Limites conhecidos
- A procura por `attempt_id` usa a listagem de sessões do Stripe (consistência eventual e páginas): por isso a decisão final de libertar só assenta no `expires_at`, não em «não encontrei».
- Entre a reserva e o fim do `expires_at` a compra pode ficar bloqueada se o Stripe devolver 5xx repetido; é o preço de nunca duplicar. Há `needs_review` + reembolso manual como último recurso.
- A serialização por empresa em memória cobre um processo; para vários processos o que protege é a reserva única no Mongo e a reivindicação do Start.
  Para extras, a defesa entre processos é a regra de sobreposição do webhook (melhor esforço).
- Pagamento duplicado que chegue ao webhook é só sinalizado (`needs_review`); o reembolso é manual.
- Só verificado com Stripe falso (`retrieve/expire/create` simulados). O comportamento real do Stripe ao expirar uma sessão (`expires_at` mínimo 30 min)
  está previsto no código mas só se confirma no sandbox.

## Como foi testado
- `backend/tests/test_domus_plans_local.py`: 6 testes de duplicação + 10 de criação indeterminada (resposta perdida, pedido que nunca chegou, 5xx repetido, conflito de idempotência, janela de idempotência expirada, retorno não gravado, reinício, rejeição definitiva, cancelar sem `session_id`, pagamento por `attempt_id`, extras); todos falham no código anterior. Provedor falso com idempotência real (chave+parâmetros).
- `preview/e2e/acceptance-failures.js` (20 verificações no navegador, Stripe falso: `lost_response`, `fail_before`, `server_error`, `reject`, reinício, pagamento sem retorno, extras).
- `preview/e2e/acceptance-payments.js` (32 verificações no navegador) e regressão `acceptance-plans.js` (78), `functional.js` (83), `coverage.js` (83), `regression-dashboard.js`.

---

## Princípio da prova positiva (versão atual)

**Só se abre uma nova compra do mesmo grupo (`start` ou `extra`) quando há prova positiva de que a anterior não foi nem será paga.** O tempo decorrido, uma consulta que falha, uma listagem vazia/incompleta, um timeout, um conflito de idempotência ou um pagamento pendente **nunca** libertam a reserva.

Prova positiva (únicas formas de libertar):
1. A sessão no Stripe está `expired`/fechada por nós e a consulta confirma-o.
2. Rejeição definitiva da criação (4xx de pedido inválido/autenticação/permissão/limite no primeiro envio; num *replay* só `InvalidRequest` 400/404/422).
3. A tentativa nunca foi persistida (nada foi enviado ao Stripe).
4. Webhook assinado `checkout.session.expired`.
(A resolução manual do Super Admin **não** é prova e está desativada — ver abaixo.)

Mudanças face a `06cb822`:
- Os parâmetros do Stripe já **não** levam `expires_at`; o TTL local (1800–72000 s) é só um *gatilho* para consultar o Stripe, nunca uma prova.
- `reconcile` já não liberta por prazo: sem resposta fiável fica `creating` + `unresolved`.
- `mark()` nunca faz regredir `paid_pending` para «incerto» e o `session_id` conhecido nunca é apagado; cada consulta regista `last_check` e `checks` (auditoria em `checkout_audit`).
- Nova via **«Verificar de novo»** (`POST /api/billing/verify-checkout`, só admin): reconcilia sem abrir cobrança; devolve `{results, pending, can_buy}`. Depois o utilizador usa «Retomar pagamento» ou «Comprar» (se libertado).
- O erro de uma nova tentativa não apaga o conhecimento da anterior (caso «confirmação tardia + consulta falha após o prazo» → continua `payment_being_confirmed`, 409).
- Super Admin: `GET /api/superadmin/checkout-attempts?company_id=` lista reservas abertas e auditoria (só consulta).
- **Resolução manual desativada (decisão defensiva):** `POST /api/superadmin/checkout-attempts/{id}/resolve` responde sempre `409 manual_resolution_disabled` (404 se não existir). O pedido fica em `checkout_audit` (`manual_resolution_refused`), mas reserva, tentativa, `session_id` e estado (incl. `paid_pending`) não mudam: uma nota não vale como estado terminal não pago comprovado pelo provedor. Também não se adota manualmente um `session_id` (não se validaria a correspondência à tentativa/empresa).

Limite: se o fornecedor nunca puder ser consultado, a compra fica bloqueada até o provedor responder e a reconciliação automática ou o webhook assinado darem prova (preferível a cobrar duas vezes). Verificado apenas com o fornecedor falso; o comportamento do Stripe real não foi verificado.
