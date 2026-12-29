import re
from decimal import ROUND_CEILING, Decimal

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models.functions import Lower

ZERO = Decimal("0")


class UserManager(BaseUserManager):
    def create_user(self, email, password=None, **extra):
        user = self.model(email=email.strip().lower(), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra):
        return self.create_user(email, password, is_staff=True, is_superuser=True, **extra)

    def get_by_natural_key(self, email):
        return self.get(email=(email or "").strip().lower())


class User(AbstractUser):
    class Ruolo(models.TextChoices):
        STAFF = "staff", "Staff"
        ADMIN = "admin", "Admin"

    username = None
    email = models.EmailField("email", unique=True)
    ruolo = models.CharField(max_length=10, choices=Ruolo.choices, default=Ruolo.STAFF)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []
    objects = UserManager()

    class Meta:
        ordering = ["first_name", "email"]

    def save(self, *args, **kwargs):
        self.email = self.email.strip().lower()
        if self.is_superuser:  # chi nasce con "createsuperuser" è admin dell'app
            self.ruolo = self.Ruolo.ADMIN
        super().save(*args, **kwargs)

    @property
    def nome(self):
        return self.get_full_name() or self.email

    @property
    def is_admin_app(self):
        return self.ruolo == self.Ruolo.ADMIN


def euro(nome, default=0, **kw):
    return models.DecimalField(nome, max_digits=9, decimal_places=2, default=default, validators=[MinValueValidator(0)], **kw)


# (campo quantità del partecipante, campo prezzo dell'edizione, nome)
BEVANDE = [
    ("spritz_litro", "prezzo_spritz_litro", "Spritz litro"),
    ("spritz_bicchiere", "prezzo_spritz_bicchiere", "Spritz bicchiere"),
    ("gin_litro", "prezzo_gin_litro", "Gin litro"),
    ("gin_bicchiere", "prezzo_gin_bicchiere", "Gin bicchiere"),
    ("birra", "prezzo_birra", "Birra 400 ml"),
]


class Edizione(models.Model):
    """Una BVM (un anno) con tutta la sua configurazione."""

    anno = models.PositiveSmallIntegerField("anno", unique=True)

    casette_45_numero = models.PositiveSmallIntegerField("casette da 4/5 prenotabili", default=0)
    casette_45_prezzo = euro("prezzo casetta 4/5")
    casette_67_numero = models.PositiveSmallIntegerField("casette da 6/7 prenotabili", default=0)
    casette_67_prezzo = euro("prezzo casetta 6/7")

    quota_4 = euro("4 persone in casetta 4/5")
    quota_5 = euro("5 persone in casetta 4/5")
    quota_6 = euro("6 persone in casetta 6/7")
    quota_7 = euro("7 persone in casetta 6/7")

    costo_atleta = euro("atleta")
    costo_assicurazione = euro("assicurazione")
    costo_accompagnatore = euro("accompagnatore")
    sconto_pernotto = euro("sconto solo pernotto", help_text="Tolto dalla quota casetta a chi fa solo pernotto.")
    costo_bracciale = euro("solo bracciale")
    costo_priority = euro("priority a persona", help_text="Spesa a iscritto; 0 se non c'è.")

    costo_2x2 = euro("squadra 2x2")
    costo_3x3 = euro("squadra 3x3")
    costo_4x4 = euro("squadra 4x4")

    prezzo_spritz_litro = euro("spritz litro")
    prezzo_spritz_bicchiere = euro("spritz bicchiere")
    prezzo_gin_litro = euro("gin litro")
    prezzo_gin_bicchiere = euro("gin bicchiere")
    prezzo_birra = euro("birra 400 ml")

    costo_maglietta = euro("maglietta")
    costo_canotta = euro("canotta")
    magliette_ordinate = models.PositiveSmallIntegerField(
        "magliette ordinate", null=True, blank=True, help_text="Vuoto = una per ogni taglia scelta dagli iscritti."
    )

    tassa_soggiorno = euro("a persona a notte", help_text="In Economics: tariffa × notti × persone in casetta.")
    notti = models.PositiveSmallIntegerField("notti", default=3)

    foglio_google = models.URLField("link del foglio", blank=True, help_text="Il sito ci copia iscrizioni, pagamenti ed "
                                    "economics in tre schede sue. Le modifiche si fanno solo qui, non nel foglio.")
    foglio_impronta = models.CharField(max_length=64, blank=True, editable=False)
    foglio_aggiornato = models.DateTimeField(null=True, blank=True, editable=False)
    foglio_errore = models.CharField(max_length=300, blank=True, editable=False)

    class Meta:
        ordering = ["-anno"]

    def __str__(self):
        return f"BVM {self.anno}"

    @property
    def foglio_id(self):
        m = re.match(r"https://docs\.google\.com/spreadsheets/(?:u/\d+/)?d/([\w-]{20,})", self.foglio_google)
        return m[1] if m else ""

    def clean(self):
        if self.foglio_google:
            if not self.foglio_id:
                raise ValidationError({"foglio_google": "Incolla il link di un foglio Google (docs.google.com/spreadsheets/…)."})
            if any(e.foglio_id == self.foglio_id for e in Edizione.objects.exclude(pk=self.pk).exclude(foglio_google="")):
                raise ValidationError({"foglio_google": "Questo foglio è già usato da un'altra edizione: creane uno nuovo."})

    def quota_casetta(self, posti):
        return getattr(self, f"quota_{posti}")

    def costo_squadra(self, categoria):
        return getattr(self, f"costo_{categoria}")

    def disponibilita(self):
        """Casette totali, prenotate e libere per tipo."""
        posti = list(self.casette.values_list("posti", flat=True))
        righe = []
        for tipo, valori in Casetta.TIPI.items():
            totale = getattr(self, f"casette_{tipo}_numero")
            prenotate = sum(p in valori for p in posti)
            righe.append({
                "tipo": tipo, "nome": Casetta.NOMI_TIPO[tipo], "prezzo": getattr(self, f"casette_{tipo}_prezzo"),
                "totale": totale, "prenotate": prenotate, "libere": totale - prenotate,
            })
        return righe


class Casetta(models.Model):
    TIPI = {"45": (4, 5), "67": (6, 7)}
    NOMI_TIPO = {"45": "Casetta 4/5", "67": "Casetta 6/7"}

    class Posti(models.IntegerChoices):
        QUATTRO = 4, "4 persone in casetta 4/5"
        CINQUE = 5, "5 persone in casetta 4/5"
        SEI = 6, "6 persone in casetta 6/7"
        SETTE = 7, "7 persone in casetta 6/7"

    edizione = models.ForeignKey(Edizione, on_delete=models.CASCADE, related_name="casette")
    nome = models.CharField("nome casetta", max_length=80)
    posti = models.PositiveSmallIntegerField("tipo", choices=Posti.choices)
    referente = models.ForeignKey("Partecipante", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    note = models.TextField("note", blank=True)

    numero_reale = models.CharField("numero casa", max_length=10, blank=True)
    check_in = models.DateTimeField(null=True, blank=True)
    check_out = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = [Lower("nome")]
        constraints = [
            models.UniqueConstraint(Lower("nome"), "edizione", name="casetta_nome_unico",
                                    violation_error_message="Esiste già una casetta con questo nome."),
            models.UniqueConstraint(fields=["edizione", "numero_reale"], condition=~models.Q(numero_reale=""),
                                    name="casetta_numero_unico"),
        ]

    def __str__(self):
        return self.nome

    @property
    def tipo(self):
        return "45" if self.posti in self.TIPI["45"] else "67"

    @property
    def nome_tipo(self):
        return self.NOMI_TIPO[self.tipo]

    @property
    def stato(self):
        if self.check_out:
            return "uscita"
        if self.check_in:
            return "dentro"
        return "assegnata" if self.numero_reale else "da_assegnare"

    def clean(self):
        if not self.edizione_id or not self.posti:
            return
        if self.edizione.casette.filter(nome__iexact=self.nome or "").exclude(pk=self.pk).exists():
            raise ValidationError({"nome": "Esiste già una casetta con questo nome."})
        altre = self.edizione.casette.filter(posti__in=self.TIPI[self.tipo]).exclude(pk=self.pk).count()
        totale = getattr(self.edizione, f"casette_{self.tipo}_numero")
        if altre >= totale:
            raise ValidationError({"posti": f"{self.nome_tipo}: tutte le {totale} prenotabili sono già occupate. "
                                            "Aumenta il numero nel configuratore."})
        if self.pk and self.partecipanti.count() > self.posti:
            raise ValidationError({"posti": f"In questa casetta ci sono già {self.partecipanti.count()} persone."})


class Pagamento(models.Model):
    """Un versamento di una casetta: acconto e saldo possono arrivare in più volte."""

    class Tipo(models.TextChoices):
        ACCONTO = "acconto", "Acconto"
        SALDO = "saldo", "Saldo"

    class Metodo(models.TextChoices):
        CONTANTI = "contanti", "Cash"
        SATISPAY = "satispay", "Satispay"
        BONIFICO = "bonifico", "Bonifico"
        SCALATO = "scalato", "Scalare"

    casetta = models.ForeignKey(Casetta, on_delete=models.CASCADE, related_name="pagamenti")
    tipo = models.CharField(max_length=10, choices=Tipo.choices)
    importo = models.DecimalField("cifra", max_digits=9, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    metodo = models.CharField("metodo", max_length=10, choices=Metodo.choices)
    data = models.DateField("data", null=True)  # vuota solo in alcuni pagamenti importati dal 2026

    class Meta:
        ordering = ["data", "pk"]

    def __str__(self):
        return f"{self.get_tipo_display()} {self.casetta}"


class Partecipante(models.Model):
    class Tipo(models.TextChoices):
        ATLETA = "atleta", "Atleta"
        ATLETA_ASS = "atleta_ass", "Atleta + assicurazione"
        ACCOMPAGNATORE = "accompagnatore", "Accompagnatore"
        PERNOTTO = "pernotto", "Solo pernotto"
        BRACCIALE = "bracciale", "Solo bracciale"

    class Sesso(models.TextChoices):
        M = "M", "M"
        F = "F", "F"

    class Taglia(models.TextChoices):
        S = "S", "S"
        M = "M", "M"
        L = "L", "L"
        XL = "XL", "XL"
        XXL = "XXL", "XXL"

    ATLETI = (Tipo.ATLETA, Tipo.ATLETA_ASS)

    edizione = models.ForeignKey(Edizione, on_delete=models.CASCADE, related_name="partecipanti")
    casetta = models.ForeignKey(Casetta, on_delete=models.SET_NULL, null=True, blank=True, related_name="partecipanti")
    cognome = models.CharField("cognome", max_length=80)
    nome = models.CharField("nome", max_length=80)
    sesso = models.CharField("sesso", max_length=1, choices=Sesso.choices)
    tipo = models.CharField("tipo iscrizione", max_length=15, choices=Tipo.choices, default=Tipo.ATLETA)

    email = models.EmailField("email", blank=True)
    telefono = models.CharField("telefono", max_length=30, blank=True)
    codice_fiscale = models.CharField("codice fiscale", max_length=16, blank=True)
    documento = models.CharField("numero documento", max_length=30, blank=True)
    documento_scadenza = models.DateField("scadenza documento", null=True, blank=True)
    data_nascita = models.DateField("data di nascita", null=True, blank=True)
    luogo_nascita = models.CharField("luogo di nascita", max_length=80, blank=True)
    provincia_nascita = models.CharField("provincia di nascita", max_length=40, blank=True)
    indirizzo = models.CharField("indirizzo", max_length=150, blank=True)
    citta = models.CharField("città", max_length=80, blank=True)
    provincia = models.CharField("provincia", max_length=40, blank=True)
    cap = models.CharField("CAP", max_length=10, blank=True)
    societa = models.CharField("società", max_length=80, blank=True)
    certificato_medico = models.BooleanField("certificato medico", default=False)

    spritz_litro = models.PositiveSmallIntegerField("spritz litro", default=0)
    spritz_bicchiere = models.PositiveSmallIntegerField("spritz bicchiere", default=0)
    gin_litro = models.PositiveSmallIntegerField("gin litro", default=0)
    gin_bicchiere = models.PositiveSmallIntegerField("gin bicchiere", default=0)
    birra = models.PositiveSmallIntegerField("birra 400 ml", default=0)

    vestibilita = models.CharField("vestibilità", max_length=1, choices=Sesso.choices, blank=True)
    maglietta = models.CharField("maglietta", max_length=3, choices=Taglia.choices, blank=True)
    canotta = models.CharField("canotta", max_length=3, choices=Taglia.choices, blank=True, help_text="Solo atleti.")

    extra = models.DecimalField("extra (+/-)", max_digits=8, decimal_places=2, default=0,
                                help_text="Positivo aggiunge un costo, negativo è uno sconto.")
    note = models.TextField("note", blank=True)
    pagato = models.BooleanField(default=False)  # solo per chi è senza casetta: gli altri pagano con la casetta

    class Meta:
        ordering = ["cognome", "nome"]

    def __str__(self):
        return f"{self.cognome} {self.nome}"

    @property
    def is_atleta(self):
        return self.tipo in self.ATLETI

    def clean(self):
        if self.canotta and not self.is_atleta:
            self.canotta = ""
        if self.maglietta and not self.vestibilita:
            raise ValidationError({"vestibilita": "Scegli M o F per la maglietta."})
        if self.casetta_id:
            if self.casetta.edizione_id != self.edizione_id:
                raise ValidationError({"casetta": "La casetta è di un'altra edizione."})
            altri = self.casetta.partecipanti.exclude(pk=self.pk).count()
            if altri >= self.casetta.posti:
                raise ValidationError({"casetta": f"Casetta al completo: {altri} persone su {self.casetta.posti}."})


class Squadra(models.Model):
    class Categoria(models.TextChoices):
        DUE = "2x2", "2x2"
        TRE = "3x3", "3x3"
        QUATTRO = "4x4", "4x4"

    class Genere(models.TextChoices):
        M = "M", "Maschile"
        F = "F", "Femminile"
        MIX = "Mix", "Mix"

    GENERI = {"2x2": ("M", "F", "Mix"), "3x3": ("M", "F"), "4x4": ("Mix",)}

    edizione = models.ForeignKey(Edizione, on_delete=models.CASCADE, related_name="squadre")
    nome = models.CharField("nome squadra", max_length=80)
    categoria = models.CharField("categoria", max_length=3, choices=Categoria.choices)
    genere = models.CharField("genere", max_length=3, choices=Genere.choices)
    giocatori = models.ManyToManyField(Partecipante, related_name="squadre", blank=True)
    esterni = models.CharField(
        "giocatori non iscritti", max_length=200, blank=True,
        help_text="Nomi separati da virgola. Contano nella divisione del costo: la loro parte si addebita "
                  "a qualcuno con l'extra.")

    class Meta:
        ordering = ["categoria", "genere", "nome"]

    def __str__(self):
        return f"{self.nome} ({self.categoria} {self.genere})"

    @property
    def lista_esterni(self):
        return [n.strip() for n in self.esterni.split(",") if n.strip()]

    @property
    def numero_giocatori(self):
        return len(self.giocatori.all()) + len(self.lista_esterni)

    def quota(self, edizione):
        """Costo squadra diviso per i giocatori, arrotondato in su ai 50 centesimi."""
        n = self.numero_giocatori
        if not n:
            return ZERO
        return (edizione.costo_squadra(self.categoria) / n * 2).to_integral_value(ROUND_CEILING) / 2


class VoceExtra(models.Model):
    """Righe libere voce/valore che entrano in Economics."""

    class Tipo(models.TextChoices):
        COSTO = "costo", "Costi fissi"
        ENTRATA = "entrata", "Altre entrate"
        INVESTIMENTO = "investimento", "Investimento BVT"

    edizione = models.ForeignKey(Edizione, on_delete=models.CASCADE, related_name="voci")
    tipo = models.CharField(max_length=15, choices=Tipo.choices)
    descrizione = models.CharField("voce", max_length=100)
    importo = euro("valore")

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return self.descrizione
