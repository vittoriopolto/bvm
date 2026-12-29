"""Tutti i conti: quanto paga ogni iscritto, ogni casetta e il riepilogo dell'edizione."""
from collections import Counter

from .models import BEVANDE, ZERO, Casetta, Pagamento, Partecipante, Squadra, VoceExtra

Tipo = Partecipante.Tipo


def con_dettagli(edizione):
    """Iscritti dell'edizione con ciò che serve a calcolare il totale senza altre query."""
    return edizione.partecipanti.select_related("casetta").prefetch_related("squadre__giocatori")


def quota_soggiorno(p, ed):
    """Quota base (che comprende l'iscrizione atleta) corretta per il tipo di iscrizione."""
    if p.tipo == Tipo.BRACCIALE and not p.casetta_id:
        return ed.costo_bracciale
    if p.tipo == Tipo.PERNOTTO:
        return ed.quota_casetta(p.casetta.posti) - ed.sconto_pernotto if p.casetta_id else ZERO
    base = ed.quota_casetta(p.casetta.posti) if p.casetta_id else ed.costo_atleta
    if p.tipo == Tipo.ATLETA_ASS:
        base += ed.costo_assicurazione
    elif p.tipo == Tipo.ACCOMPAGNATORE:
        base += ed.costo_accompagnatore - ed.costo_atleta
    return base


def conto(p, ed):
    """Le voci che compongono quanto deve pagare una persona."""
    voci = {
        "soggiorno": quota_soggiorno(p, ed),
        "squadre": sum((s.quota(ed) for s in p.squadre.all()), ZERO),
        "bevande": sum((getattr(p, q) * getattr(ed, prezzo) for q, prezzo, _ in BEVANDE), ZERO),
        "extra": p.extra,
    }
    voci["totale"] = sum(voci.values(), ZERO)
    return voci


def pagamenti(ed):
    """Una riga per casetta, più gli iscritti senza casetta che devono qualcosa."""
    per_casetta, senza = {}, []
    for p in con_dettagli(ed):
        totale = conto(p, ed)["totale"]
        if p.casetta_id:
            riga = per_casetta.setdefault(p.casetta_id, {"totale": ZERO, "persone": 0})
            riga["totale"] += totale
            riga["persone"] += 1
        elif totale:
            senza.append({"persona": p, "totale": totale})
    righe = []
    for c in ed.casette.select_related("referente").prefetch_related("pagamenti"):
        r = per_casetta.get(c.pk, {"totale": ZERO, "persone": 0})
        versati = {t: [v for v in c.pagamenti.all() if v.tipo == t] for t in Pagamento.Tipo.values}
        acconto, saldo = (sum((v.importo for v in versati[t]), ZERO) for t in ("acconto", "saldo"))
        righe.append({"casetta": c, **r, "versati": versati, "acconto": acconto, "saldo": saldo,
                      "differenza": r["totale"] - acconto - saldo})
    totali = {
        "totale": sum((r["totale"] for r in righe), ZERO),
        "acconto": sum((r["acconto"] for r in righe), ZERO),
        "saldo": sum((r["saldo"] for r in righe), ZERO),
        "differenza": sum((r["differenza"] for r in righe), ZERO),
    }
    return righe, senza, totali


def economics(ed):
    persone = list(con_dettagli(ed))
    tipi = Counter(p.tipo for p in persone)
    casette = Counter(c.tipo for c in ed.casette.all())
    atleti = tipi[Tipo.ATLETA] + tipi[Tipo.ATLETA_ASS]
    in_casetta = sum(1 for p in persone if p.casetta_id)

    def riga(nome, n, costo):
        return {"nome": nome, "n": n, "costo": costo, "totale": n * costo}

    raduno = [
        riga(Casetta.NOMI_TIPO["45"], casette["45"], ed.casette_45_prezzo),
        riga(Casetta.NOMI_TIPO["67"], casette["67"], ed.casette_67_prezzo),
        riga("Iscrizioni atleti", atleti, ed.costo_atleta),
        riga("Iscrizioni accompagnatori", tipi[Tipo.ACCOMPAGNATORE], ed.costo_accompagnatore),
        riga("Infortuni (assicurazione)", tipi[Tipo.ATLETA_ASS], ed.costo_assicurazione),
        riga("Solo bracciale", tipi[Tipo.BRACCIALE], ed.costo_bracciale),
        riga("Priority", len(persone), ed.costo_priority),
        riga("Tassa di soggiorno", in_casetta * ed.notti, ed.tassa_soggiorno),
    ]
    bevande = [riga(nome, sum(getattr(p, q) for p in persone), getattr(ed, prezzo)) for q, prezzo, nome in BEVANDE]

    n_squadre = Counter((s.categoria, s.genere) for s in ed.squadre.all())
    squadre = [
        riga(f"{cat} {Squadra.Genere(gen).label.lower()}", n_squadre[cat, gen], ed.costo_squadra(cat))
        for cat, generi in Squadra.GENERI.items() for gen in generi
    ]

    scelte = sum(1 for p in persone if p.maglietta)
    magliette = scelte if ed.magliette_ordinate is None else ed.magliette_ordinate
    vestiario = [
        riga("Magliette", magliette, ed.costo_maglietta),
        riga("Canotte", sum(1 for p in persone if p.canotta), ed.costo_canotta),
    ]
    taglie = []
    for t in Partecipante.Taglia.values:
        taglie.append({
            "taglia": t,
            "canotte": sum(p.canotta == t for p in persone),
            "f": sum(p.maglietta == t and p.vestibilita == "F" for p in persone),
            "m": sum(p.maglietta == t and p.vestibilita != "F" for p in persone),
        })
    taglie_totali = {k: sum(t[k] for t in taglie) for k in ("canotte", "f", "m")}

    voci = {t: [] for t in VoceExtra.Tipo.values}
    for v in ed.voci.all():
        voci[v.tipo].append(v)

    def somma(righe):
        return sum((r["totale"] for r in righe), ZERO)

    def somma_voci(tipo):
        return sum((v.importo for v in voci[tipo]), ZERO)

    gruppi = [
        {"nome": "Raduno", "righe": raduno, "totale": somma(raduno)},
        {"nome": "Drink", "righe": bevande, "totale": somma(bevande)},
        {"nome": "Squadre", "righe": squadre, "totale": somma(squadre)},
        {"nome": "Vestiario", "righe": vestiario, "totale": somma(vestiario)},
    ]
    costi_fissi, altre_entrate, investimento = (somma_voci(t) for t in ("costo", "entrata", "investimento"))
    uscite = sum((g["totale"] for g in gruppi), ZERO) + costi_fissi

    da_iscritti = sum((conto(p, ed)["totale"] for p in persone), ZERO)
    incassato = sum((v.importo for v in Pagamento.objects.filter(casetta__edizione=ed)), ZERO)
    incassato += sum((conto(p, ed)["totale"] for p in persone if p.pagato and not p.casetta_id), ZERO)
    previsti = da_iscritti + altre_entrate
    ricevuti = incassato + altre_entrate
    return {
        "gruppi": gruppi, "voci": voci, "taglie": taglie, "taglie_totali": taglie_totali, "tipi": [(t.label, tipi[t]) for t in Tipo],
        "n_iscritti": len(persone), "n_squadre": sum(n_squadre.values()), "n_casette": sum(casette.values()),
        "magliette_scelte": scelte,
        "costi_fissi": costi_fissi, "altre_entrate": altre_entrate, "investimento": investimento,
        "uscite": uscite, "da_iscritti": da_iscritti, "incassato": incassato,
        "previsti": previsti, "ricevuti": ricevuti, "da_incassare": previsti - ricevuti,
        "risultato_previsto": previsti - uscite, "risultato_cassa": ricevuti - uscite,
        "risultato_con_investimento": ricevuti - uscite + investimento,
    }
