from html.parser import HTMLParser
from types import SimpleNamespace

from django.template.loader import render_to_string
from django.test import SimpleTestCase
from django.urls import reverse


class LinksSidebar(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        atributos = dict(attrs)
        if tag == 'a' and 'menu-item' in atributos.get('class', '').split():
            self.links.append(atributos)


class SidebarTest(SimpleTestCase):
    def renderizar(self, caminho, gestor=True, gps=True):
        html = render_to_string('partials/sidebar.html', {
            'request': SimpleNamespace(path=caminho, user=SimpleNamespace(is_staff=gestor)),
            'perms': {'rastreamento': {'view_dispositivogps': gps}},
        })
        parser = LinksSidebar()
        parser.feed(html)
        return html, parser.links

    def test_rota_atual_mantem_destaque(self):
        for nome in ('plataforma', 'viagem_lista', 'programacao_lista', 'rota_lista',
                     'veiculo_lista', 'motorista_lista', 'passageiro_lista',
                     'gps_dispositivos', 'rastreamento', 'historico_localizacao'):
            with self.subTest(nome=nome):
                caminho = reverse(nome)
                _, links = self.renderizar(caminho)
                ativos = [link for link in links if 'menu-item-active' in link['class'].split()]
                self.assertEqual([link['href'] for link in ativos], [caminho])
                self.assertEqual(ativos[0].get('aria-current'), 'true')

    def test_restricoes_do_menu_preservadas(self):
        html, links = self.renderizar(reverse('plataforma'), gestor=False, gps=False)
        destinos = {link['href'] for link in links}
        for nome in ('programacao_lista', 'gps_dispositivos', 'rastreamento', 'historico_localizacao'):
            self.assertNotIn(reverse(nome), destinos)
        self.assertIn('id="app-sidebar"', html)
        self.assertIn('<span class="sidebar-label">Painel</span>', html)
