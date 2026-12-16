#!/usr/bin/env bash
# Prévia LOCAL do Domus (TESTE, dados fictícios). Sem serviços externos, sem túnel, sem Mongo, sem chaves.
# Uso, numa cópia limpa e separada:
#   git clone --branch claude/vibrant-davinci-dt8hof https://github.com/ObeliscoRadical/DOMOS.git domos-previa
#   cd domos-previa && git checkout <SHA> && bash preview/run.sh
# Requisitos: Python 3.11+, Node 20+ e npm. Abre depois http://127.0.0.1:8001
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
PORT="${PORT:-8001}"

# Dependências REUTILIZÁVEIS: só reinstala quando requirements/package-lock mudam (carimbo por hash).
# FORCE_INSTALL=1 força a reinstalação; REBUILD=1 força o build do front (por omissão reaproveita-o se o código não mudou).
hash_of() { cat "$@" | sha256sum | cut -d' ' -f1; }
PYSTAMP="preview/.venv/.deps-$(hash_of backend/requirements.txt)"
[ -d preview/.venv ] || python3 -m venv preview/.venv
# shellcheck disable=SC1091
source preview/.venv/bin/activate
if [ ! -f "$PYSTAMP" ] || [ "${FORCE_INSTALL:-0}" = 1 ]; then
  pip install -q --upgrade pip
  pip install -q -r backend/requirements.txt mongomock-motor httpx
  rm -f preview/.venv/.deps-*; touch "$PYSTAMP"
else echo "Python: dependências já instaladas (reutilizadas)"; fi

cd frontend
NPMSTAMP="node_modules/.deps-$(hash_of package-lock.json)"
if [ ! -f "$NPMSTAMP" ] || [ "${FORCE_INSTALL:-0}" = 1 ]; then
  npm ci --legacy-peer-deps --no-audit --no-fund
  rm -f node_modules/.deps-*; touch "$NPMSTAMP"
else echo "Node: dependências já instaladas (reutilizadas)"; fi
SRCSTAMP="build/.src-$(hash_of $(git ls-files src public package.json | sort))-${PORT}"
if [ ! -f "$SRCSTAMP" ] || [ "${REBUILD:-0}" = 1 ]; then
  REACT_APP_BACKEND_URL="http://127.0.0.1:${PORT}" CI=false npm run build
  rm -f build/.src-*; touch "$SRCSTAMP"
else echo "Front: build já existente para este código e porta (reutilizado)"; fi
cd "$ROOT"

echo "SHA: $(git rev-parse HEAD)"
PORT="$PORT" exec python preview/serve.py
