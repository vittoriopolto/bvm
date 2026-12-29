from functools import wraps

from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q
from django.db.models.functions import Lower
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import calcoli
from .context import edizione_corrente
from .forms import (CasettaForm, EdizioneForm, PagamentoForm, PartecipanteForm, SquadraForm, UtenteForm, VociFormSet)
from .models import BEVANDE, ZERO, Casetta, Edizione, Pagamento, Partecipante, Squadra, User, VoceExtra


def solo_admin(vista):
    @wraps(vista)
    def interna(request, *args, **kwargs):
        if not request.user.is_admin_app:
            raise PermissionDenied
        return vista(request, *args, **kwargs)
    return interna


def con_edizione(vista):
    """Passa l'edizione scelta nel menu; se non ce n'è nessuna si parte dal configuratore."""
    @wraps(vista)
    def interna(request, *args, **kwargs):
        ed = edizione_corrente(request)
        if ed is None:
            if request.user.is_admin_app:
                return redirect("edizione_nuova")
            raise PermissionDenied
        return vista(request, ed, *args, **kwargs)
    return interna


def home(request):
    return redirect("iscrizioni")


@require_POST
def cambia_edizione(request):
    ed = Edizione.objects.filter(anno=request.POST.get("anno") if request.POST.get("anno", "").isdigit() else 0).first()
    if ed:
        request.session["anno"] = ed.anno
    return redirect("iscrizioni")


# --- Iscrizioni ---

@con_edizione
def iscrizioni(request, ed):
    # Ricerca, filtri e ordinamento li fa il browser (app.js) su tutte le righe
    taglie = Partecipante.Taglia.values
    righe, totale = [], ZERO
    for p in calcoli.con_dettagli(ed):
        c = calcoli.conto(p, ed)
        totale += c["totale"]
        righe.append({
            "p": p, "conto": c, "bevande": [getattr(p, q) for q, _, _ in BEVANDE],
            # numeri per ordinare le taglie da S a XXL, prima le maschili
            "ordine_maglietta": (10 if p.vestibilita == "F" else 0) + taglie.index(p.maglietta) + 1 if p.maglietta else "",
            "ordine_canotta": taglie.index(p.canotta) + 1 if p.canotta else "",
        })
    return render(request, "bvm/iscrizioni.html", {
        "righe": righe, "totale": totale, "bevande": [n for _, _, n in BEVANDE],
        "casette": ed.casette.all(), "tipi_casetta": Casetta.NOMI_TIPO.items(), "tipi": Partecipante.Tipo.choices,
    })


@con_edizione
def iscritto(request, ed, pk=None):
    persona = get_object_or_404(calcoli.con_dettagli(ed), pk=pk) if pk else Partecipante(edizione=ed)
    iniziali = {} if pk or not request.GET.get("casetta", "").isdigit() else {"casetta": request.GET["casetta"]}
    form = PartecipanteForm(request.POST or None, instance=persona, initial=iniziali)
    if request.method == "POST" and form.is_valid():
        p = form.save()
        # Il referente deve restare una persona della casetta; chi non è atleta esce dalle squadre
        Casetta.objects.filter(referente=p).exclude(pk=p.casetta_id).update(referente=None)
        if not p.is_atleta:
            p.squadre.clear()
        messages.success(request, f"{p} salvato.")
        if "altro" in request.POST:
            return redirect(f"/iscrizioni/nuova/?casetta={p.casetta_id or ''}")
        return redirect("iscrizioni")
    return render(request, "bvm/iscritto.html", {
        "form": form, "persona": persona, "conto": calcoli.conto(persona, ed) if pk and not form.errors else None,
        "bevande": [form[q] for q, _, _ in BEVANDE],
    })


@require_POST
@con_edizione
def iscritto_elimina(request, ed, pk):
    p = get_object_or_404(ed.partecipanti, pk=pk)
    p.delete()
    messages.success(request, f"{p} eliminato.")
    return redirect("iscrizioni")


@require_POST
@con_edizione
def iscritto_pagato(request, ed, pk):
    p = get_object_or_404(ed.partecipanti, pk=pk, casetta=None)
    p.pagato = not p.pagato
    p.save(update_fields=["pagato"])
    return redirect("pagamenti")


# --- Casette ---

@con_edizione
def casette(request, ed):
    return render(request, "bvm/casette.html", {
        "casette": ed.casette.select_related("referente").annotate(occupati=Count("partecipanti")).order_by(Lower("nome")),
        "disponibilita": ed.disponibilita(),
    })


@con_edizione
def casetta(request, ed, pk=None):
    c = get_object_or_404(ed.casette, pk=pk) if pk else Casetta(edizione=ed)
    form = CasettaForm(request.POST or None, instance=c)
    if request.method == "POST" and form.is_valid():
        c = form.save()
        messages.success(request, f"Casetta {c} salvata.")
        return redirect("casette")
    persone = [{"p": p, "conto": calcoli.conto(p, ed)} for p in calcoli.con_dettagli(ed).filter(casetta=c)] if pk else []
    return render(request, "bvm/casetta.html", {
        "form": form, "casetta": c, "persone": persone, "disponibilita": ed.disponibilita(),
        "totale": sum((r["conto"]["totale"] for r in persone), ZERO),
    })


@require_POST
@con_edizione
def casetta_elimina(request, ed, pk):
    c = get_object_or_404(ed.casette, pk=pk)
    if c.partecipanti.exists() or c.pagamenti.exists():
        messages.error(request, "Si può eliminare solo una casetta vuota e senza pagamenti.")
        return redirect("casetta", pk=pk)
    c.delete()
    messages.success(request, f"Casetta {c} eliminata.")
    return redirect("casette")


# --- Squadre ---

@con_edizione
def squadre(request, ed):
    return render(request, "bvm/squadre.html", {"squadre": ed.squadre.prefetch_related("giocatori")})


@con_edizione
def squadra(request, ed, pk=None):
    s = get_object_or_404(ed.squadre, pk=pk) if pk else Squadra(edizione=ed)
    form = SquadraForm(request.POST or None, instance=s)
    if request.method == "POST" and form.is_valid():
        s = form.save()
        messages.success(request, f"Squadra {s} salvata.")
        return redirect("squadre")
    return render(request, "bvm/squadra.html", {"form": form, "squadra": s})


@require_POST
@con_edizione
def squadra_elimina(request, ed, pk):
    s = get_object_or_404(ed.squadre, pk=pk)
    s.delete()
    messages.success(request, "Squadra eliminata.")
    return redirect("squadre")


# --- Pagamenti ed Economics ---

@con_edizione
def pagamenti(request, ed):
    righe, senza, totali = calcoli.pagamenti(ed)
    return render(request, "bvm/pagamenti.html", {"righe": righe, "senza": senza, "totali": totali, "form": PagamentoForm()})


@require_POST
@con_edizione
def pagamento_nuovo(request, ed, pk, tipo):
    c = get_object_or_404(ed.casette, pk=pk)
    form = PagamentoForm(request.POST, instance=Pagamento(casetta=c, tipo=tipo))
    if form.is_valid():
        form.save()
    else:
        errori = " ".join(e for elenco in form.errors.values() for e in elenco)
        messages.error(request, f"{c}: pagamento non registrato. {errori}")
    return redirect(f"{reverse('pagamenti')}#c{c.pk}")


@require_POST
@con_edizione
def pagamento_elimina(request, ed, pk):
    p = get_object_or_404(Pagamento, pk=pk, casetta__edizione=ed)
    p.delete()
    return redirect(f"{reverse('pagamenti')}#c{p.casetta_id}")


@solo_admin
@con_edizione
def economics(request, ed):
    return render(request, "bvm/economics.html", calcoli.economics(ed))


# --- Live ---

@con_edizione
def live(request, ed):
    tutte = list(ed.casette.select_related("referente").annotate(occupati=Count("partecipanti")).order_by(Lower("nome")))
    stato = request.GET.get("stato", "")
    conteggi = [(s, nome, sum(c.stato == s for c in tutte)) for s, nome in (
        ("da_assegnare", "Da assegnare"), ("assegnata", "Da consegnare"), ("dentro", "Check-in"), ("uscita", "Check-out"))]
    return render(request, "bvm/live.html", {
        "casette": [c for c in tutte if not stato or c.stato == stato], "conteggi": conteggi, "stato": stato,
    })


@require_POST
@con_edizione
def live_azione(request, ed, pk):
    azione = request.POST.get("azione")
    with transaction.atomic():
        c = get_object_or_404(ed.casette.select_for_update(), pk=pk)
        if azione == "numero":
            numero = request.POST.get("numero", "").strip()[:10]
            doppia = ed.casette.filter(numero_reale__iexact=numero).exclude(pk=pk).first() if numero else None
            if doppia:
                messages.error(request, f"La casa {numero} è già assegnata a {doppia}.")
            elif c.check_in:
                messages.error(request, "Dopo il check-in il numero non si cambia: annulla prima il check-in.")
            else:
                c.numero_reale = numero
        elif azione == "check_in" and c.stato == "assegnata":
            c.check_in = timezone.now()
        elif azione == "check_out" and c.stato == "dentro":
            c.check_out = timezone.now()
        elif azione == "annulla":
            if c.check_out:
                c.check_out = None
            else:
                c.check_in = None
        else:
            messages.error(request, f"{c}: lo stato è cambiato nel frattempo, ricontrolla.")
        c.save(update_fields=["numero_reale", "check_in", "check_out"])
    stato = request.POST.get("stato", "")
    return redirect(f"/live/?stato={stato}#c{pk}" if stato in ("da_assegnare", "assegnata", "dentro", "uscita") else f"/live/#c{pk}")


# --- Configurazione (admin) ---

def _formset_voci(ed, data=None):
    return [
        (tipo, etichetta, VociFormSet(data, instance=ed, prefix=tipo, queryset=ed.voci.filter(tipo=tipo)))
        for tipo, etichetta in VoceExtra.Tipo.choices
    ]


@solo_admin
@con_edizione
def configuratore(request, ed):
    form = EdizioneForm(request.POST or None, instance=ed)
    voci = _formset_voci(ed, request.POST or None)
    if request.method == "POST" and all([form.is_valid(), *(fs.is_valid() for _, _, fs in voci)]):
        with transaction.atomic():
            form.save()
            for tipo, _, fs in voci:
                for f in fs.forms:
                    f.instance.tipo = tipo
                fs.save()
        request.session["anno"] = ed.anno
        messages.success(request, "Configurazione salvata.")
        return redirect("configuratore")
    if form.errors:
        ed.refresh_from_db()
    return render(request, "bvm/configuratore.html", {"form": form, "voci": voci, "nuova": False})


@solo_admin
def edizione_nuova(request):
    """Nuova annata: parte dai prezzi dell'ultima, da rivedere prima di salvare."""
    ultima = Edizione.objects.first()
    iniziali = {}
    if ultima:
        iniziali = {f: getattr(ultima, f) for f in EdizioneForm.Meta.fields}
        iniziali.update(anno=ultima.anno + 1, magliette_ordinate=None)
    form = EdizioneForm(request.POST or None, initial=iniziali)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            ed = form.save()
            if ultima:  # stesse voci di costo, importi da compilare
                VoceExtra.objects.bulk_create(
                    VoceExtra(edizione=ed, tipo=v.tipo, descrizione=v.descrizione, importo=0)
                    for v in ultima.voci.filter(tipo=VoceExtra.Tipo.COSTO))
        request.session["anno"] = ed.anno
        messages.success(request, f"{ed} creata. Compila ora i costi fissi in fondo alla pagina.")
        return redirect("configuratore")
    return render(request, "bvm/configuratore.html", {"form": form, "voci": [], "nuova": True, "ultima": ultima})


@solo_admin
def utenti(request):
    return render(request, "bvm/utenti.html", {"utenti": User.objects.all()})


@solo_admin
def utente(request, pk=None):
    u = get_object_or_404(User, pk=pk) if pk else User()
    form = UtenteForm(request.POST or None, instance=u)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        altri_admin = User.objects.filter(Q(ruolo=User.Ruolo.ADMIN), is_active=True).exclude(pk=u.pk).exists()
        if not altri_admin and (d["ruolo"] != User.Ruolo.ADMIN or not d["is_active"]):
            form.add_error(None, "Deve restare almeno un admin attivo.")
        else:
            if d["ruolo"] != User.Ruolo.ADMIN:
                u.is_superuser = u.is_staff = False
            u = form.save()
            if u.pk == request.user.pk:
                update_session_auth_hash(request, u)
            messages.success(request, f"Utente {u.nome} salvato.")
            return redirect("utenti")
    return render(request, "bvm/utente.html", {"form": form, "utente": u})
