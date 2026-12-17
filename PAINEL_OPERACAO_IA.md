# Painel «Operação e IA» (Super Admin)

Endpoint `GET /api/superadmin/ops-overview?days=1..90` (padrão 30) e separador **Operação e IA** no painel Super Admin existente.
A decisão é do servidor (`require_superadmin`, privilégio persistido; sem elevação por e-mail). Utilizador comum, administrador de
empresa e utilizador de demonstração recebem 403; sem sessão, 401. Cada consulta fica em `admin_audit`
(`ops_overview_view`, só `at`, `actor_id`, `days`).

## O que mostra
- **Contas** (demos excluídas): total, ativas/suspensas, e Start/Pro/Complete pelo **plano efetivo** — cada empresa conta uma só vez
  (Pro/Complete incluem o Start e não duplicam), mais «sem plano» e «período expirado».
- **Demonstrações** separadas (ativas/terminadas), fora de contas, MRR e custos reais.
- **IA**: consumo diário (UTC), ranking por modelo e por funcionalidade (módulo), negadas/bloqueadas à parte, demos à parte.

## Custos
`cost_status`: `measured` (tokens do fornecedor × tarifa), `estimated` (perfil de tokens versionado × tarifa) ou `unknown`
(modelo sem tarifa, ou sem tokens). `unknown` ⇒ `cost_eur: null`; nos agregados, `cost_eur_known` é `null` se nada é conhecido e
`cost_complete:false` se há chamadas sem custo (valor parcial, rotulado). Tarifa: `tarifa-2026-01-v1`; perfil: `perfil-tokens-2026-01-v1`
(`backend/ai_telemetry.py`). Sem «tarifa por omissão»: `gpt-5.2` e `gpt-5.4` ficam **desconhecidos** até haver tarifa validada.
`attach_measured_tokens` substitui a estimativa por medição quando um ponto de chamada passar a devolver tokens reais (hoje o SDK
usado devolve só texto, por isso os custos atuais são estimados ou desconhecidos, nunca medidos).

## Privacidade e limites
Coleção `ai_usage_events`: empresa, módulo, modelo declarado, dia, plano, resultado, tokens/custo. Sem prompts, respostas, ficheiros,
e-mails ou texto livre (teste verifica o conjunto exato de campos). A contagem faz-se na **autorização** (`require_ai_module`), antes
da chamada ao fornecedor: uma chamada autorizada que falhe no fornecedor conta na mesma. O modelo é o **declarado** por funcionalidade
(`MODULE_MODELS`), não lido da resposta. A telemetria nunca decide acesso (falha a gravar não bloqueia nem liberta).
IA real das demos continua desligada (`DEMO_AI_ENABLED` ausente): tentativas contam como «bloqueadas» (demos), sem custo.
A rota antiga `/ai-costs` continua a mostrar estimativas próprias (sem tarifa versionada) e ficou apenas sem demos; usar o novo painel.

## Testes
`cd backend && python -m pytest tests/test_ops_overview.py -q` (10) · e2e `BASE=http://127.0.0.1:8012 node preview/e2e/ops-overview.js`.
