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

python3 -m venv preview/.venv
# shellcheck disable=SC1091
source preview/.venv/bin/activate
pip install -q --upgrade pip
pip install -q -r backend/requirements.txt mongomock-motor httpx

cd frontend
npm ci --legacy-peer-deps --no-audit --no-fund
REACT_APP_BACKEND_URL="http://127.0.0.1:${PORT}" CI=false npm run build
cd "$ROOT"

echo "SHA: $(git rev-parse HEAD)"
PORT="$PORT" exec python preview/serve.py
