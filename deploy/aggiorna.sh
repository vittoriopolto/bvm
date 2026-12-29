#!/usr/bin/env bash
# Lanciato ogni 2 minuti da bvm-aggiorna.timer: se su main c'è un commit nuovo
# e i test su GitHub sono verdi, lo installa e riavvia l'app.
set -euo pipefail
REPO=vittoriopolto/bvm
cd "$(dirname "$0")/.."

git fetch -q origin main
NUOVO=$(git rev-parse origin/main)
VISTO=.git/ultimo-esaminato
[[ $(cat "$VISTO" 2> /dev/null) == "$NUOVO" ]] && exit 0

ESITO=$(curl -fsS "https://api.github.com/repos/$REPO/commits/$NUOVO/check-runs" | python3 -c '
import json, sys
r = json.load(sys.stdin)["check_runs"]
if not r or any(x["status"] != "completed" for x in r):
    print("attesa")
else:
    print("ok" if all(x["conclusion"] in ("success", "skipped", "neutral") for x in r) else "falliti")')

case $ESITO in
    attesa) exit 0 ;;
    falliti) echo "Test falliti per $NUOVO: resto alla versione attuale."; echo "$NUOVO" > "$VISTO"; exit 0 ;;
esac

git merge -q --ff-only "$NUOVO"
venv/bin/pip install -q -r requirements.txt
venv/bin/python manage.py migrate --noinput
venv/bin/python manage.py collectstatic --noinput
sudo systemctl restart bvm
echo "$NUOVO" > "$VISTO"
echo "Aggiornato a $NUOVO"
