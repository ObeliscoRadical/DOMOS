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

## Na interface (`/planos`)
«Retomar pagamento» + «Cancelar esta compra» · «A confirmar o pagamento…» · «Verificar de novo» (com a nota «nenhuma nova cobrança foi
iniciada») · extra alternativo desativado com o motivo · todos os botões de compra ficam desativados enquanto uma ação decorre.

## Ação necessária no painel Stripe (quando houver sandbox)
Acrescentar o evento `checkout.session.expired` ao endpoint do webhook (além dos dois já listados em `STRIPE_VERIFICACAO.md`). Opcional.
Itens `needs_review` não são reembolsados automaticamente: exigem decisão humana no painel.

## Limites conhecidos
- A serialização por empresa em memória cobre um processo; para vários processos o que protege é a reserva única no Mongo e a reivindicação do Start.
  Para extras, a defesa entre processos é a regra de sobreposição do webhook (melhor esforço).
- Pagamento duplicado que chegue ao webhook é só sinalizado (`needs_review`); o reembolso é manual.
- Só verificado com Stripe falso (`retrieve/expire/create` simulados). O comportamento real do Stripe ao expirar uma sessão (`expires_at` mínimo 30 min)
  está previsto no código mas só se confirma no sandbox.

## Como foi testado
- `backend/tests/test_domus_plans_local.py`: 6 testes novos (os 6 falham no código anterior); `STRIPE_VERIFICACAO.md` descreve a validação com `stripe==14.4.1`.
- `preview/e2e/acceptance-payments.js` (32 verificações no navegador) e regressão `acceptance-plans.js` (78), `functional.js` (83), `coverage.js` (83), `regression-dashboard.js`.
