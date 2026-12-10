from .rollen import MODULES, alleen_eigen, mag


def organisatie(request):
    rol = getattr(request, 'rol', None)
    rechten = {m: mag(rol, m) for m in MODULES}
    schrijfrechten = {m: mag(rol, m, True) for m in MODULES}
    user = getattr(request, 'user', None)
    from instellingen.models import Instellingen
    org = getattr(request, 'organisatie', None)
    return {
        'org': org,
        'inst': Instellingen.voor(org),
        'rol': rol,
        'alleen_eigen': alleen_eigen(rol),
        'rechten': rechten,
        'schrijfrechten': schrijfrechten,
        'mijn_organisaties': user.organisaties() if user and user.is_authenticated else [],
    }
