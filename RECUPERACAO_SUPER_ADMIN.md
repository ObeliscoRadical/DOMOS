# Verificação e recuperação do Super Admin (Render, sem shell, sem serviços novos)

## O que o código tem (verificado)
- **Não existe** «esqueci a palavra-passe» nem qualquer rota de recuperação por e-mail (um teste garante-o).
- O único caminho de redefinição é `POST /api/superadmin/companies/{id}/reset-password`, feito por um Super Admin **já autenticado**.
  Sem `new_password` o servidor gera uma palavra-passe forte e mostra-a **uma vez** (no-store). Se o alvo for Super Admin, exige
  `confirm_email` igual ao e-mail da conta; contas de demonstração são recusadas; fica linha em `admin_audit` sem e-mail nem senha.
- Super Admin = `is_superadmin: true` persistido (ou papel reservado). **Nunca** por e-mail ou nome.
- Bootstrap (`BOOTSTRAP_ADMIN=true` + e-mail + senha ≥12 caracteres) só cria um e-mail **novo**; nunca altera uma conta existente.

## 1. Verificar (sem alterar nada) — não precisa de shell
1. O Diego entra no painel com a conta que julga ser Super Admin. Se vir o painel Super Admin, **está verificado**.
2. Em alternativa, `GET /api/auth/me` (sessão iniciada) devolve `is_superadmin: true|false`.
3. Nos logs do Render, no arranque: `Super Admins persistidos na base: N` (só a contagem; nunca e-mails).

## 2. Se a conta existente NÃO é Super Admin (perdeu o privilégio com o novo modelo)
Só o Diego pode identificar a conta. Duas opções, sem shell, escolhidas por ele:
- **A (conta existente)** — no serviço da API do Render define **duas** variáveis com o mesmo e-mail exato:
  `SUPERADMIN_GRANT_EMAIL` e `SUPERADMIN_GRANT_CONFIRM_EMAIL`. No arranque o servidor só faz `$set is_superadmin` nessa conta se existir
  **exatamente uma**, não for demonstração; não toca em senha nem papel; é idempotente; regista auditoria com hash curto. Log:
  `Promoção explícita de conta existente: granted|already|refused:<motivo>`. **Depois de `granted`, remover as duas variáveis.**
- **B (conta nova)** — `BOOTSTRAP_ADMIN=true`, `BOOTSTRAP_ADMIN_EMAIL` (e-mail novo), `BOOTSTRAP_ADMIN_PASSWORD` (≥12, definida no
  painel do Render, nunca no chat). Remover depois do primeiro arranque.
O que exige a identificação explícita do Diego: **qual** e-mail recebe o privilégio (nada é deduzido) e a alteração de variáveis no Render.

## 3. Recuperação (senha perdida)
- Havendo **outro** Super Admin: reset-password com `confirm_email` (senha gerada, mostrada uma vez, a entregar por canal seguro; o
  utilizador deve mudá-la).
- Se **nenhum** Super Admin consegue entrar: opção B (conta nova) e, com ela, reset da conta antiga. Nunca se expõe nem se lê a senha antiga.
- Fora do âmbito: recuperação por e-mail (exigiria fluxo e fornecedor de e-mail novos).

## Limites
Nada disto foi executado em produção. `tools/grant_superadmin.py` continua útil só onde exista shell.
