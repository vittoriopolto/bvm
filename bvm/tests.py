from decimal import Decimal as D
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from . import calcoli, foglio
from .models import Casetta, Edizione, Pagamento, Partecipante, Squadra, User, VoceExtra

T = Partecipante.Tipo


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.ed = Edizione.objects.create(
            anno=2030, casette_45_numero=2, casette_45_prezzo=500, casette_67_numero=1, casette_67_prezzo=600,
            quota_4=195, quota_5=175, quota_6=180, quota_7=165, costo_atleta=22, costo_assicurazione=12,
            costo_accompagnatore=30, sconto_pernotto=22, costo_bracciale=50, costo_2x2=53, costo_3x3=73, costo_4x4=93,
            prezzo_spritz_litro=12, prezzo_birra=4, costo_maglietta=7, tassa_soggiorno=D("1.15"), notti=3)
        self.ed.refresh_from_db()
        self.casa = Casetta.objects.create(edizione=self.ed, nome="Prova", posti=4)
        self.admin = User.objects.create_user("admin@example.com", "una-password-lunga", ruolo="admin")
        self.staff = User.objects.create_user("staff@example.com", "una-password-lunga")
        self.client.force_login(self.admin)

    def persona(self, cognome="Rossi", tipo=T.ATLETA, casetta=True, **kw):
        return Partecipante.objects.create(edizione=self.ed, casetta=self.casa if casetta else None, cognome=cognome,
                                           nome="Test", sesso=kw.pop("sesso", "M"), tipo=tipo, **kw)

    def totale(self, p):
        return calcoli.conto(Partecipante.objects.get(pk=p.pk), self.ed)["totale"]

    def dati_persona(self, **kw):
        d = {"cognome": "Bianchi", "nome": "Ada", "sesso": "F", "tipo": "atleta", "casetta": self.casa.pk, "extra": "0",
             "spritz_litro": 0, "spritz_bicchiere": 0, "gin_litro": 0, "gin_bicchiere": 0, "birra": 0}
        return {**d, **kw}


class CalcoliTest(Base):
    def test_quota_per_tipo(self):
        for tipo, in_casa, fuori in ((T.ATLETA, 195, 22), (T.ATLETA_ASS, 207, 34), (T.ACCOMPAGNATORE, 203, 30),
                                     (T.PERNOTTO, 173, 0), (T.BRACCIALE, 195, 50)):
            with self.subTest(tipo):
                self.assertEqual(self.totale(self.persona(tipo=tipo)), in_casa)
                self.assertEqual(self.totale(self.persona(tipo=tipo, casetta=False)), fuori)

    def test_bevande_ed_extra(self):
        self.assertEqual(self.totale(self.persona(spritz_litro=1, birra=2, extra=D("-10.50"))), D("204.50"))

    def test_quota_squadra_arrotondata_ai_50_centesimi(self):
        attese = {("2x2", 2): "26.5", ("2x2", 3): "18", ("3x3", 3): "24.5", ("3x3", 4): "18.5", ("3x3", 5): "15",
                  ("4x4", 4): "23.5", ("4x4", 5): "19", ("4x4", 6): "15.5"}
        for (cat, n), quota in attese.items():
            s = Squadra.objects.create(edizione=self.ed, nome="S", categoria=cat, genere="Mix", esterni=",".join("abcdef"[:n]))
            self.assertEqual(s.quota(self.ed), D(quota), (cat, n))

    def test_squadra_con_esterno_nel_totale(self):
        p = self.persona()
        s = Squadra.objects.create(edizione=self.ed, nome="S", categoria="3x3", genere="M", esterni="Uno, Due")
        s.giocatori.add(p)
        self.assertEqual(self.totale(p), D("219.5"))

    def test_economics(self):
        self.persona(maglietta="M", canotta="L")
        self.persona(tipo=T.ATLETA_ASS)
        self.persona(tipo=T.ACCOMPAGNATORE)
        self.persona(tipo=T.BRACCIALE, casetta=False, pagato=True)
        VoceExtra.objects.create(edizione=self.ed, tipo="costo", descrizione="Viaggio", importo=100)
        VoceExtra.objects.create(edizione=self.ed, tipo="entrata", descrizione="Sponsor", importo=40)
        self.casa.pagamenti.create(tipo="acconto", importo=150, metodo="bonifico")
        self.casa.pagamenti.create(tipo="saldo", importo=50, metodo="satispay")
        e = calcoli.economics(self.ed)
        # casetta 500, atleti 44, accompagnatore 30, assicurazione 12, bracciale 50, tassa 3*3*1.15, maglietta 7, viaggio 100
        self.assertEqual(e["uscite"], D("753.35"))
        self.assertEqual(e["previsti"], 195 + 207 + 203 + 50 + 40)
        self.assertEqual(e["ricevuti"], 200 + 50 + 40)
        self.assertEqual(e["risultato_cassa"], D("290") - D("753.35"))
        self.ed.costo_priority = 5
        self.assertEqual(calcoli.economics(self.ed)["uscite"], D("773.35"))


class PagineTest(Base):
    def test_tutte_le_pagine(self):
        p = self.persona()
        s = Squadra.objects.create(edizione=self.ed, nome="S", categoria="2x2", genere="M")
        for nome, args in (("iscrizioni", []), ("iscritto_nuovo", []), ("iscritto", [p.pk]), ("casette", []), ("casetta_nuova", []),
                           ("casetta", [self.casa.pk]), ("squadre", []), ("squadra_nuova", []), ("squadra", [s.pk]), ("pagamenti", []),
                           ("economics", []), ("live", []), ("configuratore", []), ("edizione_nuova", []), ("utenti", []),
                           ("utente_nuovo", []), ("utente", [self.staff.pk]), ("password_change", [])):
            self.assertEqual(self.client.get(reverse(nome, args=args)).status_code, 200, nome)

    def test_accesso(self):
        self.client.force_login(self.staff)
        for nome in ("economics", "configuratore", "edizione_nuova", "utenti", "utente_nuovo"):
            self.assertEqual(self.client.get(reverse(nome)).status_code, 403, nome)
        self.assertEqual(self.client.get(reverse("pagamenti")).status_code, 200)
        self.client.logout()
        for nome in ("iscrizioni", "pagamenti", "live", "economics"):
            self.assertRedirects(self.client.get(reverse(nome)), f"/accedi/?next={reverse(nome)}")

    def test_login_email_e_blocco(self):
        self.client.logout()
        url = reverse("login")
        self.assertEqual(self.client.post(url, {"username": "ADMIN@example.com", "password": "una-password-lunga"}).status_code, 302)
        self.client.logout()
        for _ in range(8):
            self.client.post(url, {"username": "admin@example.com", "password": "no"})
        r = self.client.post(url, {"username": "admin@example.com", "password": "una-password-lunga"})
        self.assertContains(r, "Troppi tentativi")

    def test_iscrizioni_dati_per_filtri_e_ordinamento(self):
        self.persona("Rossi", maglietta="XL", vestibilita="F", canotta="S")
        self.persona("Verdi", tipo=T.ACCOMPAGNATORE, sesso="F", casetta=False)
        r = self.client.get("/iscrizioni/")
        self.assertContains(r, f'data-q="Rossi" data-sesso="M" data-tipo="atleta" data-casetta="{self.casa.pk}" data-tipo_casetta="45" data-totale="195.00"')
        self.assertContains(r, 'data-q="Verdi" data-sesso="F" data-tipo="accompagnatore" data-casetta="nessuna" data-tipo_casetta="" data-totale="30.00"')
        self.assertContains(r, '<td class="text-center" data-v="F">F</td>')
        self.assertContains(r, '<td class="text-center" data-v="4">XL</td><td class="text-center" data-v="1">S</td>')

    def test_vestibilita_e_maglietta(self):
        url = reverse("iscritto_nuovo")
        self.assertContains(self.client.post(url, self.dati_persona(maglietta="S")), "Scegli M o F")
        self.client.post(url, self.dati_persona(vestibilita="F", maglietta="XL"))
        p = Partecipante.objects.get()
        self.assertEqual((p.vestibilita, p.maglietta), ("F", "XL"))
        self.assertEqual(calcoli.economics(self.ed)["taglie_totali"], {"canotte": 0, "f": 1, "m": 0})

    def test_iscritto_canotta_solo_atleti_e_casetta_piena(self):
        url = reverse("iscritto_nuovo")
        self.client.post(url, self.dati_persona(canotta="M", tipo="accompagnatore"))
        self.assertEqual(Partecipante.objects.get().canotta, "")
        for i in range(3):
            self.persona(f"P{i}")
        self.assertContains(self.client.post(url, self.dati_persona()), "Casetta al completo")
        self.assertEqual(Partecipante.objects.count(), 4)

    def test_non_oltre_le_prenotabili(self):
        Casetta.objects.create(edizione=self.ed, nome="Due", posti=5)
        r = self.client.post(reverse("casetta_nuova"), {"nome": "Tre", "posti": 4})
        self.assertContains(r, "già occupate")
        r = self.client.post(reverse("casetta_nuova"), {"nome": "prova", "posti": 6})
        self.assertContains(r, "Esiste già")

    def test_pagamenti(self):
        self.persona()
        acconto, saldo = (reverse(n, args=[self.casa.pk]) for n in ("nuovo_acconto", "nuovo_saldo"))
        self.client.post(acconto, {"importo": "50", "metodo": "satispay", "data": "2030-03-01"})
        self.client.post(saldo, {"importo": "100", "metodo": "contanti", "data": "2030-04-01"})
        self.client.post(saldo, {"importo": "45", "metodo": "scalato", "data": "2030-04-02"})
        for sbagliato in ({"importo": "0"}, {"importo": "-5"}, {"metodo": "altro"}, {"data": ""}):
            r = self.client.post(saldo, {"importo": "10", "metodo": "bonifico", "data": "2030-04-02", **sbagliato}, follow=True)
            self.assertContains(r, "pagamento non registrato")
        riga = calcoli.pagamenti(self.ed)[0][0]
        self.assertEqual((riga["acconto"], riga["saldo"], riga["differenza"]), (50, 145, 0))
        r = self.client.get(reverse("pagamenti"))
        self.assertContains(r, "50,00 € · 01/03/2030 · Satispay")
        self.client.post(reverse("pagamento_elimina", args=[Pagamento.objects.get(importo=45).pk]))
        self.assertEqual(calcoli.pagamenti(self.ed)[2]["differenza"], 45)

    def test_casetta_con_pagamenti_non_si_elimina(self):
        self.casa.pagamenti.create(tipo="acconto", importo=10, metodo="bonifico")
        self.client.post(reverse("casetta_elimina", args=[self.casa.pk]))
        self.assertTrue(Casetta.objects.filter(pk=self.casa.pk).exists())

    def test_live(self):
        url = reverse("live_azione", args=[self.casa.pk])

        def fai(azione, **kw):
            self.client.post(url, {"azione": azione, **kw})
            self.casa.refresh_from_db()
            return self.casa.stato

        self.assertEqual(fai("check_in"), "da_assegnare")
        self.assertEqual(fai("numero", numero="12"), "assegnata")
        altra = Casetta.objects.create(edizione=self.ed, nome="Due", posti=5)
        self.client.post(reverse("live_azione", args=[altra.pk]), {"azione": "numero", "numero": "12"})
        altra.refresh_from_db()
        self.assertEqual(altra.numero_reale, "")
        self.assertEqual(fai("check_out"), "assegnata")
        self.assertEqual(fai("check_in"), "dentro")
        self.assertEqual(fai("check_out"), "uscita")
        self.assertEqual(fai("annulla"), "dentro")
        self.assertEqual(fai("annulla"), "assegnata")

    def test_live_partecipanti(self):
        self.casa.referente = self.persona("Rossi")
        self.casa.save()
        self.persona("Verdi")
        r = self.client.get(reverse("live"))
        self.assertContains(r, "Un altro partecipante")
        self.assertContains(r, 'data-cognome="Rossi"', 1)
        self.assertContains(r, 'data-cognome="Verdi"', 1)

    def dati_edizione(self, r, anno):
        d = {k: ("" if v is None else v) for k, v in r.context["form"].initial.items()}
        return {**d, "anno": anno}

    def test_nuova_edizione_e_voci(self):
        VoceExtra.objects.create(edizione=self.ed, tipo="costo", descrizione="Viaggio", importo=100)
        r = self.client.get(reverse("edizione_nuova"))
        self.client.post(reverse("edizione_nuova"), self.dati_edizione(r, 2031))
        nuova = Edizione.objects.get(anno=2031)
        self.assertEqual(nuova.quota_7, 165)
        voce = nuova.voci.get()
        self.assertEqual((voce.descrizione, voce.importo), ("Viaggio", 0))
        # Dal configuratore: aggiorna la voce, ne aggiunge una, poi la toglie
        d = self.dati_edizione(self.client.get(reverse("configuratore")), 2031)
        for t in ("costo", "entrata", "investimento"):
            d.update({f"{t}-TOTAL_FORMS": 0, f"{t}-INITIAL_FORMS": 0})
        d.update({"costo-TOTAL_FORMS": 2, "costo-INITIAL_FORMS": 1, "costo-0-id": voce.pk, "costo-0-descrizione": "Viaggio",
                  "costo-0-importo": "80", "costo-1-descrizione": "Aperitivo", "costo-1-importo": "30.5"})
        self.assertEqual(self.client.post(reverse("configuratore"), d).status_code, 302)
        self.assertEqual([(v.tipo, v.descrizione, v.importo) for v in nuova.voci.all()], [("costo", "Viaggio", 80), ("costo", "Aperitivo", D("30.5"))])
        d.update({"costo-TOTAL_FORMS": 1, "costo-0-DELETE": "on"})
        self.client.post(reverse("configuratore"), d)
        self.assertEqual(nuova.voci.get().descrizione, "Aperitivo")
        self.assertEqual(self.ed.voci.get().importo, 100)

    def test_squadra_genere(self):
        p = self.persona(sesso="F")
        url, d = reverse("squadra_nuova"), {"nome": "S", "esterni": "", "giocatori": [p.pk]}
        self.assertContains(self.client.post(url, {**d, "categoria": "4x4", "genere": "M"}), "si gioca solo")
        self.assertContains(self.client.post(url, {**d, "categoria": "3x3", "genere": "M"}), "Squadra M")
        self.assertEqual(self.client.post(url, {**d, "categoria": "4x4", "genere": "Mix"}).status_code, 302)

    def test_utenti(self):
        d = {"first_name": "Nuovo", "last_name": "", "email": "Nuovo@Example.com", "ruolo": "staff", "is_active": "on"}
        self.assertContains(self.client.post(reverse("utente_nuovo"), d), "Imposta una password")
        self.client.post(reverse("utente_nuovo"), {**d, "password": "beach-volley-77"})
        u = User.objects.get(email="nuovo@example.com")
        self.assertTrue(u.check_password("beach-volley-77"))
        self.client.post(reverse("utente", args=[u.pk]), {**d, "first_name": "Altro"})
        u.refresh_from_db()
        self.assertTrue(u.check_password("beach-volley-77"))
        r = self.client.post(reverse("utente", args=[self.admin.pk]), {**d, "email": "admin@example.com"})
        self.assertContains(r, "almeno un admin")


class GoogleFinto:
    """Risponde come l'API di Google Sheets e ricorda quali schede ci sono."""

    def __init__(self, stato=200):
        self.stato, self.schede, self.scritture = stato, {0}, []

    def request(self, metodo, url, **kw):
        if metodo == "POST" and self.stato == 200:
            self.scritture.append(kw["json"]["requests"])
            self.schede |= {o["addSheet"]["properties"]["sheetId"] for o in kw["json"]["requests"] if "addSheet" in o}
        dati = {"sheets": [{"properties": {"sheetId": s}} for s in self.schede]}
        return type("R", (), {"status_code": self.stato, "json": lambda _: dati})()


class FoglioTest(Base):
    LINK = "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz_-0123456789/edit#gid=0"

    def setUp(self):
        super().setUp()
        self.ed.foglio_google = self.LINK
        self.ed.save()
        self.google = GoogleFinto()

    def aggiorna(self):
        self.ed.refresh_from_db()
        return foglio.aggiorna(self.ed, self.google)

    def test_scrive_solo_se_cambia_e_solo_le_sue_schede(self):
        p = self.persona()
        self.assertTrue(self.aggiorna())
        self.assertFalse(self.aggiorna())
        p.extra = 10
        p.save()
        self.assertTrue(self.aggiorna())
        nostre = {s for s, _, _ in foglio.SCHEDE}
        prima, seconda = self.google.scritture
        self.assertEqual([next(iter(o)) for o in prima], ["addSheet", "updateCells"] * 3)
        self.assertEqual([next(iter(o)) for o in seconda], ["updateSheetProperties", "updateCells"] * 3)
        self.assertEqual({o["updateCells"]["range"]["sheetId"] for o in prima + seconda if "updateCells" in o}, nostre)

    def test_dati_personali_e_niente_formule(self):
        self.persona(codice_fiscale="CFSEGRETO", documento="DOCSEGRETO", indirizzo="VIASEGRETA", luogo_nascita="NATOSEGRETO", note="=1+1")
        self.aggiorna()
        testo = str(self.google.scritture)
        for dato in ("CFSEGRETO", "DOCSEGRETO", "VIASEGRETA", "NATOSEGRETO"):
            self.assertIn(dato, testo)
        self.assertIn("{'stringValue': '=1+1'}", testo)
        with patch.object(foglio, "DATI_PERSONALI", False):
            self.assertNotIn("SEGRET", str(foglio.scheda_iscrizioni(self.ed)))

    def test_errore_resta_scritto_e_poi_si_riprova(self):
        self.google.stato = 403
        with self.assertRaises(foglio.ErroreFoglio):
            self.aggiorna()
        self.assertContains(self.client.get(reverse("configuratore")), "Google non dà accesso")
        self.google.stato = 200
        self.assertTrue(self.aggiorna())
        self.assertContains(self.client.get(reverse("configuratore")), "Ultimo aggiornamento")

    def test_link(self):
        r = self.client.get(reverse("edizione_nuova"))
        self.assertEqual(r.context["form"].initial["foglio_google"], "")
        d = {k: ("" if v is None else v) for k, v in r.context["form"].initial.items()}
        self.assertContains(self.client.post(reverse("edizione_nuova"), {**d, "foglio_google": self.LINK}), "già usato")
        self.assertContains(self.client.post(reverse("edizione_nuova"), {**d, "foglio_google": "https://example.com/x"}), "Incolla il link")
