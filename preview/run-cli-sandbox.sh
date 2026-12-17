#!/usr/bin/env bash
# QA LOCAL via sessão OAuth da Stripe CLI (sem copiar chaves). Só conta SANDBOX; nunca --live; sem túneis; dados fictícios.
# NÃO substitui validar a configuração do SDK de produção (use run-sandbox.sh para isso).
# Pré-requisito: `stripe listen --forward-to http://127.0.0.1:8001/api/billing/webhook --events checkout.session.completed,checkout.session.async_payment_succeeded,checkout.session.expired` já a correr noutro terminal.
set -euo pipefail
cd "$(dirname "$0")/.."
for v in $(env | grep -E '^STRIPE_(SECRET_KEY|API_KEY|WEBHOOK_SECRET)=' | cut -d= -f1); do
  echo "RECUSADO: $v está definida no ambiente. Este modo usa só a sessão da Stripe CLI; remova-a (unset $v)."; exit 1
done
command -v "${STRIPE_CLI_PATH:-stripe}" >/dev/null || { echo "Stripe CLI não encontrada (instale e faça 'stripe login' na conta sandbox)."; exit 1; }
if [ -z "${STRIPE_SANDBOX_ACCOUNT_ID:-}" ]; then
  read -r -p "ID do sandbox a confirmar (acct_…, não é segredo): " STRIPE_SANDBOX_ACCOUNT_ID
fi
case "$STRIPE_SANDBOX_ACCOUNT_ID" in acct_*) ;; *) echo "ID inválido (deve começar por acct_)."; exit 1;; esac
export STRIPE_SANDBOX_ACCOUNT_ID PREVIEW_STRIPE=cli
exec bash preview/run.sh
