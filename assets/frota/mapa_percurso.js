function coordenadasPercurso(endereco) {
  const { latitude, longitude } = endereco || {};
  if (latitude == null || longitude == null || latitude === '' || longitude === '') return null;
  const lat = Number(latitude);
  const lng = Number(longitude);
  return Math.abs(lat) <= 90 && Math.abs(lng) <= 180 ? [lng, lat] : null;
}

function tipoPontoPercurso(indice, quantidade) {
  if (indice === 0) return 'saida';
  return indice === quantidade - 1 ? 'chegada' : 'intermediario';
}

const distanciaPercurso = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 3 });

function formatarDistanciaPercurso(metros) {
  return distanciaPercurso.format(metros / 1000) + ' km';
}

function formatarDuracaoPercurso(segundos) {
  const total = Math.round(segundos);
  const horas = Math.floor(total / 3600);
  const minutos = Math.floor(total / 60) % 60;
  const resto = total % 60;
  return [horas && horas + ' h', minutos && minutos + ' min', resto && resto + ' s']
    .filter(Boolean).join(' ') || '0 s';
}

function descreverTrecho(trecho, indice) {
  const titulo = 'Trecho ' + (indice + 1) + ' → ' + (indice + 2) + ': ';
  if (!trecho) return titulo + 'sem localização';
  return titulo + formatarDistanciaPercurso(trecho.distancia_m)
    + ' · ' + formatarDuracaoPercurso(trecho.duracao_s);
}

class MapaPercurso {
  constructor(elemento, status) {
    this.status = status;
    this.marcadores = [];
    this.pontos = [];
    this.trechos = [];
    this.lib = window.maplibregl;
    try {
      this.mapa = new this.lib.Map({
        container: elemento,
        style: 'https://tiles.openfreemap.org/styles/liberty',
        center: [-36.88, -7.67],
        zoom: 10,
      });
      this.mapa.addControl(new this.lib.NavigationControl({ showCompass: false }));
      adicionarBotaoVisaoMapa(this.mapa, () => {
        this.mapa.jumpTo({ center: [-36.88, -7.67], zoom: 10, bearing: 0, pitch: 0 });
        this.ajustarEnquadramento();
      });
    } catch {
      this.mapa?.remove();
      this.mapa = null;
      elemento.hidden = true;
      status.textContent = 'Mapa indisponível no momento.';
      return;
    }
    this.mapa.on('error', () => { status.textContent = 'Falha ao carregar o mapa.'; });
    this.mapa.on('load', () => {
      this.mapa.addSource('percurso', { type: 'geojson', data: this.linha() });
      this.mapa.addLayer({
        id: 'percurso', type: 'line', source: 'percurso',
        paint: { 'line-color': '#2563eb', 'line-width': 6 },
      });
      this.mapa.on('click', 'percurso', ({ features, lngLat }) => {
        const indice = Number(features?.[0]?.properties.indice);
        const trecho = this.trechos[indice];
        if (!trecho) return;
        this.popupTrecho?.remove();
        this.popupTrecho = new this.lib.Popup().setLngLat(lngLat)
          .setText(descreverTrecho(trecho, indice)).addTo(this.mapa);
      });
      this.mapa.on('mouseenter', 'percurso', () => { this.mapa.getCanvas().style.cursor = 'pointer'; });
      this.mapa.on('mouseleave', 'percurso', () => { this.mapa.getCanvas().style.cursor = ''; });
    });
  }

  linha() {
    return {
      type: 'FeatureCollection',
      features: this.trechos.flatMap((trecho, indice) => trecho?.linha.length >= 2 ? [{
        type: 'Feature', properties: { indice },
        geometry: { type: 'LineString', coordinates: trecho.linha },
      }] : []),
    };
  }

  tracar(trechos) {
    this.trechos = trechos;
    if (!this.mapa) return;
    this.popupTrecho?.remove();
    this.mapa.getSource('percurso')?.setData(this.linha());
    if (trechos.some((trecho) => trecho?.linha.length >= 2)) this.ajustarEnquadramento();
  }

  ajustarEnquadramento() {
    const limites = new this.lib.LngLatBounds();
    const coordenadas = this.pontos.map((ponto) => ponto.coordenadas).filter(Boolean);
    for (const ponto of coordenadas) limites.extend(ponto);
    for (const trecho of this.trechos) {
      for (const ponto of trecho?.linha || []) limites.extend(ponto);
    }
    if (coordenadas.length > 0) this.mapa.fitBounds(limites, { padding: 48, maxZoom: 16, duration: 0 });
  }

  atualizar(pontos) {
    this.pontos = pontos;
    if (!this.mapa) return;

    this.marcadores.forEach((marcador) => marcador?.remove());
    this.marcadores = pontos.map(({ coordenadas, nome }, indice) => {
      if (!coordenadas) return null;
      const icone = document.createElement('button');
      icone.type = 'button';
      icone.className = 'marcador-percurso';
      icone.dataset.tipo = tipoPontoPercurso(indice, pontos.length);
      icone.textContent = indice + 1;
      icone.setAttribute('aria-label', 'Ponto ' + (indice + 1) + ': ' + nome);
      const popup = new this.lib.Popup({ offset: 20 }).setText(nome);
      return new this.lib.Marker({ element: icone, anchor: 'bottom' })
        .setLngLat(coordenadas).setPopup(popup).addTo(this.mapa);
    });

    this.ajustarEnquadramento();
    this.status.textContent = pontos.some((ponto) => ponto.coordenadas) ? '' : 'Nenhum ponto tem localização marcada.';
  }

  mostrar(indice) {
    const marcador = this.marcadores[indice];
    if (!marcador) return;
    this.mapa.jumpTo({ center: marcador.getLngLat(), zoom: Math.max(this.mapa.getZoom(), 16) });
    if (!marcador.getPopup().isOpen()) marcador.togglePopup();
  }
}

function configurarSugestaoPercurso(campo, botao) {
  if (!campo || !botao) return () => {};
  let sugestao = null;
  function atualizar() {
    botao.hidden = sugestao === null || (campo.value !== '' && Number(campo.value) === Number(sugestao));
  }
  botao.addEventListener('click', () => {
    if (sugestao === null) return;
    campo.value = sugestao;
    atualizar();
    campo.focus();
  });
  campo.addEventListener('input', atualizar);
  return (valor) => {
    sugestao = valor;
    atualizar();
  };
}

class RoteamentoPercurso {
  constructor(painel, mapa, csrf, campos = {}) {
    this.url = painel.dataset.roteamentoUrl;
    this.mapa = mapa;
    this.csrf = csrf;
    this.status = painel.querySelector('[data-status-roteamento]');
    this.lista = painel.querySelector('[data-distancias-trechos]');
    this.total = painel.querySelector('[data-distancia-total]');
    this.duracaoTotal = painel.querySelector('[data-duracao-total]');
    this.sugerirDistancia = configurarSugestaoPercurso(
      campos.distancia, painel.querySelector('[data-aplicar-distancia-roteada]'),
    );
    this.sugerirDuracao = configurarSugestaoPercurso(
      campos.duracao, painel.querySelector('[data-aplicar-duracao-roteada]'),
    );
  }

  atualizar(pontos) {
    const coordenadas = pontos.map((ponto) => ponto.coordenadas);
    const chave = JSON.stringify(coordenadas);
    if (chave === this.chave) return;
    this.chave = chave;
    this.controle?.abort();
    window.clearTimeout(this.timer);
    this.mapa.tracar([]);
    this.lista.replaceChildren();
    this.total.hidden = true;
    this.duracaoTotal.hidden = true;
    this.sugerirDistancia(null);
    this.sugerirDuracao(null);

    if (pontos.length < 2) {
      this.status.textContent = 'Adicione pelo menos dois pontos para calcular o percurso.';
      return;
    }
    if (!coordenadas.some((ponto, indice) => ponto && coordenadas[indice + 1])) {
      this.status.textContent = 'Marque a localização de pontos consecutivos para calcular os trechos.';
      return;
    }
    this.status.textContent = 'Calculando o caminho pelas vias…';
    this.controle = new AbortController();
    const { signal } = this.controle;
    this.timer = window.setTimeout(() => this.consultar(coordenadas, signal), 350);
  }

  async consultar(pontos, signal, tentativa = 0) {
    try {
      const resposta = await fetch(this.url, {
        method: 'POST',
        mode: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': this.csrf },
        body: JSON.stringify({ pontos }),
        signal,
      });
      if (signal.aborted) return;
      if (resposta.status === 429 && tentativa === 0) {
        this.timer = window.setTimeout(() => this.consultar(pontos, signal, 1), 1100);
        return;
      }
      const resultado = await resposta.json();
      if (signal.aborted) return;
      if (!resposta.ok) {
        this.status.textContent = resultado.erro || 'Não foi possível calcular o percurso pelas vias.';
        return;
      }
      this.exibir(resultado);
    } catch {
      if (!signal.aborted) this.status.textContent = 'Não foi possível calcular o percurso pelas vias.';
    }
  }

  exibir({ trechos, distancia_total_m: total, duracao_total_s: duracao }) {
    this.mapa.tracar(trechos);
    this.status.textContent = total === null
      ? 'Marque todos os pontos para obter a distância e o tempo totais.'
      : 'Trajeto escolhido pelo menor tempo estimado para automóvel.';
    this.lista.replaceChildren(...trechos.map((trecho, indice) => {
      const item = document.createElement('li');
      item.textContent = descreverTrecho(trecho, indice);
      return item;
    }));
    if (total !== null) {
      this.total.textContent = 'Distância total: ' + formatarDistanciaPercurso(total);
      this.total.hidden = false;
      this.sugerirDistancia((Math.round(total / 100) / 10).toFixed(1));
    }
    if (duracao !== null) {
      this.duracaoTotal.textContent = 'Tempo total estimado: ' + formatarDuracaoPercurso(duracao);
      this.duracaoTotal.hidden = false;
      this.sugerirDuracao(String(Math.max(1, Math.ceil(duracao / 60))));
    }
  }
}

const detalhePercurso = document.querySelector('[data-detalhe-percurso]');
if (detalhePercurso) {
  const mapa = new MapaPercurso(
    detalhePercurso.querySelector('[data-mapa-percurso]'),
    detalhePercurso.querySelector('[data-status-percurso]'),
  );
  const pontos = Array.from(detalhePercurso.querySelectorAll('[data-ponto-percurso]'), (ponto, indice) => {
    const botao = ponto.querySelector('[data-mostrar-endereco]');
    if (botao && mapa.mapa) {
      botao.disabled = false;
      botao.addEventListener('click', () => mapa.mostrar(indice));
    }
    return { nome: ponto.dataset.nome, coordenadas: coordenadasPercurso(ponto.dataset) };
  });
  mapa.atualizar(pontos);
  const csrf = detalhePercurso.querySelector('input[name="csrfmiddlewaretoken"]').value;
  new RoteamentoPercurso(detalhePercurso, mapa, csrf).atualizar(pontos);
}
