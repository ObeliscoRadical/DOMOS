# Prévia local do Domus (TESTE — dados fictícios)

Tudo corre na tua máquina, em `http://127.0.0.1:8001`: front-end + API na mesma origem, Mongo simulado em
memória (nada persiste), fornecedor de IA de teste e Stripe simulado (página «Pagar (teste)»).
Não há serviços externos, túneis, chaves nem tocar em produção. Reiniciar apaga tudo.
E-mail, Telegram e push são **capturados localmente** (`GET /__preview__/outbox`), nunca enviados. As páginas levam um CSP estrito e o `index.html` é servido sem PostHog, editor remoto nem Google Fonts.

```bash
git clone --branch claude/vibrant-davinci-dt8hof https://github.com/ObeliscoRadical/DOMOS.git domos-previa
cd domos-previa
git checkout <SHA indicado na entrega>
bash preview/run.sh        # instala (venv + npm ci), compila o front-end e arranca em :8001
# 2.ª vez na mesma pasta: reutiliza venv, node_modules e build (carimbos por hash) e arranca em segundos.
# FORCE_INSTALL=1 reinstala dependências · REBUILD=1 recompila o front · PORT=8002 muda a porta
```
Requisitos: Python 3.11+, Node 20+ (testado com 22), npm. Usar uma pasta NOVA, sem tocar em cópias antigas.

- **Super Admin da prévia:** `owner@example.test` / `preview-owner-pass-123` (só existe nesta prévia local).
- **Cliente:** «Criar conta» no ecrã de login → `/planos` → Comprar Start/Pro/Complete (checkout simulado) → plano ativado sozinho.
- **Expirar um plano para testar a renovação:** `curl -X POST http://127.0.0.1:8001/__preview__/expire/<company_id>` (o `company_id` vem em `GET /api/auth/me`).

## Testes no navegador (Playwright)
```bash
cd preview/e2e && npm i -g playwright   # ou usar o que já tiveres; depois: npx playwright install chromium
BASE=http://127.0.0.1:8001 node functional.js                       # 83 verificações ponta a ponta
BASE=http://127.0.0.1:8001 node coverage.js                         # 83: telemóvel, salários, técnico, assinatura, PDFs, notificações, terceiros
BASE=http://127.0.0.1:8001 PLAN=start node regression-dashboard.js   # regressão do Dashboard em branco
BASE=http://127.0.0.1:8001 node acceptance-plans.js                 # 78: Start → Pro → expira → Complete → expira, Pro/Complete bloqueados antes do Start
BASE=http://127.0.0.1:8001 node acceptance-payments.js              # 32: cobrança duplicada (retomar, simultâneo, cancelar, expirar, incerto)
BASE=http://127.0.0.1:8001 node acceptance-failures.js              # 20: falhas de comunicação na criação da sessão (resposta perdida, 5xx, rejeição, reinício)
```
**Corre os scripts um de cada vez, com ≥ 60 s entre eles (ou reinicia a prévia):** o login tem limitador (10 por minuto por IP) e vários scripts seguidos dão 401 em massa. Não é um defeito.

`regression-dashboard.js` falha contra o build de produção `6dc9cb9` (RangeError) e passa no candidato.

## Simulações só da prévia (Stripe falso)
- `POST /__preview__/checkout/<sid>/age` — faz a reserva da compra caducar já (simula passar os 30 min).
- `POST /__preview__/stripe-fail?retrieve=true` (também `expire`, `create`) — o Stripe falso deixa de responder: estado **incerto**.
- `POST /__preview__/checkout/<sid>/pay?force=1` — marca como paga uma sessão já fechada (pagamento que chega tarde).
- `POST /__preview__/stripe-script?mode=lost_response|fail_before|server_error|reject|idem_conflict` — a PRÓXIMA criação de sessão corre mal assim (criada mas resposta perdida / nunca chegou / 5xx repetido / recusada / conflito).
- `POST /__preview__/restart-state` — simula reinício do processo · `POST /__preview__/company/<id>/age-attempt` — faz passar o `expires_at` enviado ao Stripe.
- `POST /__preview__/stripe-fail?list=true` — a procura de sessões do Stripe falso falha.
- `GET /__preview__/checkouts` — sessões criadas (plano, valor, empresa, estado) para provar quantas foram abertas.

### Endpoints de falha (prova positiva)
`/__preview__/stripe-fail?retrieve=&expire=&create=&list=&list_empty=&replay=`, `checkout/{sid}/set-status?status=expired|…`, `company/{id}/age-attempt` (envelhece 48 h **sem** prova: não liberta nada). `acceptance-failures.js` cobre A–I (resposta perdida, nunca chegou, 5xx, rejeição, reinício, pago sem retorno, extras, atraso+falha de consulta, listagem vazia).

### Perfis de empresa (acceptance-profiles.js)
`node acceptance-profiles.js pintura|eletrica` regista uma empresa fictícia nova (atividade «Pintura / Remodelação» ou «Eletricidade»), ativa o Start simulado, cria orçamento (catálogo, unidade, tipo material/mão de obra), propostas e PDFs (verificados com `pdftotext`), agenda, despesa e repete o essencial num iPhone 13 emulado (sem scroll horizontal, botões e formulários dentro do ecrã). Requer `pdftotext` (poppler).
