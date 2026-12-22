#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"
PORT="${1:-8765}"

if [ ! -x ".venv/bin/python" ]; then
  echo "[1/2] Primeira execução detectada: criando ambiente isolado (.venv)..."
  if command -v uv >/dev/null 2>&1; then
    uv venv --python 3.12 .venv
    uv pip install --python .venv/bin/python -e .
  elif command -v python3 >/dev/null 2>&1; then
    python3 -m venv .venv
    .venv/bin/python -m pip install --upgrade pip >/dev/null 2>&1 || true
    .venv/bin/python -m pip install -e .
  else
    echo "[ERRO] Python 3.10+ não encontrado. Instale Python 3 ou uv e rode novamente."
    exit 1
  fi
fi

echo "[2/2] Iniciando Dicionário de Ortologia v1.0..."
exec .venv/bin/python abrir_dicionario.py "$PORT"
