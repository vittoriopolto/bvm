from django.urls import path

from . import views as v

urlpatterns = [
    path("", v.home, name="home"),
    path("edizione/", v.cambia_edizione, name="cambia_edizione"),
    path("iscrizioni/", v.iscrizioni, name="iscrizioni"),
    path("iscrizioni/nuova/", v.iscritto, name="iscritto_nuovo"),
    path("iscrizioni/<int:pk>/", v.iscritto, name="iscritto"),
    path("iscrizioni/<int:pk>/elimina/", v.iscritto_elimina, name="iscritto_elimina"),
    path("iscrizioni/<int:pk>/pagato/", v.iscritto_pagato, name="iscritto_pagato"),
    path("casette/", v.casette, name="casette"),
    path("casette/nuova/", v.casetta, name="casetta_nuova"),
    path("casette/<int:pk>/", v.casetta, name="casetta"),
    path("casette/<int:pk>/elimina/", v.casetta_elimina, name="casetta_elimina"),
    path("squadre/", v.squadre, name="squadre"),
    path("squadre/nuova/", v.squadra, name="squadra_nuova"),
    path("squadre/<int:pk>/", v.squadra, name="squadra"),
    path("squadre/<int:pk>/elimina/", v.squadra_elimina, name="squadra_elimina"),
    path("pagamenti/", v.pagamenti, name="pagamenti"),
    path("pagamenti/<int:pk>/acconto/", v.pagamento_nuovo, {"tipo": "acconto"}, name="nuovo_acconto"),
    path("pagamenti/<int:pk>/saldo/", v.pagamento_nuovo, {"tipo": "saldo"}, name="nuovo_saldo"),
    path("pagamenti/<int:pk>/elimina/", v.pagamento_elimina, name="pagamento_elimina"),
    path("economics/", v.economics, name="economics"),
    path("live/", v.live, name="live"),
    path("live/<int:pk>/", v.live_azione, name="live_azione"),
    path("configuratore/", v.configuratore, name="configuratore"),
    path("configuratore/nuova/", v.edizione_nuova, name="edizione_nuova"),
    path("utenti/", v.utenti, name="utenti"),
    path("utenti/nuovo/", v.utente, name="utente_nuovo"),
    path("utenti/<int:pk>/", v.utente, name="utente"),
]
