const cadastroEnderecos = document.querySelector('[data-enderecos]');
const listaEnderecos = cadastroEnderecos.querySelector('[data-lista-enderecos]');
const totalEnderecos = cadastroEnderecos.querySelector('input[name="enderecos-TOTAL_FORMS"]');
const modeloEndereco = cadastroEnderecos.querySelector('[data-novo-endereco]');
const botaoAdicionarEndereco = cadastroEnderecos.querySelector('[data-adicionar-endereco]');

function configurarEndereco(endereco) {
  configurarCep(endereco);
  const latitude = endereco.querySelector('input[name$="-latitude"]');
  const longitude = endereco.querySelector('input[name$="-longitude"]');
  const mapaElemento = endereco.querySelector('[data-mapa-endereco]');
  const ajuda = endereco.querySelector('[data-ajuda-mapa]');
  const botaoMapa = endereco.querySelector('[data-abrir-mapa]');
  const excluir = endereco.querySelector('[data-excluir-endereco] input');
  const mensagemIndisponivel = 'O mapa está indisponível. Informe a latitude e a longitude nos campos acima.';
  let mapa;
  let marcador;

  function coordenadas() {
    const lat = latitude.valueAsNumber;
    const lng = longitude.valueAsNumber;
    if (Math.abs(lat) <= 90 && Math.abs(lng) <= 180) return [lng, lat];
    return null;
  }

  function atualizarMarcador(ponto) {
    if (ponto) {
      if (marcador) marcador.setLngLat(ponto);
      else marcador = new window.maplibregl.Marker().setLngLat(ponto).addTo(mapa);
    } else if (marcador) {
      marcador.remove();
      marcador = null;
    }
  }

  botaoMapa.addEventListener('click', () => {
    ajuda.hidden = false;
    if (!mapaElemento.hidden) {
      mapaElemento.hidden = true;
      ajuda.hidden = true;
      botaoMapa.setAttribute('aria-expanded', 'false');
      return;
    }

    if (!window.maplibregl) {
      ajuda.textContent = mensagemIndisponivel;
      return;
    }

    const ponto = coordenadas();
    try {
      mapaElemento.hidden = false;
      ajuda.textContent = 'Clique no mapa para marcar a localização do endereço.';
      if (!mapa) {
        mapa = new window.maplibregl.Map({
          container: mapaElemento,
          style: 'https://tiles.openfreemap.org/styles/liberty',
          center: ponto || [-36.88, -7.67],
          zoom: ponto ? 17 : 10,
          maxZoom: 19,
        });
        mapa.addControl(new window.maplibregl.NavigationControl({ showCompass: false }));
        adicionarBotaoVisaoMapa(mapa, () => mapa.jumpTo({
          center: ponto || [-36.88, -7.67], zoom: ponto ? 17 : 10, bearing: 0, pitch: 0,
        }));
        mapa.on('error', () => {
          ajuda.textContent = 'Falha ao carregar o mapa. Você também pode informar as coordenadas acima.';
        });
        mapa.on('click', ({ lngLat }) => {
          const { lat, lng } = lngLat.wrap();
          latitude.value = lat.toFixed(6);
          longitude.value = lng.toFixed(6);
          atualizarMarcador(coordenadas());
        });
      }
      mapa.resize();
      atualizarMarcador(ponto);
      if (ponto) mapa.jumpTo({ center: ponto });
      botaoMapa.setAttribute('aria-expanded', 'true');
    } catch {
      mapa?.remove();
      mapa = null;
      marcador = null;
      mapaElemento.hidden = true;
      ajuda.textContent = mensagemIndisponivel;
    }
  });

  for (const campo of [latitude, longitude]) {
    campo.addEventListener('change', () => {
      if (!mapa) return;
      const ponto = coordenadas();
      atualizarMarcador(ponto);
      if (ponto && !mapaElemento.hidden) mapa.panTo(ponto);
    });
  }

  if (endereco.matches('details')) {
    endereco.addEventListener('invalid', () => {
      endereco.open = true;
    }, true);
    endereco.addEventListener('toggle', () => {
      if (endereco.open && !mapaElemento.hidden) mapa?.resize();
    });
  }

  function removerEndereco() {
    excluir.checked = true;
    endereco.hidden = true;
    mapa?.remove();
    for (const campo of endereco.querySelectorAll('input:not([type="hidden"])')) {
      if (campo !== excluir) campo.disabled = true;
    }
  }

  if (excluir.checked) removerEndereco();
  endereco.querySelector('[data-remover-endereco]').addEventListener('click', () => {
    removerEndereco();
    botaoAdicionarEndereco.focus();
  });
}

listaEnderecos.querySelectorAll('[data-endereco]').forEach(configurarEndereco);
botaoAdicionarEndereco.addEventListener('click', () => {
  const indice = Number(totalEnderecos.value);
  const novo = document.createElement('template');
  novo.innerHTML = modeloEndereco.innerHTML.replaceAll('__prefix__', String(indice));
  const endereco = novo.content.firstElementChild;
  listaEnderecos.append(endereco);
  totalEnderecos.value = indice + 1;
  configurarEndereco(endereco);
  endereco.querySelector('input[name$="-titulo"]').focus();
});
