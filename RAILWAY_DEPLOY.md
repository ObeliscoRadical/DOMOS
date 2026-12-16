# DOMOS — publicação no Railway

O código funcional foi mantido. Foram alterados somente a identidade visual/nome padrão para DOMOS e adicionados ficheiros de deploy.

## Estrutura recomendada no Railway
Crie 3 serviços no mesmo projeto:
1. MongoDB (plugin do Railway)
2. Backend — Root Directory: `backend`
3. Frontend — Root Directory: `frontend`

## Backend — variáveis mínimas
- `MONGO_URL` = variável de ligação do MongoDB
- `DB_NAME` = `domos`
- `JWT_SECRET` = uma chave longa e aleatória, se o projeto usar esta variável
- `ADMIN_EMAIL` = email administrativo desejado
- `ADMIN_PASSWORD` = password administrativa forte
- `FRONTEND_URL` = URL pública do frontend Railway, sem barra final
- `CORS_ORIGINS` = a mesma URL pública do frontend

Variáveis opcionais dependem das funções que utilizar: `EMERGENT_LLM_KEY`, `PONTO_BOT_TOKEN`, `MANAGER_BOT_TOKEN` e demais integrações já existentes no clone.

## Frontend — variável de build
- `REACT_APP_BACKEND_URL` = URL pública do backend Railway, sem `/api` no fim

Depois de definir `REACT_APP_BACKEND_URL`, faça um novo deploy do frontend porque essa variável é incorporada no build React.

## Saúde
Backend: `/api/health`

> **Atualização (branch de planos):** `ADMIN_EMAIL`/`ADMIN_PASSWORD` já não criam nem repõem o admin. Usar
> `BOOTSTRAP_ADMIN=true`, `BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_PASSWORD` (ver `PREVIA.md`).
