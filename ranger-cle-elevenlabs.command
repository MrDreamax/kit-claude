#!/bin/bash
# Range ta clé ElevenLabs en lieu sûr, jamais dans un fichier : trousseau du Mac, ou Gestionnaire d'identification de Windows.
# 1. Sur elevenlabs.io, crée une clé API et copie-la.  2. Lance ce fichier (double-clic sur Mac, ou Claude le lance).
ICI="$(cd "$(dirname "$0")" && pwd)"
case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*) LIRE() { powershell.exe -NoProfile -Command Get-Clipboard; }; VIDER() { printf '' | clip.exe; } ;;
  *) LIRE() { pbpaste; }; VIDER() { printf '' | pbcopy; } ;;
esac
fin() { [[ -t 0 ]] && read -n1 -p "Touche pour fermer"; exit "$1"; }
CLE="$(LIRE | tr -d '[:space:]')"
if [[ ${#CLE} -lt 20 ]]; then echo "Copie d'abord ta clé ElevenLabs, puis relance ce fichier."; fin 1; fi
PY=python3; python3 -c "" 2>/dev/null || PY="py -3"   # Windows, juste après l'installation
C="$HOME/.claude/skills/supermonteur/scripts/cle.py"; [[ -f "$C" ]] || C="$ICI/supermonteur/scripts/cle.py"
if printf '%s' "$CLE" | $PY "$C" ranger && $PY "$C" lire >/dev/null; then
  echo "OK : clé ElevenLabs rangée. Tu peux fermer cette fenêtre."; VIDER; fin 0
else
  echo "Clé pas rangée (module keyring absent ? relance install.sh)."; fin 1
fi
