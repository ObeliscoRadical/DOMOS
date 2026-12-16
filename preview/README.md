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
```
`regression-dashboard.js` falha contra o build de produção `6dc9cb9` (RangeError) e passa no candidato.
