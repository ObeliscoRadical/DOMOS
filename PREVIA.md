# Prévia de teste — passo a passo (não é produção)

Branch: `claude/vibrant-davinci-dt8hof`. Nada disto toca na `main` nem no ambiente publicado.

## 1. Criar o ambiente (Railway, projeto NOVO ou ambiente separado)
1. MongoDB novo (plugin) — nunca a base de produção.
2. Backend: repositório `ObeliscoRadical/DOMOS`, branch acima, Root Directory `backend`. Variáveis: ver `backend/.env.preview.example`.
3. Frontend: mesma branch, Root Directory `frontend`, variável de build `REACT_APP_BACKEND_URL` = URL do backend (sem `/api`). Voltar a fazer deploy depois de a definir.
4. Acrescentar o URL do frontend a `FRONTEND_URL` e `CORS_ORIGINS` do backend.
5. Verificar `GET <backend>/api/health` → `{"status":"ok"}`.

## 2. Verificação rápida (só dados fictícios)
1. Entrar com `ADMIN_EMAIL` → vai para `/superadmin` (Super Admin persistido).
2. Registar uma conta fictícia → fica em `/planos` com o banner «Conta criada».
3. No Super Admin → Empresas → «Ativar plano»: Start; confirmar Dashboard carrega e botões de IA com cadeado.
4. Ativar Pro (4 módulos) e depois Complete (8); confirmar na página de planos e nos botões.
5. Expiração: ativar com `days: 1` e confirmar no dia seguinte, ou seguir os testes locais (`backend/tests/test_domus_plans_local.py`).

## 3. Antes de dar o link a um cliente
- Palavra-passe do Super Admin forte e `JWT_SECRET` próprio.
- Sem chaves Stripe; sem dados reais de clientes.
- Acesso protegido (por exemplo, URL não listado + aprovação do Diego).
- Produção/`main`: só depois de aprovação explícita.
