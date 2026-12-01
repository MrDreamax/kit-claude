#!/bin/bash
# Lance SuperCarrousel s'il ne tourne pas déjà, puis donne le lien. (Le navigateur intégré de Claude ne peut pas lancer
# un serveur qui lit ~/Documents : macOS le bloque. On le lance donc d'ici, et launch.json « supercarrousel » s'y branche.)
cd "$(dirname "$0")" || exit 1
if ! curl -s -m 2 -o /dev/null http://localhost:8797/api/accueil; then
  PY=/usr/bin/python3; [ -x "$PY" ] || PY=python3   # Windows : pas de /usr/bin/python3
  nohup "$PY" serveur.py 8797 > serveur.log 2>&1 &
  for i in $(seq 1 40); do sleep 0.5; curl -s -m 2 -o /dev/null http://localhost:8797/api/accueil && break; done
fi
curl -s -m 2 -o /dev/null http://localhost:8797/api/accueil && echo "SuperCarrousel : http://localhost:8797" || { echo "SuperCarrousel ne démarre pas :"; tail -5 serveur.log; exit 1; }
