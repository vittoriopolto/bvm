"""Lanciato ogni 2 minuti da bvm-foglio.timer: porta sui fogli Google le modifiche fatte nel sito."""
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from bvm import foglio
from bvm.models import Edizione


class Command(BaseCommand):
    help = "Aggiorna i fogli Google delle edizioni che ne hanno uno collegato"

    def handle(self, *args, **options):
        if not Path(settings.GOOGLE_CHIAVE).exists():
            return
        errori = []
        for ed in Edizione.objects.exclude(foglio_google=""):
            try:
                if foglio.aggiorna(ed):
                    self.stdout.write(f"{ed}: foglio aggiornato")
            except foglio.ErroreFoglio as e:
                errori.append(f"{ed}: {e}")
        if errori:
            raise CommandError(" ".join(errori))
