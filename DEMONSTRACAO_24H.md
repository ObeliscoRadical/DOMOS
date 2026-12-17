# Demonstração de 24 horas (Super Admin)

Recurso permanente do painel Super Admin → separador **Demonstrações** → «Criar demonstração de 24 horas».
Nada disto foi publicado; está só na branch de revisão.

## O que cria
- Uma **empresa nova e isolada**, vazia (nenhum dado de outros clientes), marcada com `is_demo: true` + `demo_marker: DOMUS_DEMO_TENANT_V1` e um registo em `demo_tenants`.
- **1 utilizador** `role=admin` *dentro* dessa empresa (nunca papel global; `is_superadmin` falso), e-mail reservado `demo-…@demo.domus.invalid`, palavra-passe aleatória (20 carateres, `secrets`) mostrada **uma única vez** (resposta `Cache-Control: no-store`; só o hash bcrypt é guardado; a lista nunca a devolve).
- Plano **Complete** concedido directamente (8 módulos), `current_period_end == expires_at`. Sem compra, sem cobrança, sem conversão: `create-checkout-session`, `request-activation` e a ativação (`apply_plan_activation`, também o caminho do webhook e do Super Admin) recusam empresas de demonstração; os eventos Stripe que apontem para uma ficam em `needs_review`.
- Fora das métricas (MRR/clientes) do Super Admin.

## Prazo (imposto pelo servidor, não por um job)
`expires_at = criação + 24 h`, sem rota de renovação (só existe «terminar já», que nunca prolonga). A fronteira é exata: `agora >= expires_at` ⇒ terminada. Decide-se a **cada pedido**, pelo relógio UTC do servidor, em `multitenancy.resolve_company_context`, que é o ponto comum de:

| Acesso | Efeito ao terminar |
|---|---|
| JWT de acesso (`get_current_user`) | 401 «Esta demonstração terminou» (`X-Domus-Demo-Ended`) |
| login e `refresh` (cookie ou corpo) | 401 |
| login e token do portal técnico (`/tech/auth/*`, `_get_current_tech`) | 401 |
| links públicos de proposta (ver e assinar) | 404 |
| ficheiros públicos (`/api/tech/photos/…`) e ficheiros autenticados | 404 / 401 |
| tokens | emitidos com `exp` limitado ao prazo (defesa em profundidade) |
| WebSocket | **não existe nenhum**; um teste falha se aparecer um sem passar pelo portão |

Continua negado com o job parado, após reinício ou com a base atrasada. Quem não pertence à demonstração (ex. Super Admin com `x-company-id` da demo) volta à sua empresa em vez de ficar preso.

## Eliminação automática (job idempotente com repetição)
`demo_tenants.run_demo_janitor` varre ao arrancar e de minuto a minuto. Só elimina um tenant se **todas** as condições se verificarem: registo `demo_tenants` ↔ empresa com marcador explícito e o mesmo `demo.id`; não é a empresa padrão; sem pagamentos Stripe `activated`. Caso contrário o registo passa a `anomaly` e **nada** é apagado. Apaga apenas documentos com `company_id` *deste* tenant (todas as coleções), ficheiros com nome uuid referenciados por esses documentos, utilizadores locais ao tenant (nunca superadmin, nunca com acesso a outra empresa — a esses só retira o acesso) e a empresa. Falhas → estado `failed`, recuo exponencial (60 s … 1 h) e nova tentativa; repetir é inofensivo. O registo final (`purged`, contagens) não guarda e-mail nem palavra-passe.

## Integrações externas e IA
Durante pedidos de uma demonstração o servidor **não** envia Telegram, e-mail nem push (`demo_core.outbound_blocked`). A IA real responde 503 («não ativa na demonstração») salvo `DEMO_AI_ENABLED=true`, que só deve ligar-se depois de validar as credenciais; a interface não promete IA real.

## Super Admin: acesso existente sem elevar por e-mail
O privilégio é só `is_superadmin: true` persistido. Para a conta existente (que deixa de ser Super Admin neste modelo), `tools/grant_superadmin.py`: simulação por omissão, exige o e-mail exato duas vezes, atua em exatamente 1 utilizador (nunca de demonstração), só acrescenta o campo e regista um hash curto em `admin_audit`:
`MONGO_URL=… DB_NAME=… python tools/grant_superadmin.py --email X --confirm-email X [--apply]`. Alternativa: `BOOTSTRAP_ADMIN=true` com um e-mail **novo**.

## Prévia local
`PORT=8012 bash preview/run.sh` → entrar como `owner@example.test` (ver `preview/README.md`) → Super Admin → Demonstrações. Na prévia há `POST /__preview__/demo-clock?seconds=86405` (avança o relógio) e `/__preview__/demo-sweep`. E2E: `BASE=http://127.0.0.1:8012 node preview/e2e/demo-24h.js`.

## Testes
`cd backend && python -m pytest tests/test_demo_tenants.py -q` — relógio controlado (1 µs antes / exatamente no prazo / depois) em API, login, refresh, técnico, links públicos e ficheiros; utilizador comum negado; isolamento; integrações e IA; eliminação com repetição após falha e após «reinício»; proteção de empresas reais, pagantes, padrão e utilizadores partilhados; recusa sem marcador; revogação; criação falhada sem restos; checkout recusado mesmo com pagamentos ativos; script de Super Admin.


## IA real nas demonstrações (opção controlada) — modo seguro vs modo real
**Por omissão: IA real desligada.** Os módulos de IA da demonstração respondem 503 «não ativa» (isto **não** é IA simulada: não
devolve resultados de exemplo; a interface mostra a nota «IA real desligada»). Simular respostas por módulo ficou fora de âmbito.
O modo real só liga com TODAS as condições (`backend/demo_ai.py`):
1. `DEMO_AI_ENABLED=true`, `DEMO_AI_COST_AUTHORIZATION=<referência de quem autorizou o custo>` e limites explícitos
   `DEMO_AI_MAX_CALLS_PER_DEMO` (≤30), `DEMO_AI_MAX_COST_EUR_PER_DEMO` (≤1,00) e `DEMO_AI_GLOBAL_DAILY_CALLS` (≤200); sem valores por
   omissão; inválidos ou acima dos tetos ⇒ desligada.
2. O Super Admin cria a demonstração com a opção «IA real» (`ai_real`); outras demonstrações continuam sem IA.
3. Só funcionalidades com tarifa versionada (as que usam `gemini-3.1-pro-preview`); orçamentos (`gpt-5.2`) e CFO (`gpt-5.4`) ficam
   recusadas até haver tarifa, porque o custo não seria delimitável.
4. Reserva atómica antes da chamada (por demonstração e global diária); o 429 não chama o fornecedor; a reserva não é devolvida se o
   fornecedor falhar. O custo é **estimado** (perfil versionado), nunca medido. Nenhuma outra integração externa é permitida.
Testes: `tests/test_recovery_and_demo_ai.py`.

## Demonstração e página Planos (sem adesão a partir da demo)
- **Servidor** (`billing._refuse_demo`, primeira regra de cada rota, independente de `CHECKOUT_ENABLED`): `create-checkout-session`,
  `request-activation`, `cancel-checkout`, `verify-checkout`, `downgrade` e `create-portal-session` respondem 403 `demo_no_purchase`;
  `track` é ignorado (sem telemetria comercial). O Stripe nunca é contactado e o plano da demo não muda. O webhook e a ativação
  administrativa já recusavam empresas de demonstração.
- **Interface**: com `user.is_demo`, Planos mostra o aviso «Esta conta é apenas de demonstração. Para aderir ao Domus, crie uma conta
  nova com o seu e-mail e escolha o plano pretendido. Os dados da demonstração não são transferidos.», troca todos os CTAs por
  «Indisponível na demonstração», ignora `?checkout=` e `?required=`, e não faz nenhum POST de billing.
- **«Criar conta para aderir»**: abre um diálogo com a consequência (sessão terminada neste dispositivo; a demo **não** é revogada e
  continua válida até às 24 h; dados não transferidos; nenhuma conta criada automaticamente). Ao confirmar faz logout (só cookies/tokens
  locais) e abre `/login?modo=registo&origem=demo` com o registo preselecionado e vazio; depois do registo normal vai a
  `/planos?required=true` da conta nova. Nada é migrado nem enviado.
- Testes: `backend/tests/test_demo_plans_block.py` (5) e `preview/e2e/demo-planos.js`.
