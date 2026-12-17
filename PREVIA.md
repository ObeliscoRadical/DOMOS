# Prévia de teste na Render — passo a passo (não é produção)

Branch: `claude/vibrant-davinci-dt8hof`. Nada disto toca na `main`, no ambiente publicado, no Stripe ou em
dados reais. Configuração exata: [`render.yaml`](render.yaml) (Blueprint com 2 serviços gratuitos).

| Serviço | Tipo | Nome (distinto de produção) |
|---|---|---|
| API | Web Service Docker (`backend/`), plano free | `domus-previa-api` |
| Front-end | Static Site (`frontend/`) | `domus-previa-web` |
| Base de dados | MongoDB Atlas M0 novo (a Render não tem Mongo gerido) | `domus_previa` |

## Pré-requisitos (feitos por quem tem acesso)
1. **Workspace Render só de teste** (separado do de produção). Nunca partilhar o workspace de produção.
2. **Cluster MongoDB Atlas M0 novo**, com utilizador próprio e acesso de rede restrito à prévia. Nunca copiar dados ou credenciais de produção.
3. Repositório GitHub ligado à Render apenas com acesso a `ObeliscoRadical/DOMOS` (nada mais).

## Passos
1. Render → *New* → *Blueprint* → repositório `ObeliscoRadical/DOMOS`, branch `claude/vibrant-davinci-dt8hof`. A Render lê `render.yaml` e pede os valores `sync: false`.
2. Preencher no painel (os segredos nunca vão para o chat nem para o repositório):
   - API: `MONGO_URL` (Atlas de teste), `BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_PASSWORD` (≥ 12 caracteres, não trivial), `FRONTEND_URL` e `CORS_ORIGINS` (URL do `domus-previa-web`).
   - Front-end: `REACT_APP_BACKEND_URL` = URL do `domus-previa-api` (sem `/api`).
   - Como os URLs só são conhecidos depois de criados, aplicar primeiro, depois preencher os URLs cruzados e fazer *Manual Deploy* dos dois.
3. Verificar `GET <api>/api/health` → `{"status":"ok"}`. O plano free adormece após inatividade: o primeiro pedido demora ~1 min.
4. `autoDeployTrigger` está `off`: nenhum push faz deploy; só deploy manual.

## Stripe (pagamento e ativação automática)
- Checkout de pagamento único (sem subscrições): Start 15,90 €, Pro 14,90 € e Complete 29,90 € (30 dias, renovação manual). Os preços vêm do servidor.
- O plano só é ativado pelo webhook **assinado** (`/api/billing/webhook`, eventos `checkout.session.completed` e `checkout.session.async_payment_succeeded`), uma vez por sessão, e só se valor e moeda baterem certo. Pagamentos que não batam ficam em `stripe_payments` com `needs_review` (nada é ativado).
- Na prévia: criar no Stripe em **modo de teste** um endpoint de webhook para o URL da API e pôr `STRIPE_SECRET_KEY` (`sk_test_`) e `STRIPE_WEBHOOK_SECRET` no painel da Render. Cartão de teste `4242 4242 4242 4242`. Chaves reais (`sk_live_`) só na produção, depois de aprovação.
- Sem as duas variáveis a página mostra «Compras indisponíveis de momento» (sem pedido manual); a ativação só ocorre pelo Super Admin ou por webhook assinado.

## Verificação rápida (só dados fictícios)
1. Entrar com `BOOTSTRAP_ADMIN_EMAIL` → vai para `/superadmin`.
2. Registar uma conta fictícia → fica em `/planos`; o Dashboard carrega (sem ecrã em branco).
3. Super Admin → Empresas → «Ativar plano»: Start (IA com cadeado), Pro (4 módulos), Complete (8). Expiração: `days: 1`.
4. Sem `EMERGENT_LLM_KEY` a IA não corre nem gasta nada.

## Segurança do arranque
- Não existe palavra-passe nem e-mail de admin por omissão. Sem `BOOTSTRAP_ADMIN=true` nenhum admin é criado.
- O bootstrap cria o Super Admin uma única vez e nunca altera a palavra-passe nem promove contas existentes.
- Super Admin e admin de ordens de serviço dependem só do papel persistido (`is_superadmin` / `role`), nunca do e-mail.
- **Produção (quando houver aprovação):** contas que eram Super Admin só pela regra antiga de e-mail precisam de `is_superadmin: true` gravado manualmente na base de dados, por quem a gere. Nada disto é feito automaticamente.

## Notas
- O build do front-end usa `npm ci --legacy-peer-deps` (conflito de peers pré-existente do eslint). `@emergentbase/visual-edits` é agora dependência **opcional** (só serve ao editor visual em desenvolvimento); se o registo estiver inacessível, o build segue sem ela.
- Cookies são `SameSite=None; Secure`; o front-end usa também Bearer, por isso funciona entre dois subdomínios `onrender.com`.
- O CORS do código inclui ainda `https://app-domos.up.railway.app` (pré-existente); não dá acesso a dados, mas pode ser removido na `main`.

## Antes de dar o link a um cliente
- Palavra-passe do Super Admin forte, Atlas só de teste, Stripe só em modo de teste, sem dados reais, acesso restrito.
- Produção/`main`: só depois de aprovação explícita do Diego.
