"""Copia i dati di un'edizione su un foglio Google. Solo dal sito al foglio: le modifiche fatte là vengono sovrascritte.

Il sito scrive nelle sue tre schede, riconosciute dal loro id interno (si possono rinominare e spostare):
tutte le altre schede del file non vengono mai toccate.
"""
import hashlib
import json
from datetime import date
from decimal import Decimal

from django.conf import settings
from django.utils import timezone

from . import calcoli
from .models import BEVANDE, Edizione

API = "https://sheets.googleapis.com/v4/spreadsheets"
PERMESSI = ["https://www.googleapis.com/auth/spreadsheets"]
EURO = {"type": "NUMBER", "pattern": '#,##0.00 "€"'}
CAMPI_CELLA = "userEnteredValue,userEnteredFormat.numberFormat,userEnteredFormat.textFormat.bold"

# True = nel foglio finiscono anche documenti, codice fiscale, nascita e indirizzo
DATI_PERSONALI = False


class ErroreFoglio(Exception):
    pass


# --- contenuto ---

def _squadre(categoria):
    return lambda p, conto: ", ".join(s.nome for s in p.squadre.all() if s.categoria == categoria)


def _campo(nome):
    return lambda p, conto: getattr(p, nome)


# Una riga a persona, nell'ordine del vecchio foglio "Dato Singolo".
# Per cambiare le colonne basta aggiungere, togliere o spostare righe: (titolo, valore, è un dato personale?)
COLONNE = [
    ("Casetta", lambda p, conto: p.casetta.nome if p.casetta else "", False),
    ("Tipo soggiorno", lambda p, conto: f"{p.casetta.posti} persone" if p.casetta else "", False),
    ("Numero documento", _campo("documento"), True),
    ("Scadenza documento", _campo("documento_scadenza"), True),
    ("Nome", _campo("nome"), False),
    ("Cognome", _campo("cognome"), False),
    ("Codice fiscale", _campo("codice_fiscale"), True),
    ("Sesso", _campo("sesso"), False),
    ("Data di nascita", _campo("data_nascita"), True),
    ("Luogo di nascita", _campo("luogo_nascita"), True),
    ("Provincia di nascita", _campo("provincia_nascita"), True),
    ("Email", _campo("email"), False),
    ("Telefono", _campo("telefono"), False),
    ("Indirizzo", _campo("indirizzo"), True),
    ("Città", _campo("citta"), True),
    ("Provincia", _campo("provincia"), True),
    ("CAP", _campo("cap"), True),
    ("Tipo iscrizione", lambda p, conto: p.get_tipo_display(), False),
    *[(nome, _campo(quantita), False) for quantita, _, nome in BEVANDE],
    ("Certificato medico", lambda p, conto: "Sì" if p.certificato_medico else "", False),
    ("Società", _campo("societa"), False),
    ("Canotta", _campo("canotta"), False),
    ("Maglietta", _campo("maglietta"), False),
    ("Vestibilità", _campo("vestibilita"), False),
    ("2x2", _squadre("2x2"), False),
    ("3x3", _squadre("3x3"), False),
    ("4x4", _squadre("4x4"), False),
    ("Tornei", lambda p, conto: conto["squadre"], False),
    ("Extra", _campo("extra"), False),
    ("Note", _campo("note"), False),
    ("Totale", lambda p, conto: conto["totale"], False),
]


def scheda_iscrizioni(ed):
    colonne = [(titolo, valore) for titolo, valore, personale in COLONNE if DATI_PERSONALI or not personale]
    righe = [(True, [titolo for titolo, _ in colonne])]
    for p in calcoli.con_dettagli(ed):
        conto = calcoli.conto(p, ed)
        righe.append((False, [valore(p, conto) for _, valore in colonne]))
    return righe


def scheda_pagamenti(ed):
    casette, senza, totali = calcoli.pagamenti(ed)

    def elenco(versati):
        return "; ".join(f"{v.importo} € {v.data.strftime('%d/%m/%Y') if v.data else 'senza data'} {v.get_metodo_display()}"
                         for v in versati).replace(".", ",")

    righe = [(True, ["Casetta", "Referente", "Persone", "Totale", "Acconto", "Versamenti acconto", "Saldo",
                     "Versamenti saldo", "Differenza"])]
    for r in casette:
        c = r["casetta"]
        righe.append((False, [c.nome, str(c.referente or ""), r["persone"], r["totale"], r["acconto"],
                              elenco(r["versati"]["acconto"]), r["saldo"], elenco(r["versati"]["saldo"]), r["differenza"]]))
    righe.append((True, ["Totale", "", "", totali["totale"], totali["acconto"], "", totali["saldo"], "", totali["differenza"]]))
    if senza:
        righe += [(False, []), (True, ["Senza casetta", "", "", "Totale", "Pagato"])]
        righe += [(False, [str(r["persona"]), "", "", r["totale"], "Sì" if r["persona"].pagato else "No"]) for r in senza]
    return righe


def scheda_economics(ed):
    e = calcoli.economics(ed)
    righe = [(True, ["Uscite", "N°", "Costo", "Totale"])]
    for g in e["gruppi"]:
        righe.append((True, [g["nome"], "", "", g["totale"]]))
        righe += [(False, [r["nome"], r["n"], r["costo"], r["totale"]]) for r in g["righe"]]
    righe.append((True, ["Costi fissi", "", "", e["costi_fissi"]]))
    righe += [(False, [v.descrizione, "", "", v.importo]) for v in e["voci"]["costo"]]
    righe += [(True, ["Totale uscite", "", "", e["uscite"]]), (False, []), (True, ["Ingressi", "", "", "Totale"]),
              (False, ["Quote degli iscritti", "", "", e["da_iscritti"]])]
    righe += [(False, [v.descrizione, "", "", v.importo]) for v in e["voci"]["entrata"]]
    righe += [(True, ["Previsti", "", "", e["previsti"]]), (True, ["Incassati", "", "", e["ricevuti"]]),
              (False, ["Da incassare", "", "", e["da_incassare"]]), (False, []),
              (True, ["Cassa netta sull'incassato", "", "", e["risultato_cassa"]]),
              (False, ["Cassa netta prevista", "", "", e["risultato_previsto"]]),
              (False, ["Investimento BVT", "", "", e["investimento"]]),
              (False, ["Cassa con investimento", "", "", e["risultato_con_investimento"]])]
    return righe


# id interno della scheda nel file Google, nome iniziale, contenuto
SCHEDE = [
    (820260001, "Iscrizioni (BVM)", scheda_iscrizioni),
    (820260002, "Pagamenti (BVM)", scheda_pagamenti),
    (820260003, "Economics (BVM)", scheda_economics),
]


# --- scrittura ---

def _cella(v, grassetto):
    formato = {"textFormat": {"bold": grassetto}}
    if isinstance(v, date):
        v = v.strftime("%d/%m/%Y")
    if isinstance(v, Decimal):
        return {"userEnteredValue": {"numberValue": float(v)}, "userEnteredFormat": {**formato, "numberFormat": EURO}}
    if isinstance(v, int):
        return {"userEnteredValue": {"numberValue": v}, "userEnteredFormat": formato}
    # stringValue: un testo che comincia con "=" resta testo, non diventa una formula
    return {"userEnteredValue": {"stringValue": v}, "userEnteredFormat": formato} if v else {"userEnteredFormat": formato}


def richieste(ed, presenti):
    """Le operazioni per Google: vanno in un'unica chiamata, che riesce tutta o non cambia niente."""
    ops = []
    for scheda, nome, contenuto in SCHEDE:
        righe = contenuto(ed)
        misure = {"rowCount": max(len(righe), 2), "columnCount": max(len(celle) for _, celle in righe), "frozenRowCount": 1}
        if scheda in presenti:
            ops.append({"updateSheetProperties": {
                "properties": {"sheetId": scheda, "gridProperties": misure},
                "fields": "gridProperties.rowCount,gridProperties.columnCount,gridProperties.frozenRowCount"}})
        else:
            ops.append({"addSheet": {"properties": {"sheetId": scheda, "title": nome, "gridProperties": misure}}})
        ops.append({"updateCells": {
            "range": {"sheetId": scheda}, "fields": CAMPI_CELLA,
            "rows": [{"values": [_cella(v, grassetto) for v in celle]} for grassetto, celle in righe]}})
    return ops


def sessione():
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.service_account import Credentials

    try:
        return AuthorizedSession(Credentials.from_service_account_file(settings.GOOGLE_CHIAVE, scopes=PERMESSI))
    except (OSError, ValueError) as e:
        raise ErroreFoglio(f"La chiave Google non è leggibile o non è valida ({type(e).__name__}).") from e


def _chiama(http, metodo, url, **kw):
    from google.auth.exceptions import GoogleAuthError
    from requests import RequestException

    try:
        r = http.request(metodo, url, timeout=30, **kw)
    except (GoogleAuthError, RequestException) as e:
        raise ErroreFoglio(f"Google non risponde o rifiuta la chiave ({type(e).__name__}).") from e
    if r.status_code in (403, 404):
        raise ErroreFoglio("Google non dà accesso al foglio: va condiviso come Editor con l'email dell'utente tecnico, "
                           "e l'API Google Sheets deve essere attiva.")
    if r.status_code != 200:
        raise ErroreFoglio(f"Google ha risposto con un errore ({r.status_code}).")
    return r.json()


def aggiorna(ed, http=None):
    """Scrive il foglio se i dati sono cambiati dall'ultima volta. Ritorna True se ha scritto."""
    contenuto = json.dumps([ed.foglio_id, richieste(ed, ())], sort_keys=True)
    impronta = hashlib.sha256(contenuto.encode()).hexdigest()
    if impronta == ed.foglio_impronta and not ed.foglio_errore:
        return False
    salva = Edizione.objects.filter(pk=ed.pk).update
    try:
        http = http or sessione()
        url = f"{API}/{ed.foglio_id}"
        file = _chiama(http, "GET", url, params={"fields": "sheets.properties.sheetId"})
        presenti = {s["properties"].get("sheetId", 0) for s in file.get("sheets", [])}
        _chiama(http, "POST", f"{url}:batchUpdate", json={"requests": richieste(ed, presenti)})
    except ErroreFoglio as e:
        salva(foglio_errore=str(e))
        raise
    salva(foglio_impronta=impronta, foglio_errore="", foglio_aggiornato=timezone.now())
    return True
