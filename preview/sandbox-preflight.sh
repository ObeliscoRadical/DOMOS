#!/usr/bin/env bash
# Verificações ANTES de arrancar o sandbox do Stripe. Não imprime nem guarda chaves; não altera nada; não chama a API do Stripe.
# Uso (na raiz do clone):  bash preview/sandbox-preflight.sh
cd "$(dirname "$0")/.."
PORT="${PORT:-8001}"; bad=0
ok()   { echo "  OK    $*"; }
warn() { echo "  FALTA $*"; bad=1; }
echo "Commit: $(git rev-parse --short HEAD) · branch: $(git branch --show-current)"
[ "$(git branch --show-current)" = "claude/vibrant-davinci-dt8hof" ] && ok "branch de revisão" || warn "não está na branch claude/vibrant-davinci-dt8hof"
[ -z "$(git status --porcelain --untracked-files=no)" ] && ok "árvore limpa" || warn "há alterações locais"
command -v python3 >/dev/null && python3 -c 'import sys; sys.exit(0 if sys.version_info>=(3,11) else 1)' && ok "Python $(python3 -V | cut -d' ' -f2) (≥3.11)" || warn "Python 3.11+ em falta"
command -v node >/dev/null && [ "$(node -p 'process.versions.node.split(".")[0]')" -ge 20 ] && ok "Node $(node -v) (≥20)" || warn "Node 20+ em falta"
command -v npm >/dev/null && ok "npm" || warn "npm em falta"
if command -v stripe >/dev/null; then ok "Stripe CLI $(stripe version 2>/dev/null | head -1)"; else warn "Stripe CLI não instalada (brew install stripe/stripe-cli/stripe)"; fi
# Chaves LIVE no ambiente deste terminal: nunca devem existir aqui.
for v in STRIPE_SECRET_KEY STRIPE_API_KEY; do
  val="${!v:-}"; case "$val" in sk_live_*|rk_live_*) warn "$v do ambiente é LIVE — faça unset $v";; esac
done
ok "sem chaves live no ambiente (verificado só pelo prefixo)"
if lsof -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then warn "porta $PORT ocupada (feche o que lá está ou use PORT=…; o stripe listen tem de apontar para a mesma porta)"; else ok "porta $PORT livre"; fi
if [ -d preview/e2e/node_modules/playwright ]; then ok "playwright instalado em preview/e2e"; else echo "  INFO  falta: (cd preview/e2e && npm i playwright && npx playwright install chromium)"; fi
echo; [ $bad = 0 ] && echo "Pré-requisitos OK." || echo "Resolva os itens «FALTA» acima."
exit $bad
