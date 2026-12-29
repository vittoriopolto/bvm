#!/usr/bin/env bash
# Prima installazione di BVM sul VPS. Da lanciare una volta, dopo il git clone:
#   cd ~/apps/bvm && bash deploy/installa.sh bvm.phvitto.app
# Si può rilanciare: i passi già fatti vengono saltati e il database non viene toccato.
set -euo pipefail

APP=bvm
PORTA=${PORTA:-8006}
DOMINIO=${1:?Indica il sottodominio, es. bash deploy/installa.sh bvm.phvitto.app}
CADDYFILE=/etc/caddy/Caddyfile
cd "$(dirname "$0")/.."
CARTELLA=$PWD
SERVIZIO=/etc/systemd/system/$APP.service

[[ $DOMINIO =~ ^[a-z0-9.-]+$ ]] || { echo "Sottodominio non valido: $DOMINIO"; exit 1; }
if [[ ! -e $SERVIZIO ]] && ss -ltnH "sport = :$PORTA" | grep -q .; then
    echo "La porta $PORTA è occupata: scegline un'altra con PORTA=..."; exit 1
fi

echo "== 1/6 Librerie Python"
[[ -d venv ]] || python3 -m venv venv
venv/bin/pip install -q -r requirements.txt

echo "== 2/6 Configurazione (.env)"
if [[ ! -e .env ]]; then
    (umask 077; {
        echo "DEBUG=0"
        echo "SECRET_KEY=$(venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(50))')"
        echo "ALLOWED_HOSTS=$DOMINIO"
        echo "DATABASE_URL=postgres://$APP:$(openssl rand -hex 24)@127.0.0.1:5432/$APP"
    } > .env)
fi

echo "== 3/6 Database"
psql_admin() { (cd / && sudo -u postgres psql -X -q -v ON_ERROR_STOP=1 "$@"); }
if [[ $(psql_admin -tAc "SELECT 1 FROM pg_database WHERE datname = '$APP'") != 1 ]]; then
    PASSWORD_DB=$(sed -n "s#^DATABASE_URL=postgres://$APP:\([^@]*\)@.*#\1#p" .env)
    AZIONE=CREATE
    [[ $(psql_admin -tAc "SELECT 1 FROM pg_roles WHERE rolname = '$APP'") == 1 ]] && AZIONE=ALTER
    # Da standard input, così la password non compare nell'elenco dei processi
    psql_admin <<< "$AZIONE ROLE $APP LOGIN PASSWORD '$PASSWORD_DB';"
    psql_admin <<< "CREATE DATABASE $APP OWNER $APP;"
fi

echo "== 4/6 Tabelle e file statici"
venv/bin/python manage.py migrate --noinput
venv/bin/python manage.py collectstatic --noinput

echo "== 5/6 Servizio e aggiornamento automatico"
sudo tee "$SERVIZIO" > /dev/null <<FINE
[Unit]
Description=BVM
After=network.target postgresql.service

[Service]
User=$USER
WorkingDirectory=$CARTELLA
ExecStart=$CARTELLA/venv/bin/gunicorn config.wsgi:application --bind 127.0.0.1:$PORTA --workers 2
Restart=always

[Install]
WantedBy=multi-user.target
FINE
sudo tee "/etc/systemd/system/$APP-aggiorna.service" > /dev/null <<FINE
[Unit]
Description=Aggiorna BVM se su GitHub c'è una versione nuova con i test verdi

[Service]
Type=oneshot
User=$USER
WorkingDirectory=$CARTELLA
ExecStart=/usr/bin/env bash $CARTELLA/deploy/aggiorna.sh
FINE
sudo tee "/etc/systemd/system/$APP-aggiorna.timer" > /dev/null <<FINE
[Unit]
Description=Controlla ogni 2 minuti gli aggiornamenti di BVM

[Timer]
OnBootSec=2min
OnUnitActiveSec=2min

[Install]
WantedBy=timers.target
FINE
sudo tee "/etc/systemd/system/$APP-foglio.service" > /dev/null <<FINE
[Unit]
Description=Copia i dati di BVM sul foglio Google
ConditionPathExists=$HOME/bvm-google.json

[Service]
Type=oneshot
User=$USER
WorkingDirectory=$CARTELLA
ExecStart=$CARTELLA/venv/bin/python manage.py aggiorna_foglio
FINE
sudo tee "/etc/systemd/system/$APP-foglio.timer" > /dev/null <<FINE
[Unit]
Description=Aggiorna ogni minuto il foglio Google di BVM

[Timer]
OnBootSec=3min
OnUnitActiveSec=1min
AccuracySec=5s

[Install]
WantedBy=timers.target
FINE
sudo systemctl daemon-reload
sudo systemctl enable --quiet "$APP" "$APP-aggiorna.timer"
sudo systemctl restart "$APP"
sudo systemctl start "$APP-aggiorna.timer"

echo "== 6/6 Caddy"
if ! sudo grep -qF "$DOMINIO {" "$CADDYFILE"; then
    COPIA="$CADDYFILE.prima-di-$APP"
    sudo cp "$CADDYFILE" "$COPIA"
    printf '\n%s {\n    encode gzip zstd\n    reverse_proxy 127.0.0.1:%s\n}\n' "$DOMINIO" "$PORTA" | sudo tee -a "$CADDYFILE" > /dev/null
    if ! sudo caddy validate --config "$CADDYFILE" --adapter caddyfile > /dev/null 2>&1; then
        sudo cp "$COPIA" "$CADDYFILE"
        echo "Il Caddyfile non risultava valido: l'ho rimesso com'era."; exit 1
    fi
    sudo systemctl reload caddy
fi

for _ in {1..15}; do
    if curl -fsS -o /dev/null -H "Host: $DOMINIO" -H 'X-Forwarded-Proto: https' "http://127.0.0.1:$PORTA/accedi/" 2> /dev/null; then
        echo "Fatto: https://$DOMINIO"; exit 0
    fi
    sleep 1
done
echo "L'app non risponde sulla porta $PORTA: journalctl -u $APP -n 50 --no-pager"; exit 1
