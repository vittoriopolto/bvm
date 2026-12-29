"""Importa un'edizione dal vecchio file Excel "Soggiorni" direttamente nel database.

    python manage.py importa_excel percorso/file.xlsx --anno 2026

Il file contiene dati personali: non va mai messo nel repository.
Alla fine confronta i totali calcolati dall'app con quelli scritti nel file.
"""
import re
import warnings
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import transaction
from openpyxl import load_workbook

from bvm import calcoli
from bvm.models import Casetta, Edizione, Pagamento, Partecipante, Squadra, VoceExtra

T = Partecipante.Tipo
COLONNE_SQUADRE = {  # colonna: (categoria, giocatori che dividono il costo)
    "AG": ("2x2", 2), "AH": ("2x2", 3), "AI": ("2x2", 2), "AJ": ("2x2", 3),
    "AK": ("3x3", 3), "AL": ("3x3", 4), "AM": ("3x3", 5),
    "AN": ("4x4", 4), "AO": ("4x4", 5), "AP": ("4x4", 6),
}
METODI = {"cash": "contanti", "satispay": "satispay", "bonifico": "bonifico", "scalare": "scalato"}


def testo(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"\s+", " ", str(v)).strip()


def soldi(v):
    return Decimal(str(v or 0)).quantize(Decimal("0.01"))


def chiave(v):
    return re.sub(r"[^a-z0-9]", "", testo(v).lower())


def data(v):
    if isinstance(v, datetime):
        v = v.date()
    elif isinstance(v, str):
        try:
            v = datetime.strptime(v.strip(), "%d/%m/%Y").date()
        except ValueError:
            return None
    return v if isinstance(v, date) and v.year >= 1900 else None


def nome_proprio(v):
    v = testo(v)
    return v.title().replace("’", "'") if v.isupper() or v.islower() else v


def codice_cognome(v):
    v = re.sub(r"[^A-Z]", "", v.upper().translate(str.maketrans("ÀÈÉÌÒÙ", "AEEIOU")))
    cons = [c for c in v if c not in "AEIOU"]
    return ("".join(cons + [c for c in v if c in "AEIOU"]) + "XXX")[:3]


class Command(BaseCommand):
    help = "Importa un'edizione dal file Excel dei soggiorni"

    def add_arguments(self, parser):
        parser.add_argument("file")
        parser.add_argument("--anno", type=int, required=True)
        parser.add_argument("--sostituisci", action="store_true", help="cancella e reimporta l'edizione se esiste già")

    def handle(self, *args, **o):
        warnings.filterwarnings("ignore", module="openpyxl")
        self.v = load_workbook(o["file"], data_only=True)
        self.f = load_workbook(o["file"])
        self.avvisi = []
        with transaction.atomic():
            vecchia = Edizione.objects.filter(anno=o["anno"])
            if vecchia.exists():
                if not o["sostituisci"]:
                    raise CommandError(f"La BVM {o['anno']} esiste già: usa --sostituisci per rifare l'import da zero.")
                vecchia.delete()
            self.ed = self.configura(o["anno"])
            self.importa_persone()
            self.importa_squadre()
            self.importa_voci()
            self.allinea_non_addebitati()
            self.importa_pagamenti()
            self.importa_case()
        self.confronta()

    # --- configurazione ---

    def configura(self, anno):
        r, f = self.v["Riepilogo"], self.f["Riepilogo"]

        def numeri(cella):
            """Numeri scritti nella formula, senza i riferimenti alle celle."""
            formula = re.sub(r"\$?[A-Z]+\$?\d+", " ", str(f[cella].value))
            return [soldi(n) for n in re.findall(r"\d+(?:\.\d+)?", formula)]

        quote = {}
        for riga in self.v["Dato Singolo"].iter_rows(min_row=2, max_row=99, values_only=True):
            m = re.match(r"(\d)-persone.*?(\d+)[;,](\d\d)", testo(riga[3]))
            if m:
                quote[int(m[1])] = Decimal(f"{m[2]}.{m[3]}")
        casa_45, casa_67 = numeri("B25")
        tassa, notti = numeri("K32")[:2]
        atleta = numeri("B26")[0]
        return Edizione.objects.create(
            anno=anno, casette_45_numero=r["D3"].value, casette_45_prezzo=casa_45,
            casette_67_numero=r["D5"].value, casette_67_prezzo=casa_67,
            **{f"quota_{n}": quote[n] for n in (4, 5, 6, 7)},
            costo_atleta=atleta, sconto_pernotto=atleta, costo_accompagnatore=numeri("B27")[0],
            costo_assicurazione=numeri("B28")[0], costo_bracciale=numeri("N41")[0], costo_priority=soldi(r["B30"].value),
            costo_2x2=soldi(r["I2"].value), costo_3x3=soldi(r["I3"].value), costo_4x4=soldi(r["I4"].value),
            prezzo_spritz_litro=soldi(r["F11"].value), prezzo_spritz_bicchiere=soldi(r["F12"].value),
            prezzo_gin_litro=soldi(r["F13"].value), prezzo_gin_bicchiere=soldi(r["F14"].value), prezzo_birra=soldi(r["F15"].value),
            costo_maglietta=numeri("K25")[0], magliette_ordinate=int(r["N17"].value), tassa_soggiorno=tassa, notti=int(notti),
        )

    # --- iscritti e casette ---

    def tipo(self, v):
        v = testo(v).lower()
        if "assicurazione" in v:
            return T.ATLETA_ASS
        if v.startswith("non-atleta"):
            return T.ACCOMPAGNATORE
        if "pernotto" in v:
            return T.PERNOTTO
        if "bracciale" in v and "atleta" not in v:
            return T.BRACCIALE
        return T.ATLETA

    def importa_persone(self):
        foglio = self.v["Dato Singolo"]
        righe = []
        self.senza_iscrizione = []
        for n in range(2, 100):
            def c(col, n=n):
                return foglio[f"{col}{n}"].value
            if testo(c("U")):
                m = re.match(r"(\d)-persone", testo(c("D")))
                righe.append({"n": n, "c": c, "gruppo": testo(c("C")), "indice": c("A"), "posti": int(m[1]) if m else None})
            elif c("AW") and (testo(c("G")) or testo(c("H"))):
                self.senza_iscrizione.append((testo(c("G")) or testo(c("H")), soldi(c("AW"))))

        # Una casetta per gruppo. Chi ha un tipo diverso dal suo gruppo dorme nella casetta indicata dal numero (colonna A)
        gruppi = defaultdict(list)
        for r in righe:
            if r["gruppo"]:
                gruppi[r["gruppo"]].append(r)
        self.casette = {}
        indice = {}
        for nome, membri in gruppi.items():
            posti = Counter(r["posti"] for r in membri).most_common(1)[0][0]
            self.casette[nome] = Casetta.objects.create(edizione=self.ed, nome=nome, posti=posti)
            indice[Counter(r["indice"] for r in membri).most_common(1)[0][0]] = nome
        self.spostati = []  # (gruppo che ha pagato, casetta in cui dorme, persona)
        self.persone = {}
        self.sesso_incerto = []
        invertiti = 0
        for r in righe:
            c = r["c"]
            casetta = self.casette.get(r["gruppo"])
            if casetta and r["posti"] != casetta.posti:
                casetta = self.casette[indice[r["indice"]]]
            nome, cognome, cf = nome_proprio(c("G")), nome_proprio(c("H")), testo(c("I")).upper().replace(" ", "")
            if len(cf) == 16 and nome and cognome and cf[:3] != codice_cognome(cognome) and cf[:3] == codice_cognome(nome):
                nome, cognome = cognome, nome
                invertiti += 1
            email = testo(c("O")).lower()
            try:
                validate_email(email)
            except ValidationError:
                if email:
                    self.avvisi.append(f"riga {r['n']}: email non valida, non importata")
                email = ""
            scadenza = data(c("F"))
            if c("F") and not scadenza:
                self.avvisi.append(f"riga {r['n']}: scadenza documento non leggibile, lasciata vuota")
            if len(cf) not in (0, 16):
                self.avvisi.append(f"riga {r['n']}: codice fiscale di {len(cf)} caratteri")
            tipo = self.tipo(c("U"))
            atleta = tipo in Partecipante.ATLETI

            def taglia(col):
                t = testo(c(col)).upper()
                return t if t in Partecipante.Taglia.values else ""

            if not cognome:
                nome, cognome = "-", nome
            sesso = testo(c("K")).upper()[:1]
            if sesso not in ("M", "F"):
                vest = testo(c("AE")).upper()[:1]
                sesso = vest if vest in ("M", "F") else "F" if len(cf) == 16 and cf[9:11].isdigit() and int(cf[9:11]) > 40 else "M"
                self.sesso_incerto.append(r["n"])
            cap = testo(c("T"))
            p = Partecipante(
                edizione=self.ed, casetta=casetta, nome=nome[:80], cognome=cognome[:80], sesso=sesso, tipo=tipo,
                email=email, telefono=testo(c("P"))[:30], codice_fiscale=cf[:16], documento=testo(c("E"))[:30],
                documento_scadenza=scadenza, data_nascita=data(c("L")), luogo_nascita=nome_proprio(c("M"))[:80],
                provincia_nascita=nome_proprio(c("N"))[:40], indirizzo=nome_proprio(c("Q"))[:150], citta=nome_proprio(c("R"))[:80],
                provincia=nome_proprio(c("S"))[:40], cap=cap.zfill(5) if cap.isdigit() else cap[:10],
                societa=testo(c("AB"))[:80], certificato_medico=testo(c("AA")).lower() in ("sì", "si"),
                spritz_litro=int(c("V") or 0), spritz_bicchiere=int(c("W") or 0), gin_litro=int(c("X") or 0),
                gin_bicchiere=int(c("Y") or 0), birra=int(c("Z") or 0),
                maglietta=taglia("AD"), vestibilita=testo(c("AE")).upper()[:1] if testo(c("AE")).upper()[:1] in ("M", "F") else "",
                canotta=taglia("AC") if atleta else "", 
                # nel file lo sconto pernotto è scritto a mano nell'extra, l'app lo applica da sola
                extra=soldi(c("AU")) + (self.ed.sconto_pernotto if tipo == T.PERNOTTO else 0), note=testo(c("AT")),
            )
            p.full_clean()
            p.save()
            self.persone[r["n"]] = p
            if casetta and casetta.nome != r["gruppo"]:
                self.spostati.append((self.casette[r["gruppo"]], casetta, p))
        if invertiti:
            self.avvisi.append(f"{invertiti} iscritti avevano nome e cognome invertiti: corretti in base al codice fiscale")

    # --- squadre ---

    def importa_squadre(self):
        foglio = self.v["Dato Singolo"]
        squadre = {}
        for n, p in self.persone.items():
            for col, (cat, giocatori) in COLONNE_SQUADRE.items():
                nome = testo(foglio[f"{col}{n}"].value)
                if nome:
                    k = (cat, giocatori, "".join(sorted(re.findall(r"[a-z0-9]+", nome.lower()))) if cat == "2x2" else chiave(nome))
                    squadre.setdefault(k, {"nome": nome, "membri": []})["membri"].append(p)
        modulo = {}
        for riga in self.v["Squadre da Form"].iter_rows(min_row=2, max_col=12, values_only=True):
            if riga[4] and riga[5]:
                modulo[testo(riga[4])[:3], chiave(riga[5])] = [testo(x).split(" - ")[0] for x in riga[6:12] if testo(x)]
        for (cat, giocatori, k), s in squadre.items():
            if cat != "4x4":  # chi non ha il sesso nel file prende quello dei compagni
                for n in self.sesso_incerto:
                    p, altri = self.persone[n], [m.sesso for m in s["membri"] if m != self.persone[n]]
                    if p in s["membri"] and altri:
                        p.sesso = altri[0]
                        p.save()
            sessi = {p.sesso for p in s["membri"]}
            genere = "Mix" if cat == "4x4" or len(sessi) > 1 else sessi.pop()
            mancano = giocatori - len(s["membri"])
            cognomi = [chiave(p.cognome) for p in s["membri"]] + [chiave(p.nome) for p in s["membri"]]
            esterni = [n for n in modulo.get((cat, k), []) if not any(c and c in chiave(n) for c in cognomi)][:max(mancano, 0)]
            esterni += ["Giocatore esterno"] * (mancano - len(esterni))
            if mancano < 0:
                self.avvisi.append(f"squadra {s['nome']}: {len(s['membri'])} giocatori ma quota calcolata su {giocatori}")
            sq = Squadra.objects.create(edizione=self.ed, nome=s["nome"][:80], categoria=cat, genere=genere, esterni=", ".join(esterni))
            sq.giocatori.set(s["membri"])
        for n in self.sesso_incerto:
            self.avvisi.append(f"{self.persone[n]}: sesso mancante nel file, messo {self.persone[n].sesso}: da controllare")

    # --- voci libere ---

    def importa_voci(self):
        r, f = self.v["Riepilogo"], self.f["Riepilogo"]

        def crea(tipo, nome, importo):
            VoceExtra.objects.create(edizione=self.ed, tipo=tipo, descrizione=testo(nome)[:100], importo=soldi(importo))

        for n in range(25, 33):  # le voci con una formula (magliette, tassa) le calcola già l'app
            if r[f"K{n}"].value and not str(f[f"K{n}"].value).startswith("="):
                crea("costo", r[f"J{n}"].value, r[f"K{n}"].value)
        for n in range(37, 42):
            if r[f"G{n}"].value:
                crea("investimento", r[f"F{n}"].value, r[f"G{n}"].value)
        for nome, importo in self.senza_iscrizione:
            crea("entrata", nome, importo)

    def allinea_non_addebitati(self):
        """Chi nel file non ha un totale (non gli è stato chiesto nulla) resta a zero, con una nota."""
        for n, p in self.persone.items():
            if p.casetta_id or self.f["Dato Singolo"][f"AW{n}"].value is not None:
                continue
            p = calcoli.con_dettagli(self.ed).get(pk=p.pk)
            dovuto = calcoli.conto(p, self.ed)["totale"]
            if dovuto:
                p.extra -= dovuto
                p.note = f"{p.note} Non addebitato nel file Excel.".strip()
                p.save()
                self.avvisi.append(f"{p}: nel file non ha un totale; costerebbe {dovuto} €, azzerato con l'extra")

    # --- pagamenti ---

    def importa_pagamenti(self):
        segreteria = self.v["Segreteria"]
        per_nome = {chiave(k): c for k, c in self.casette.items()}
        per_cognome = {chiave(p.cognome): p.casetta for p in self.persone.values() if p.casetta_id}

        def registro(da, a):
            movimenti = {}
            for n in range(da, a):
                cifra = segreteria[f"C{n}"].value
                if not isinstance(cifra, (int, float)):
                    continue
                c = per_nome.get(chiave(segreteria[f"B{n}"].value)) or per_cognome.get(chiave(segreteria[f"A{n}"].value))
                if not c:
                    self.avvisi.append(f"foglio Segreteria riga {n}: pagamento senza casetta, non importato")
                    continue
                m = movimenti.setdefault(c.pk, {"importo": Decimal(0), "data": None, "metodo": "scalato"})
                m["importo"] += soldi(cifra)
                m["data"] = data(segreteria[f"D{n}"].value)
                m["metodo"] = METODI.get(testo(segreteria[f"E{n}"].value).lower(), "scalato")
            return movimenti

        acconti, saldi = registro(5, 21), registro(27, 60)
        elenco = {}
        for riga in self.v["Pagamenti"].iter_rows(min_row=4, max_row=21, values_only=True):
            c = per_nome.get(chiave(riga[1]))
            if c and c.pk not in elenco:
                elenco[c.pk] = (soldi(riga[5]), soldi(riga[6]))
        for c in self.casette.values():  # importi di lavoro: alla fine diventano righe di Pagamento
            c.acconto_data = c.saldo_data = None
            c.acconto_metodo = c.saldo_metodo = "bonifico"
            acconto, saldo = elenco.get(c.pk, (Decimal(0), Decimal(0)))
            a, s = acconti.get(c.pk), saldi.get(c.pk)
            c.acconto = acconto
            if a and a["importo"] == acconto:
                c.acconto_data, c.acconto_metodo = a["data"], a["metodo"]
            # Il registro della segreteria comprende anche gli importi scalati, che in "Pagamenti" mancano
            c.saldo = max(saldo, s["importo"] if s else 0)
            if s and s["importo"] == c.saldo:
                c.saldo_data, c.saldo_metodo = s["data"], s["metodo"]
        per_pk = {c.pk: c for c in self.casette.values()}
        for origine, destinazione, p in self.spostati:
            quota = calcoli.conto(calcoli.con_dettagli(self.ed).get(pk=p.pk), self.ed)["totale"]
            origine, destinazione = per_pk[origine.pk], per_pk[destinazione.pk]
            if origine.saldo >= quota:
                origine.saldo -= quota
                destinazione.saldo += quota
                origine.note = f"Nel file il saldo comprendeva anche {p} ({quota} €), che dorme in {destinazione}."
                destinazione.note = f"Il saldo comprende {p} ({quota} €), pagato con {origine}."
        # Un incasso segnato con una casetta può comprendere le entrate senza iscrizione
        for riga in calcoli.pagamenti(self.ed)[0]:
            c = per_pk[riga["casetta"].pk]
            for nome, importo in self.senza_iscrizione:
                if riga["totale"] - c.acconto - c.saldo == -importo:
                    c.saldo -= importo
                    c.note = f"{c.note} Tolti dal saldo {importo} € di {nome}, registrati tra le altre entrate.".strip()
            c.save()
            for tipo in Pagamento.Tipo.values:
                if getattr(c, tipo):
                    c.pagamenti.create(tipo=tipo, importo=getattr(c, tipo), data=getattr(c, f"{tipo}_data"),
                                       metodo=getattr(c, f"{tipo}_metodo"))

    # --- case reali e referenti ---

    def importa_case(self):
        per_nome = {chiave(k): c for k, c in self.casette.items()}
        for riga in self.v["Per Agenzia"].iter_rows(min_row=2, max_row=60, min_col=20, max_col=22, values_only=True):
            c = per_nome.get(chiave(riga[1]))
            if not c:
                continue
            c.numero_reale = testo(riga[0])
            cognome = chiave(riga[2])
            for p in c.partecipanti.all():
                if cognome in (chiave(p.cognome), chiave(p.nome)):
                    c.referente = p
                    break
            else:
                self.avvisi.append(f"{c}: referente non trovato")
            c.save()
        # Il numero vero è quello dell'elenco nominativo mandato all'agenzia
        per_cf = {p.codice_fiscale: p.casetta for p in self.persone.values() if p.codice_fiscale and p.casetta_id}
        numeri = defaultdict(Counter)
        for riga in self.v["Per Agenzia"].iter_rows(min_row=2, max_col=7, values_only=True):
            c = per_cf.get(testo(riga[6]).upper())
            if c and riga[0]:
                numeri[c.pk][testo(riga[0])] += 1
        cambi = []
        for c in self.ed.casette.all():
            if numeri[c.pk]:
                numero = numeri[c.pk].most_common(1)[0][0]
                if numero != c.numero_reale:
                    cambi.append((c, numero))
        for c, numero in cambi:
            self.avvisi.append(f"{c}: casa {numero} nell'elenco dell'agenzia, {c.numero_reale or 'nessuna'} nello schema a fianco; uso {numero}")
        Casetta.objects.filter(pk__in=[c.pk for c, _ in cambi]).update(numero_reale="")
        for c, numero in cambi:
            Casetta.objects.filter(pk=c.pk).update(numero_reale=numero)

    # --- confronto con il file ---

    def confronta(self):
        r, foglio = self.v["Riepilogo"], self.v["Dato Singolo"]
        e = calcoli.economics(self.ed)
        diversi = 0
        for n, p in self.persone.items():
            app = calcoli.conto(calcoli.con_dettagli(self.ed).get(pk=p.pk), self.ed)["totale"]
            file = soldi(foglio[f"AW{n}"].value)
            if app != file:
                diversi += 1
                self.stdout.write(f"  DIVERSO riga {n}: app {app}, file {file}")
        self.stdout.write(f"\nIscritti {len(self.persone)}, casette {len(self.casette)}, squadre {e['n_squadre']}; "
                          f"totali personali diversi dal file: {diversi}")
        gruppi = {g["nome"]: g["totale"] for g in e["gruppi"]}
        self.stdout.write(f"{'':28}{'app':>12}{'file':>12}{'diff':>10}")
        for nome, app, cella in (
            ("Drink", gruppi["Drink"], "B31"), ("Squadre", gruppi["Squadre"], "B38"), ("Magliette", gruppi["Vestiario"], "K25"),
            ("Costi fissi", e["costi_fissi"], None), ("Uscite", e["uscite"], "B59"), ("Ingressi previsti", e["previsti"], "B60"),
            ("Ingressi incassati", e["ricevuti"], "B60"), ("Investimento BVT", e["investimento"], "B61"),
            ("Cassa netta (incassato)", e["risultato_cassa"], "B64"),
        ):
            file = soldi(r[cella].value) if cella else app
            self.stdout.write(f"{nome:28}{app:>12}{file:>12}{app - file:>10}")
        aperte = [f"{x['casetta']}: {x['differenza']}" for x in calcoli.pagamenti(self.ed)[0] if x["differenza"]]
        self.stdout.write("Casette con differenza: " + (", ".join(aperte) or "nessuna"))
        for a in self.avvisi:
            self.stdout.write(f"- {a}")
