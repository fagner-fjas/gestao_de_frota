const mapaEnderecosElemento = document.querySelector('[data-mapa-enderecos]');
const mapaEnderecosStatus = document.querySelector('[data-mapa-status]');

function iniciarMapaEnderecos() {
  if (!window.maplibregl) {
    mapaEnderecosElemento.hidden = true;
    mapaEnderecosStatus.textContent = 'Mapa indisponível no momento.';
    return;
  }

  const botoes = document.querySelectorAll('[data-mostrar-endereco]');
  const pontos = Array.from(botoes, (botao) => ({
    botao,
    nome: botao.dataset.nome,
    coordenadas: [Number(botao.dataset.longitude), Number(botao.dataset.latitude)],
  }));
  const { Map, Marker, Popup, LngLatBounds, NavigationControl } = window.maplibregl;

  let mapa;
  try {
    mapa = new Map({
      container: mapaEnderecosElemento,
      style: 'https://tiles.openfreemap.org/styles/liberty',
      center: pontos[0].coordenadas,
      zoom: 16,
      maxZoom: 19,
    });
    mapa.addControl(new NavigationControl({ showCompass: false }));
    mapa.on('error', () => {
      mapaEnderecosStatus.textContent = 'Falha ao carregar o mapa.';
    });
  } catch {
    mapa?.remove();
    mapaEnderecosElemento.hidden = true;
    mapaEnderecosStatus.textContent = 'Mapa indisponível no momento.';
    return;
  }

  const limites = new LngLatBounds();
  for (const { botao, nome, coordenadas } of pontos) {
    limites.extend(coordenadas);
    const popup = new Popup({ offset: 25 }).setText(nome);
    new Marker().setLngLat(coordenadas).setPopup(popup).addTo(mapa);
    botao.disabled = false;
    botao.addEventListener('click', () => {
      mapa.jumpTo({ center: coordenadas, zoom: Math.max(mapa.getZoom(), 16) });
      popup.setLngLat(coordenadas).addTo(mapa);
    });
  }
  function restaurarVisao() {
    mapa.jumpTo({ center: pontos[0].coordenadas, zoom: 16, bearing: 0, pitch: 0 });
    if (pontos.length > 1) mapa.fitBounds(limites, { padding: 48, maxZoom: 16, duration: 0 });
  }
  restaurarVisao();
  adicionarBotaoVisaoMapa(mapa, restaurarVisao);
}

iniciarMapaEnderecos();
