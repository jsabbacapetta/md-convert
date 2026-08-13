#!/bin/zsh
# Crea l'ambiente di md-convert FUORI da iCloud e installa il comando in ~/.local/bin.
#
# Perche' fuori: ~/Documents e' sincronizzato da iCloud Drive, che marca i file con
# il flag `hidden` e ne crea copie duplicate (" 2", " 3"). Python salta i file .pth
# nascosti, quindi un venv dentro iCloud perde l'installazione editabile a ogni sync
# e il comando smette di funzionare con "No module named md_convert".

set -euo pipefail

PROJECT_DIR="${PROJECT_DIR:-$HOME/Documents/Projects/md-convert}"
export UV_PROJECT_ENVIRONMENT="${UV_PROJECT_ENVIRONMENT:-$HOME/.venvs/md-convert}"
BIN_DIR="$HOME/.local/bin"

cd "$PROJECT_DIR"

if [[ -d .venv ]]; then
  print "Rimuovo il venv dentro iCloud: $PROJECT_DIR/.venv"
  rm -rf .venv
fi

print "Creo l'ambiente in $UV_PROJECT_ENVIRONMENT…"
uv sync

mkdir -p "$BIN_DIR"
ln -sf "$UV_PROJECT_ENVIRONMENT/bin/md-convert" "$BIN_DIR/md-convert"

"$UV_PROJECT_ENVIRONMENT/bin/python" -c "import md_convert" \
  || { print -u2 "installazione editabile non funzionante"; exit 1; }

print "Fatto."
print "  comando : $BIN_DIR/md-convert"
if [[ ":$PATH:" != *":$BIN_DIR:"* ]]; then
  print "  ATTENZIONE: $BIN_DIR non e' nel PATH. Aggiungi al tuo ~/.zshrc:"
  print "      export PATH=\"\$HOME/.local/bin:\$PATH\""
fi
print "  ambiente: $UV_PROJECT_ENVIRONMENT"
print ""
print "Per i comandi di sviluppo (uv sync, uv run pytest) esporta:"
print "  export UV_PROJECT_ENVIRONMENT=\"\$HOME/.venvs/md-convert\""
