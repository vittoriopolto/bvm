# BVM · Gestionale Beach Volley Marathon

App Django + PostgreSQL per gestire il gruppo alla Beach Volley Marathon. Sostituisce il file Excel: ogni anno è un'edizione con i suoi prezzi.

| Pagina | A cosa serve |
|---|---|
| **Iscrizioni** | Elenco di tutti gli iscritti, filtrabile per cognome, tipo e nome casetta, tipo iscrizione, sesso |
| **Casette** | Casette prenotate, posti e disponibilità residua |
| **Squadre** | 2x2, 3x3, 4x4 con i giocatori: il costo si divide tra loro |
| **Pagamenti** | Per casetta: totale, acconti e saldi (uno o più versamenti con cifra, metodo e data), differenza |
| **Economics** | Uscite, ingressi e cassa dell'edizione (solo admin) |
| **Live** | Numero della casa reale, check-in e check-out; pensata per il telefono |
| **Configuratore** | Prezzi e voci libere dell'edizione; da qui si crea quella nuova (solo admin) |

## Come si calcola quanto paga una persona

- quota della casetta in base a quante persone ospita (comprende l'iscrizione atleta), oppure solo l'iscrizione per chi non dorme lì
- atleta + assicurazione: più il costo dell'assicurazione
- accompagnatore: più la differenza tra costo accompagnatore e costo atleta
- solo pernotto: meno lo sconto pernotto
- solo bracciale: prezzo del bracciale se è senza casetta; se dorme in casetta paga la quota
- più le bevande, le quote squadra (costo diviso i giocatori, arrotondato in su ai 50 centesimi) e l'extra (+/-)

I conti sono tutti in `bvm/calcoli.py`.

## In locale

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createsuperuser
.venv/bin/python manage.py runserver
```

Test: `.venv/bin/python manage.py test`

## Import dal vecchio Excel

`python manage.py importa_excel file.xlsx --anno 2026` carica i dati e confronta i totali con quelli del file.
`--sostituisci` cancella e reimporta l'edizione: si perdono le modifiche fatte nell'app.

**Il repository è pubblico e l'Excel contiene dati personali: non va mai committato** (`.gitignore` esclude xlsx, csv e database).

## Foglio Google

Il sito copia ogni edizione sul foglio indicato nel configuratore, in tre schede sue (iscrizioni, pagamenti, economics). Va solo dal sito al foglio; le altre schede del file non vengono toccate. Le colonne si cambiano in `COLONNE` dentro `bvm/foglio.py`; per togliere documenti, codice fiscale, nascita e indirizzo basta mettere `DATI_PERSONALI` a `False`.

Serve la chiave di un utente tecnico Google (service account) in `~/bvm-google.json` sul VPS, mai nel repository, e il foglio condiviso come Editor con la sua email. Poi `sudo systemctl enable --now bvm-foglio.timer`. Log: `journalctl -u bvm-foglio -n 20`.

## Deploy

Sul VPS in `~/apps/bvm`, servizio `bvm`, porta 8006, dietro Caddy. Prima installazione: `bash deploy/installa.sh bvm.phvitto.app`.

A ogni push su `main` GitHub esegue i test; il timer `bvm-aggiorna` sul VPS controlla ogni 2 minuti e, se sono verdi, installa la nuova versione. Log: `journalctl -u bvm-aggiorna -n 20`.
