#!/bin/bash
# Lance SuperDA s'il ne tourne pas déjà, puis donne le lien. (Même principe que les lancer.sh des autres Super.)
cd "$(dirname "$0")" || exit 1
if ! curl -s -m 2 -o /dev/null http://localhost:8781/api/da; then
  PY=/usr/bin/python3; [ -x "$PY" ] || PY=python3   # Windows : pas de /usr/bin/python3
  nohup "$PY" server.py > serveur.log 2>&1 &
  for i in $(seq 1 40); do sleep 0.5; curl -s -m 2 -o /dev/null http://localhost:8781/api/da && break; done
fi
curl -s -m 2 -o /dev/null http://localhost:8781/api/da && echo "SuperDA : http://localhost:8781" || { echo "SuperDA ne démarre pas :"; tail -5 serveur.log; exit 1; }
