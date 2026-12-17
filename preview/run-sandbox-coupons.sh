#!/usr/bin/env bash
# QA LOCAL no iMac: Stripe em MODO DE TESTE (sandbox já existente) com 3 CÓDIGOS de 100 % (um por plano, de uso único) para fazer
# Start → Pro → Complete na MESMA conta fictícia sem dinheiro real. Só para esta prévia local: em produção/live os códigos não existem
# e o total zero continua a ser rejeitado. NÃO publica nada, NÃO cria serviços. Os códigos aparecem UMA vez neste terminal.
#
# Terminal A:  stripe login        (conta sandbox)
#              stripe listen --forward-to http://127.0.0.1:8001/api/billing/webhook --events checkout.session.completed,checkout.session.async_payment_succeeded,checkout.session.expired
# Terminal B:  STRIPE_SANDBOX_ACCOUNT_ID=acct_… bash preview/run-sandbox-coupons.sh        (usa a sessão OAuth da Stripe CLI; sem chaves)
#   ou, com chaves de teste:  PREVIEW_STRIPE=sandbox  (pede sk_test_/rk_test_ e whsec_ sem eco)  →  bash preview/run-sandbox-coupons.sh sdk
# Sem Stripe (só simulado, para ver a interface): bash preview/run-sandbox-coupons.sh simulado
set -euo pipefail
cd "$(dirname "$0")/.."
export PREVIEW_COUPONS=1
case "${1:-cli}" in
  simulado) exec bash preview/run.sh ;;
  sdk)      exec bash preview/run-sandbox.sh ;;
  cli)      exec bash preview/run-cli-sandbox.sh ;;
  *) echo "Uso: run-sandbox-coupons.sh [cli|sdk|simulado]"; exit 2 ;;
esac
