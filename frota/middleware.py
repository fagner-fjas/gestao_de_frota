from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect

from .services.viagens import acesso_motorista


class RestringirAcessoMotoristaMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if not acesso_motorista(request.user):
            return None
        nome = request.resolver_match.url_name or ''
        if nome.startswith('motorista_painel_') or nome == 'logout':
            return None
        if request.method in ('GET', 'HEAD') and (nome in ('plataforma', 'login') or request.path == '/'):
            return redirect('motorista_painel_lista')
        raise PermissionDenied('Esta conta utiliza exclusivamente o painel do motorista.')
