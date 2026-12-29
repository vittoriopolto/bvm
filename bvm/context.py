from .models import Edizione


def edizione_corrente(request):
    """L'edizione scelta nel menu, altrimenti la più recente."""
    if not hasattr(request, "_edizione"):
        scelta = Edizione.objects.filter(anno=request.session.get("anno")).first() if "anno" in request.session else None
        request._edizione = scelta or Edizione.objects.first()
    return request._edizione


def edizioni(request):
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return {}
    return {"edizione": edizione_corrente(request), "edizioni": Edizione.objects.all()}
