(() => {
  'use strict';
  const raiz = document.getElementById('historico-gps');
  if (!raiz) return;

  const form = document.getElementById('historico-form');
  const veiculo = document.getElementById('historico-veiculo');
  const periodoBloco = document.getElementById('historico-periodo');
  const viagemBloco = document.getElementById('historico-viagem-bloco');
  const inicio = document.getElementById('historico-inicio');
  const fim = document.getElementById('historico-fim');
  const viagem = document.getElementById('historico-viagem');
  const maisViagens = document.getElementById('historico-mais-viagens');
  const viagensStatus = document.getElementById('historico-viagens-status');
  const consultar = document.getElementById('historico-consultar');
  const alerta = document.getElementById('historico-alerta');
  const status = document.getElementById('historico-status');
  const total = document.getElementById('historico-total');
  const primeiro = document.getElementById('historico-primeiro');
  const ultimo = document.getElementById('historico-ultimo');
  let pedidoViagens = null;
  let pedidoDados = null;
  let proximaPagina = null;

  const formatadorHora = new Intl.DateTimeFormat('pt-BR', {
    timeZone: 'America/Fortaleza', dateStyle: 'short', timeStyle: 'medium',
  });
  function formatarHora(valor) {
    if (!valor) return '—';
    const data = new Date(valor);
    return Number.isNaN(data.getTime()) ? '—' : formatadorHora.format(data);
  }

  function mostrarAlerta(mensagem, tipo = 'aviso') {
    alerta.textContent = mensagem;
    alerta.dataset.tipo = tipo;
    alerta.hidden = !mensagem;
  }

  if (!window.L) {
    mostrarAlerta('Não foi possível carregar o Leaflet. Verifique a conexão.', 'erro');
    consultar.disabled = true;
    return;
  }

  const mapa = L.map('historico-mapa', { preferCanvas: true }).setView([-7.67, -36.88], 9);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19,
    referrerPolicy: 'strict-origin-when-cross-origin',
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  }).addTo(mapa);
  const camada = L.layerGroup().addTo(mapa);
  let visaoInicial = [mapa.getCenter(), mapa.getZoom()];
  if (typeof adicionarBotaoVisaoMapa === 'function') {
    adicionarBotaoVisaoMapa(mapa, () => mapa.setView(...visaoInicial));
  }

  function modo() {
    return form.querySelector('input[name="modo"]:checked').value;
  }

  function atualizarBotao() {
    consultar.disabled = Boolean(pedidoDados) || !veiculo.value ||
      (modo() === 'viagem' && (!viagem.value || Boolean(pedidoViagens)));
  }

  function limparResultado() {
    if (pedidoDados) {
      pedidoDados.abort();
      pedidoDados = null;
    }
    camada.clearLayers();
    total.textContent = primeiro.textContent = ultimo.textContent = '—';
    mostrarAlerta('');
    status.textContent = 'Selecione os filtros e consulte.';
    atualizarBotao();
  }

  async function buscarJson(url, parametros, signal) {
    const destino = new URL(url, window.location.origin);
    destino.search = new URLSearchParams(parametros).toString();
    const resposta = await fetch(destino, {
      signal, cache: 'no-store', credentials: 'same-origin',
      headers: { Accept: 'application/json' },
    });
    let dados;
    try {
      dados = await resposta.json();
    } catch (_) {
      throw new Error(resposta.redirected
        ? 'Sessão expirada. Entre novamente no sistema.'
        : 'O servidor retornou uma resposta inesperada.');
    }
    if (!resposta.ok) throw new Error(dados.erro || 'Não foi possível concluir a consulta.');
    return dados;
  }

  function limparViagens() {
    if (pedidoViagens) pedidoViagens.abort();
    pedidoViagens = null;
    proximaPagina = null;
    viagem.replaceChildren(new Option('Selecione uma viagem', ''));
    viagensStatus.textContent = '';
    maisViagens.hidden = true;
    maisViagens.disabled = false;
  }

  async function carregarViagens(pagina = 1) {
    if (pedidoViagens) pedidoViagens.abort();
    const pedido = new AbortController();
    pedidoViagens = pedido;
    const veiculoId = veiculo.value;
    viagensStatus.textContent = 'Carregando viagens…';
    maisViagens.disabled = true;
    atualizarBotao();
    try {
      const dados = await buscarJson(raiz.dataset.viagensUrl, {
        veiculo_id: veiculoId, page: pagina,
      }, pedido.signal);
      if (pedidoViagens !== pedido || veiculoId !== veiculo.value) return;
      if (!Array.isArray(dados.viagens)) throw new Error('Lista de viagens inválida.');
      for (const item of dados.viagens) {
        const horario = formatarHora(item.partida);
        const sufixo = item.consultavel ? '' : ' · sem intervalo real';
        const opcao = new Option(
          item.rota + ' · ' + horario + ' · ' + item.status + sufixo, String(item.id),
        );
        opcao.disabled = !item.consultavel;
        viagem.add(opcao);
      }
      proximaPagina = dados.proxima_pagina;
      maisViagens.hidden = !proximaPagina;
      viagensStatus.textContent = viagem.options.length === 1
        ? 'Nenhuma viagem realizada para este veículo.'
        : Array.from(viagem.options).slice(1).every(opcao => opcao.disabled)
          ? 'As viagens listadas não possuem início e término reais utilizáveis.'
          : 'Viagens sem intervalo real aparecem desabilitadas.';
    } catch (erro) {
      if (erro.name !== 'AbortError' && pedidoViagens === pedido) {
        viagensStatus.textContent = erro.message;
        // Uma nova tentativa pode reutilizar a página que falhou.
        proximaPagina = pagina;
        maisViagens.hidden = false;
      }
    } finally {
      if (pedidoViagens === pedido) {
        pedidoViagens = null;
        maisViagens.disabled = false;
        atualizarBotao();
      }
    }
  }

  function atualizarModo() {
    const porViagem = modo() === 'viagem';
    periodoBloco.hidden = porViagem;
    viagemBloco.hidden = !porViagem;
    inicio.disabled = fim.disabled = porViagem;
    inicio.required = fim.required = !porViagem;
    viagem.disabled = !porViagem;
    viagem.required = porViagem;
    limparViagens();
    limparResultado();
    if (porViagem && veiculo.value) carregarViagens();
  }

  function popupPonto(ponto, titulo = 'Posição registrada') {
    const caixa = document.createElement('div');
    const cabecalho = document.createElement('strong');
    cabecalho.textContent = titulo;
    caixa.appendChild(cabecalho);
    const hora = document.createElement('p');
    hora.textContent = formatarHora(ponto.horario);
    caixa.appendChild(hora);
    const velocidade = document.createElement('p');
    velocidade.textContent = typeof ponto.velocidade_kmh === 'number'
      ? 'Velocidade: ' + ponto.velocidade_kmh.toLocaleString('pt-BR') + ' km/h'
      : 'Velocidade não informada';
    caixa.appendChild(velocidade);
    return caixa;
  }

  function marcador(ponto, cor, titulo, raio = 8) {
    return L.circleMarker([ponto.latitude, ponto.longitude], {
      color: '#fff', fillColor: cor, fillOpacity: 1, weight: 2, radius: raio,
    }).bindPopup(popupPonto(ponto, titulo)).addTo(camada);
  }

  function mostrarDados(dados) {
    if (!Array.isArray(dados.segmentos) || !dados.resumo ||
        !Array.isArray(dados.intervalos_sem_vinculo) ||
        !Array.isArray(dados.intervalos_confirmados)) {
      throw new Error('O servidor retornou um histórico inválido.');
    }
    camada.clearLayers();
    const segmentos = dados.segmentos.filter(segmento => Array.isArray(segmento) && segmento.length);
    const pontos = segmentos.flat();
    total.textContent = Number(dados.resumo.total_posicoes).toLocaleString('pt-BR');
    primeiro.textContent = formatarHora(dados.resumo.primeira_posicao);
    ultimo.textContent = formatarHora(dados.resumo.ultima_posicao);

    const avisos = [];
    if (!dados.intervalos_confirmados.length) {
      avisos.push('Não existe vínculo GPS confirmado para o veículo neste período. Não é possível atribuir posições ao veículo.');
    } else if (dados.intervalos_sem_vinculo.length) {
      const lacunas = dados.intervalos_sem_vinculo.slice(0, 3).map(intervalo =>
        formatarHora(intervalo.inicio) + ' — ' + formatarHora(intervalo.fim));
      const extras = dados.intervalos_sem_vinculo.length - lacunas.length;
      avisos.push('Sem vínculo GPS confirmado em: ' + lacunas.join('; ') +
        (extras > 0 ? '; e mais ' + extras + ' intervalo(s).' : '.') +
        ' O mapa mostra somente os intervalos comprovados.');
    }
    if (dados.resumo.descartadas) {
      avisos.push(dados.resumo.descartadas.toLocaleString('pt-BR') + ' posição(ões) GPS inválida(s) foram descartadas.');
    }

    if (!pontos.length) {
      status.textContent = dados.intervalos_confirmados.length
        ? 'Nenhuma posição válida registrada nos intervalos confirmados.'
        : 'Sem cobertura de associação GPS.';
      mostrarAlerta(avisos.join(' '));
      return;
    }

    const limites = L.latLngBounds([]);
    for (const segmento of segmentos) {
      const coordenadas = segmento.map(p => [p.latitude, p.longitude]);
      coordenadas.forEach(p => limites.extend(p));
      if (segmento.length === 1) {
        marcador(segmento[0], '#465fff', 'Registro isolado', 5);
        continue;
      }
      L.polyline(coordenadas, { color: '#465fff', weight: 4, opacity: .9 }).addTo(camada)
        .on('click', evento => {
          let proximo = segmento[0];
          let menor = Infinity;
          for (const ponto of segmento) {
            const distancia = mapa.distance(evento.latlng, [ponto.latitude, ponto.longitude]);
            if (distancia < menor) { menor = distancia; proximo = ponto; }
          }
          L.popup().setLatLng([proximo.latitude, proximo.longitude])
            .setContent(popupPonto(proximo)).openOn(mapa);
        });
    }

    if (pontos.length === 1) {
      marcador(pontos[0], '#465fff', 'Único registro');
      mapa.setView([pontos[0].latitude, pontos[0].longitude], 15);
    } else {
      const a = pontos[0];
      const b = pontos[pontos.length - 1];
      if (a.latitude === b.latitude && a.longitude === b.longitude) {
        // Um veículo pode começar e terminar no mesmo ponto (trajeto circular).
        const caixa = document.createElement('div');
        caixa.append(popupPonto(a, 'Primeiro registro'), popupPonto(b, 'Último registro'));
        L.circleMarker([a.latitude, a.longitude], {
          color: '#12b76a', fillColor: '#d92d20', fillOpacity: 1, weight: 3, radius: 8,
        }).bindPopup(caixa).addTo(camada);
      } else {
        marcador(a, '#12b76a', 'Primeiro registro');
        marcador(b, '#d92d20', 'Último registro');
      }
      mapa.fitBounds(limites.pad(.15), { maxZoom: 16, animate: false });
    }
    visaoInicial = [mapa.getCenter(), mapa.getZoom()];
    status.textContent = dados.viagem
      ? dados.viagem.rota + ' · ' + dados.viagem.status + ' · ' + formatarHora(dados.periodo.inicio) + ' — ' + formatarHora(dados.periodo.fim)
      : dados.veiculo.placa + ' · ' + formatarHora(dados.periodo.inicio) + ' — ' + formatarHora(dados.periodo.fim);
    mostrarAlerta(avisos.join(' '));
  }

  form.addEventListener('submit', async evento => {
    evento.preventDefault();
    if (consultar.disabled || !form.reportValidity()) return;
    limparResultado();
    const pedido = new AbortController();
    pedidoDados = pedido;
    atualizarBotao();
    status.textContent = 'Consultando histórico no Traccar…';
    try {
      const dados = await buscarJson(raiz.dataset.dadosUrl, new FormData(form), pedido.signal);
      if (pedidoDados === pedido) mostrarDados(dados);
    } catch (erro) {
      if (erro.name !== 'AbortError' && pedidoDados === pedido) {
        camada.clearLayers();
        total.textContent = primeiro.textContent = ultimo.textContent = '—';
        mostrarAlerta(erro.message, 'erro');
        status.textContent = 'Falha na consulta.';
      }
    } finally {
      if (pedidoDados === pedido) {
        pedidoDados = null;
        atualizarBotao();
      }
    }
  });

  form.querySelectorAll('input[name="modo"]').forEach(item => item.addEventListener('change', atualizarModo));
  veiculo.addEventListener('change', atualizarModo);
  [inicio, fim, viagem].forEach(item => item.addEventListener('change', limparResultado));
  maisViagens.addEventListener('click', () => { if (proximaPagina) carregarViagens(proximaPagina); });
  atualizarModo();
})();
