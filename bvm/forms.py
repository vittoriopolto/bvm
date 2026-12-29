from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db.models import Count
from django.db.models.functions import Lower
from django.utils import timezone

from .models import Casetta, Edizione, Pagamento, Partecipante, Squadra, User, VoceExtra

MAX_TENTATIVI, BLOCCO_SECONDI = 8, 15 * 60


class Stile:
    """Classi Bootstrap su tutti i campi."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for campo in self.fields.values():
            w = campo.widget
            if isinstance(w, forms.CheckboxInput):
                w.attrs.setdefault("class", "form-check-input")
            elif isinstance(w, forms.Select):
                w.attrs.setdefault("class", "form-select")
            else:
                w.attrs.setdefault("class", "form-control")
            if isinstance(campo, forms.DecimalField):
                w.attrs["step"] = "0.01"
            if isinstance(campo, forms.DateField):
                campo.widget = forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "form-control"})
            if isinstance(w, forms.Textarea):
                w.attrs["rows"] = 2


class LoginForm(AuthenticationForm):
    """Accesso con email; dopo troppi errori quell'email resta bloccata per 15 minuti da quell'indirizzo."""

    def clean(self):
        ip = self.request.META.get("HTTP_X_FORWARDED_FOR", self.request.META.get("REMOTE_ADDR", "")).split(",")[-1].strip()
        chiave = f"login:{ip}:{(self.cleaned_data.get('username') or '').strip().lower()}".replace(" ", "_")[:200]
        if cache.get(chiave, 0) >= MAX_TENTATIVI:
            raise ValidationError("Troppi tentativi: riprova tra 15 minuti.")
        try:
            dati = super().clean()
        except ValidationError:
            cache.set(chiave, cache.get(chiave, 0) + 1, BLOCCO_SECONDI)
            raise
        cache.delete(chiave)
        return dati


class EdizioneForm(Stile, forms.ModelForm):
    ZONE = [
        ("Soggiorni", "house-door", ["casette_45_numero", "casette_45_prezzo", "casette_67_numero", "casette_67_prezzo",
                                     "tassa_soggiorno", "notti"]),
        ("Costi partecipanti", "people", ["quota_4", "quota_5", "quota_6", "quota_7"]),
        ("Iscrizioni", "person-badge", ["costo_atleta", "costo_assicurazione", "costo_accompagnatore",
                                        "sconto_pernotto", "costo_bracciale", "costo_priority"]),
        ("Squadre", "trophy", ["costo_2x2", "costo_3x3", "costo_4x4"]),
        ("Consumazioni", "cup-straw", ["prezzo_spritz_bicchiere", "prezzo_spritz_litro", "prezzo_gin_bicchiere",
                                       "prezzo_gin_litro", "prezzo_birra"]),
        ("Vestiario", "bag", ["costo_maglietta", "costo_canotta", "magliette_ordinate"]),
    ]

    class Meta:
        model = Edizione
        fields = ["anno"] + [
            "casette_45_numero", "casette_45_prezzo", "casette_67_numero", "casette_67_prezzo", "tassa_soggiorno", "notti",
            "quota_4", "quota_5", "quota_6", "quota_7",
            "costo_atleta", "costo_assicurazione", "costo_accompagnatore", "sconto_pernotto", "costo_bracciale", "costo_priority",
            "costo_2x2", "costo_3x3", "costo_4x4",
            "prezzo_spritz_bicchiere", "prezzo_spritz_litro", "prezzo_gin_bicchiere", "prezzo_gin_litro", "prezzo_birra",
            "costo_maglietta", "costo_canotta", "magliette_ordinate",
        ]

    def zone(self):
        return [(titolo, icona, [self[c] for c in campi]) for titolo, icona, campi in self.ZONE]

    def clean_anno(self):
        anno = self.cleaned_data["anno"]
        if not 2000 <= anno <= 2100:
            raise ValidationError("Anno non valido.")
        return anno


class VoceForm(Stile, forms.ModelForm):
    class Meta:
        model = VoceExtra
        fields = ["descrizione", "importo"]


VociFormSet = forms.inlineformset_factory(Edizione, VoceExtra, form=VoceForm, extra=0, can_delete=True)


class CasettaForm(Stile, forms.ModelForm):
    class Meta:
        model = Casetta
        fields = ["nome", "posti", "referente", "note"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["referente"].queryset = self.instance.partecipanti.all()
        else:
            del self.fields["referente"]


class PagamentoForm(Stile, forms.ModelForm):
    data = forms.DateField(label="Data", initial=timezone.localdate)

    class Meta:
        model = Pagamento
        fields = ["importo", "metodo", "data"]


class CasettaSceltaField(forms.ModelChoiceField):
    def label_from_instance(self, c):
        return f"{c.nome} · {c.posti} persone ({c.occupati}/{c.posti})"


class PartecipanteForm(Stile, forms.ModelForm):
    casetta = CasettaSceltaField(queryset=Casetta.objects.none(), required=False, empty_label="Senza casetta")
    # Una sola tendina per modello e taglia: "M-XL" = maschile XL
    maglietta = forms.ChoiceField(required=False, choices=[("", "Nessuna")] + [
        (modello.label, [(f"{modello}-{t}", f"{modello.label} {t}") for t in Partecipante.Taglia.values])
        for modello in Partecipante.Vestibilita])

    class Meta:
        model = Partecipante
        exclude = ["edizione", "pagato", "vestibilita"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        p = self.instance
        if p.maglietta:
            self.initial["maglietta"] = f"{p.vestibilita or p.sesso}-{p.maglietta}"
        self.fields["casetta"].queryset = self.instance.edizione.casette.annotate(occupati=Count("partecipanti")).order_by(Lower("nome"))

    def clean_maglietta(self):
        self.instance.vestibilita, _, taglia = self.cleaned_data["maglietta"].partition("-")
        return taglia


class GiocatoriField(forms.ModelMultipleChoiceField):
    widget = forms.CheckboxSelectMultiple


class SquadraForm(Stile, forms.ModelForm):
    giocatori = GiocatoriField(queryset=Partecipante.objects.none(), required=False)

    class Meta:
        model = Squadra
        fields = ["nome", "categoria", "genere", "esterni", "giocatori"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["giocatori"].queryset = self.instance.edizione.partecipanti.filter(tipo__in=Partecipante.ATLETI)
        self.fields["giocatori"].widget.attrs.pop("class", None)

    def clean(self):
        d = super().clean()
        cat, gen = d.get("categoria"), d.get("genere")
        if cat and gen and gen not in Squadra.GENERI[cat]:
            self.add_error("genere", f"Il {cat} si gioca solo: {', '.join(Squadra.GENERI[cat])}.")
        giocatori = d.get("giocatori")
        if giocatori is not None and gen in ("M", "F"):
            fuori = [str(p) for p in giocatori if p.sesso != gen]
            if fuori:
                self.add_error("giocatori", f"Squadra {gen}, ma: {', '.join(fuori)}.")
        return d


class UtenteForm(Stile, forms.ModelForm):
    password = forms.CharField(label="password", required=False, strip=False,
                               widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    class Meta:
        model = User
        fields = ["first_name", "last_name", "email", "ruolo", "is_active", "password"]
        labels = {"first_name": "nome", "last_name": "cognome", "is_active": "attivo"}

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email=email).exclude(pk=self.instance.pk).exists():
            raise ValidationError("Esiste già un utente con questa email.")
        return email

    def clean_password(self):
        pw = self.cleaned_data["password"]
        if pw:
            validate_password(pw, self.instance)
        elif not self.instance.pk:
            raise ValidationError("Imposta una password iniziale.")
        return pw

    def save(self, commit=True):
        pw = self.cleaned_data["password"]
        vecchia = User.objects.get(pk=self.instance.pk).password if self.instance.pk else ""
        self.instance.password = vecchia
        if pw:
            self.instance.set_password(pw)
        return super().save(commit)
