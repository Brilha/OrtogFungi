#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

MODE=""
AUTO_YES=0

for arg in "$@"; do
  case "$arg" in
    --clean-env) MODE="1" ;;
    --purge-all) MODE="2" ;;
    --yes|-y)    AUTO_YES=1 ;;
    -h|--help)
      echo "Uso: bash desinstalar.sh [--clean-env | --purge-all] [--yes]"
      echo "  --clean-env  Remove .venv/, .tools/, work_species/, caches e TODOS os bancos data/*.sqlite (inclusive especies extras; PRESERVA projetos/ e saidas/)"
      echo "  --purge-all  Remove tudo acima + projetos/ e arquivos gerados em saidas/"
      exit 0
      ;;
  esac
done

if [ -z "$MODE" ]; then
  echo "========================================================================"
  echo "  Dicionario de Ortologia Fungica — Desinstalador e Limpeza Segura"
  echo "========================================================================"
  echo ""
  echo "Este aplicativo e 100% portatil: nada foi instalado fora desta pasta."
  echo "Feche o servidor do aplicativo (Ctrl+C) antes de continuar."
  echo ""
  echo "Escolha uma opcao:"
  echo "  [1] Limpar ambiente e bancos (RECOMENDADO — PRESERVA projetos/ e saidas/)"
  echo "      Remove .venv/, .tools/, work_species/, caches e TODOS os bancos data/*.sqlite"
  echo "      (inclusive especies extras adicionadas localmente)."
  echo "  [2] Limpeza TOTAL (APAGA tambem projetos/ e saidas/ — preparar para remover a pasta)"
  echo "  [0] Cancelar (nao apaga nada)"
  echo ""
  read -r -p "Digite 1, 2 ou 0 e pressione Enter: " MODE
fi

case "$MODE" in
  1)
    ;;
  2)
    if [ "$AUTO_YES" -ne 1 ]; then
      echo ""
      echo "ATENCAO: Isso vai apagar SEUS PROJETOS (projetos/) e arquivos em saidas/!"
      read -r -p "Para confirmar, digite exatamente APAGAR TUDO: " CONF
      if [ "$CONF" != "APAGAR TUDO" ]; then
        echo "Operacao cancelada. Nenhum arquivo foi alterado."
        exit 0
      fi
    fi
    ;;
  *)
    echo "Operacao cancelada. Nenhum arquivo foi alterado."
    exit 0
    ;;
esac

echo "[1/2] Removendo ambiente Python, ferramentas portateis e bancos baixados..."
rm -rf .venv .tools work_species .pytest_cache
rm -f data/*.sqlite data/*.sqlite-wal data/*.sqlite-shm data/.installed_release.json
find src tests scripts -type d \( -name "__pycache__" -o -name "*.egg-info" \) -exec rm -rf {} + 2>/dev/null || true

if [ "$MODE" = "2" ]; then
  echo "[2/2] Removendo projetos locais e arquivos gerados em saidas/..."
  rm -rf projetos
  rm -f saidas/figuras/*.svg saidas/figuras/*.png saidas/tabelas/*.xlsx saidas/tabelas/*.tsv saidas/tabelas/*.csv
  echo "[OK] Limpeza total concluida! Basta apagar a pasta do aplicativo para remover o codigo."
else
  echo "[2/2] Preservando projetos/ e saidas/..."
  echo "[OK] Ambiente e bancos removidos com sucesso (projetos/ e saidas/ preservados)."
  echo "     Para reinstalar no futuro, execute: bash abrir_dicionario.sh"
fi
