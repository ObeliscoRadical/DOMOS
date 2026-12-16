# Stripe — o que está provado e o que falta confirmar

Commit proposto para produção: `60008106fb7c02274d5f758cfcd907a89ce0036f` (os commits seguintes só acrescentam testes).

## A. Teste SIMULADO (feito, sem rede e sem conta Stripe)
`cd backend && python -m pytest tests/test_domus_plans_local.py -q -k "stripe or e2e or checkout"` (também passa com `stripe==14.4.1`, a versão do `requirements.txt`).
- **Real:** o nosso servidor, a lógica de ativação e a verificação da assinatura do webhook (assinada com HMAC como o Stripe faz).
- **Simulado:** a criação da sessão no Stripe e o pagamento. O evento do webhook é construído a partir dos parâmetros que o servidor enviou ao criar o checkout.
- Provado: compra única em EUR (modo `payment`, sem subscrição nem recorrência); Start 15,90 €, Pro 14,90 €, Complete 29,90 € (valores do servidor); Start sem IA; Pro com exatamente 4 módulos; Complete com 8; 30 dias de validade (renovação em vigor prolonga +30); expiração volta ao Start sem perder dados; renovação após expirar; reentrega do mesmo evento e `async_payment_succeeded` da mesma sessão não duplicam; valor/moeda errados, não pago, sem Start, empresa inexistente → `needs_review`, nada ativado; assinatura errada/ausente/adulterada → 400; sem `STRIPE_WEBHOOK_SECRET` → checkout e webhook 503.

## B. Teste REAL em sandbox (ainda NÃO feito — precisa de chaves de teste)
Sem alterar produção nem criar infraestrutura, numa máquina de alguém com a conta Stripe em **modo de teste**:
1. `backend/.env` local com `MONGO_URL` (Mongo local), `DB_NAME`, `JWT_SECRET` novo, `FRONTEND_URL=http://localhost:3000`, `STRIPE_SECRET_KEY=sk_test_…`, `BOOTSTRAP_ADMIN*`.
2. `stripe listen --forward-to localhost:8000/api/billing/webhook` → copiar o `whsec_…` que mostra para `STRIPE_WEBHOOK_SECRET`.
3. Registar conta fictícia → Comprar Start com o cartão `4242 4242 4242 4242` → confirmar que ativa sozinho; repetir Pro e Complete; reenviar um evento (`stripe events resend evt_…`) e confirmar que não duplica.
4. Pagamento assíncrono (opcional): método de teste assíncrono confirma o evento `checkout.session.async_payment_succeeded`.

## C. Verificações no painel Stripe da Obelisco (nada disto foi confirmado)
**Conta e repasses**
- [ ] Conta ativada para receber pagamentos («Charges enabled») e sem pendências de verificação do negócio.
- [ ] **Repasses habilitados** («Payouts enabled») e IBAN em EUR associado e verificado (Definições → Empresa → Contas bancárias e agenda de repasses). Não assumir: confirmar no painel.
- [ ] Moeda EUR aceite; métodos de pagamento desejados ativos (cartão; se ativarem Multibanco/SEPA, o pagamento é assíncrono — já tratado, mas os dois eventos abaixo têm de estar subscritos).
- [ ] Decisão de IVA/faturação: o Stripe cobra exatamente 15,90 / 14,90 / 29,90 €; não emite fatura nem calcula IVA neste fluxo.

**Chaves (Render, nunca no chat)**
- [ ] `STRIPE_SECRET_KEY` é da conta Obelisco e do modo certo (`sk_test_` na prévia; `sk_live_` só em produção). Preferível uma chave restrita só com *Checkout Sessions: Write*.
- [ ] `STRIPE_PUBLISHABLE_KEY` não é usada por este código (pode ficar).
- [ ] `STRIPE_WEBHOOK_SECRET` (`whsec_…`) criado e guardado na API; sem ele o checkout fica desligado de propósito.

**Webhook**
- [ ] Endpoint `https://<domos-api>/api/billing/webhook` (modo certo: teste ou real).
- [ ] Eventos subscritos: `checkout.session.completed` e `checkout.session.async_payment_succeeded` (opcional: `checkout.session.async_payment_failed`, só para monitorizar).
- [ ] Remover/desativar endpoints antigos que apontem para o mesmo URL com eventos de subscrição.
- [ ] Em «Entregas de eventos»: respostas 200 após um pagamento de teste.

**Subscrições antigas (importante)**
- [ ] Em Clientes/Subscrições: existem subscrições recorrentes criadas pelo fluxo antigo? Continuariam a cobrar todos os meses e o novo código **não** reage a esses eventos. Decidir (cancelar, reembolsar ou deixar terminar) antes de publicar.

**Depois do primeiro pagamento real**
- [ ] Pagamento aparece no Stripe, plano ativado na app, coleção `stripe_payments` com `status: activated` e nenhum `needs_review`.
