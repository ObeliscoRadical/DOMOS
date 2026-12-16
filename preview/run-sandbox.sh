#!/usr/bin/env bash
# Prévia LOCAL do Domus com o Stripe em MODO DE TESTE (sandbox). Dados fictícios; sem serviços Render, sem túnel público.
# Corra NA SUA MÁQUINA, num terminal seu. As chaves nunca passam pelo chat nem ficam em ficheiros:
#   1) terminal A:  stripe login            (uma vez; conta Obelisco, modo teste/sandbox)
#                   stripe listen --forward-to http://127.0.0.1:8001/api/billing/webhook
#                   → mostra «Your webhook signing secret is whsec_…» (não o partilhe)
#   2) terminal B:  bash preview/run-sandbox.sh
#                   (pede STRIPE_SECRET_KEY sk_test_/rk_test_ e STRIPE_WEBHOOK_SECRET whsec_ sem eco, se não estiverem no ambiente)
#   3) terminal C:  node preview/e2e/sandbox-checkout.js        (guia o pagamento com o cartão de teste e verifica a ativação)
# Chaves LIVE (sk_live_/rk_live_) são recusadas. A base é Mongo em memória: reiniciar apaga tudo.
set -euo pipefail
cd "$(dirname "$0")/.."
export PORT="${PORT:-8001}"
if [ -z "${STRIPE_SECRET_KEY:-}" ]; then read -rsp "STRIPE_SECRET_KEY (sk_test_… / rk_test_…): " STRIPE_SECRET_KEY; echo; fi
if [ -z "${STRIPE_WEBHOOK_SECRET:-}" ]; then read -rsp "STRIPE_WEBHOOK_SECRET (whsec_…): " STRIPE_WEBHOOK_SECRET; echo; fi
case "$STRIPE_SECRET_KEY" in sk_test_*|rk_test_*) ;; *) echo "Recusado: a chave tem de ser de TESTE (sk_test_/rk_test_)."; exit 1;; esac
case "$STRIPE_WEBHOOK_SECRET" in whsec_*) ;; *) echo "Recusado: o segredo do webhook tem de começar por whsec_."; exit 1;; esac
export STRIPE_SECRET_KEY STRIPE_WEBHOOK_SECRET PREVIEW_STRIPE=sandbox
exec bash preview/run.sh
