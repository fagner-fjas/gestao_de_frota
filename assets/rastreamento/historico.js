(() => {
  'use strict';
  const raiz = document.getElementById('historico-gps');
  if (!raiz) return;
  const el = nome => document.getElementById('historico-' + nome);
  const form = el('form'), veiculo = el('veiculo'), inicio = el('inicio'), fim = el('fim');
  const viagem = el('viagem'), consultar = el('consultar'), status = el('status');
  const alerta = el('alerta'), listaViagens = el('lista-viagens'), listaTrechos = el('lista-trechos');
  const maisViagens = el('mais-viagens'), maisTrechos = el('mais-trechos');
  const pontosCheck = el('pontos'), pontosStatus = el('pontos-status'), enquadrar = el('enquadrar');
  const LIMITE_PONTOS_VISUAIS = 3000;
  const PAGINA_TRECHOS = 80;
  let pedidoViagens = null, pedidoDados = null, proximaPagina = null;
  let dadosAtuais = null, segmentos = [], selecao = null, trechosExibidos = 0;
  let limitesAtuais = null;
  const viagensListadas = new Set();
  const formatoHora = new Intl.DateTimeFormat('pt-BR', {
    timeZone: 'America/Fortaleza', dateStyle: 'short', timeStyle: 'medium',
  });
  const inteiro = new Intl.NumberFormat('pt-BR');
  const decimal = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 1 });

  function formatarHora(valor) {
    if (!valor) return '—';
    const data = new Date(valor);
    return Number.isNaN(data.getTime()) ? '—' : formatoHora.format(data);
  }

  function duracao(a, b) {
    if (!a || !b) return '—';
    const segundos = Math.floor((new Date(b) - new Date(a)) / 1000);
    if (!Number.isFinite(segundos) || segundos < 0) return '—';
    const dias = Math.floor(segundos / 86400);
    const horas = Math.floor(segundos % 86400 / 3600);
    const minutos = Math.floor(segundos % 3600 / 60);
    return [dias ? dias + 'd' : '', horas ? horas + 'h' : '',
      minutos ? minutos + 'min' : '', segundos % 60 + 's'].filter(Boolean).join(' ');
  }

  function mostrarAlerta(mensagem, tipo = 'aviso') {
    alerta.textContent = mensagem;
    alerta.dataset.tipo = tipo;
    alerta.hidden = !mensagem;
  }

  if (!window.L) {
    mostrarAlerta('Não foi possível carregar o Leaflet. Verifique a conexão.', 'erro');
    consultar.disabled = true;
    status.textContent = 'Mapa indisponível.';
    return;
  }

  const mapa = L.map('historico-mapa', { preferCanvas: true, zoomControl: false }).setView([-7.67, -36.88], 9);
  L.control.zoom({ position: 'bottomright' }).addTo(mapa);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19, referrerPolicy: 'strict-origin-when-cross-origin',
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  }).addTo(mapa);
  const camada = L.layerGroup().addTo(mapa);
  const camadaPontos = L.layerGroup().addTo(mapa);
  const camadaExtremos = L.layerGroup().addTo(mapa);

  function enquadrarMapa() {
    mapa.invalidateSize({ pan: false });
    if (!limitesAtuais || !limitesAtuais.isValid()) return;
    const mapaRect = el('mapa').getBoundingClientRect();
    const sobreposto = painel => {
      const r = painel.getBoundingClientRect();
      return !painel.hidden && r.top < mapaRect.bottom && r.bottom > mapaRect.top
        && r.left < mapaRect.right && r.right > mapaRect.left;
    };
    const esquerda = el('painel-filtros'), direita = el('painel-detalhes');
    const margemEsquerda = sobreposto(esquerda) ? esquerda.offsetWidth + 32 : 20;
    const margemDireita = sobreposto(direita) ? direita.offsetWidth + 32 : 20;
    mapa.fitBounds(limitesAtuais, {
      paddingTopLeft: [margemEsquerda, 55],
      paddingBottomRight: [margemDireita, 65],
      maxZoom: 16, animate: false,
    });
  }

  function painel(nome, aberto, moverFoco = false) {
    const p = el('painel-' + nome), abrir = el('abrir-' + nome), fechar = el('fechar-' + nome);
    p.hidden = !aberto;
    abrir.hidden = aberto || (nome === 'detalhes' && !dadosAtuais);
    abrir.setAttribute('aria-expanded', String(aberto));
    if (moverFoco) {
      const alvo = aberto ? fechar : abrir;
      alvo.focus({ preventScroll: true });
      if (raiz.clientWidth <= 880) alvo.scrollIntoView({ block: 'nearest' });
    }
    requestAnimationFrame(enquadrarMapa);
  }

  for (const nome of ['filtros', 'detalhes']) {
    el('abrir-' + nome).addEventListener('click', () => painel(nome, true, true));
    el('fechar-' + nome).addEventListener('click', () => painel(nome, false, true));
  }
  enquadrar.addEventListener('click', enquadrarMapa);
  if (typeof ResizeObserver === 'function') {
    new ResizeObserver(() => requestAnimationFrame(enquadrarMapa)).observe(el('mapa'));
  }

  function modo() {
    return form.querySelector('input[name="modo"]:checked').value;
  }

  function atualizarBotao() {
    consultar.disabled = Boolean(pedidoDados) || !veiculo.value ||
      (modo() === 'viagem' && !viagem.value);
    consultar.textContent = pedidoDados ? 'Consultando…' : 'Consultar histórico';
    form.setAttribute('aria-busy', String(Boolean(pedidoDados)));
  }

  function limparResultado() {
    if (pedidoDados) pedidoDados.abort();
    pedidoDados = null;
    dadosAtuais = null;
    segmentos = [];
    selecao = null;
    limitesAtuais = null;
    trechosExibidos = 0;
    camada.clearLayers();
    camadaPontos.clearLayers();
    camadaExtremos.clearLayers();
    mapa.closePopup();
    el('trechos-bloco').hidden = true;
    listaTrechos.replaceChildren();
    el('trechos-contagem').textContent = '';
    pontosCheck.checked = false;
    pontosCheck.disabled = true;
    pontosStatus.hidden = true;
    enquadrar.disabled = true;
    painel('detalhes', false);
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

  function criarItem(titulo, descricao) {
    const botao = document.createElement('button');
    botao.type = 'button';
    botao.className = 'historico-item';
    botao.setAttribute('aria-pressed', 'false');
    const forte = document.createElement('strong'), pequeno = document.createElement('small');
    forte.textContent = titulo;
    pequeno.textContent = descricao;
    botao.append(forte, pequeno);
    return botao;
  }

  function limparViagens() {
    if (pedidoViagens) pedidoViagens.abort();
    pedidoViagens = null;
    proximaPagina = null;
    viagem.value = '';
    viagensListadas.clear();
    listaViagens.replaceChildren();
    el('viagens-contagem').textContent = '';
    el('viagens-status').textContent = 'Selecione um veículo.';
    maisViagens.hidden = true;
    maisViagens.disabled = false;
  }

  function selecionarViagem(id) {
    viagem.value = String(id);
    for (const botao of listaViagens.querySelectorAll('button')) {
      botao.setAttribute('aria-pressed', String(botao.dataset.viagem === viagem.value));
    }
    atualizarBotao();
    consultarDados();
  }

  async function carregarViagens(pagina = 1) {
    if (pedidoViagens) pedidoViagens.abort();
    const pedido = new AbortController();
    pedidoViagens = pedido;
    const veiculoId = veiculo.value;
    el('viagens-status').textContent = 'Carregando viagens…';
    maisViagens.disabled = true;
    try {
      const dados = await buscarJson(raiz.dataset.viagensUrl, {
        veiculo_id: veiculoId, page: pagina,
      }, pedido.signal);
      if (pedidoViagens !== pedido || veiculoId !== veiculo.value) return;
      if (!Array.isArray(dados.viagens)) throw new Error('Lista de viagens inválida.');
      for (const item of dados.viagens) {
        const id = String(item.id);
        if (viagensListadas.has(id)) continue;
        viagensListadas.add(id);
        const descricao = formatarHora(item.partida) + ' · ' + item.status +
          (item.partida_real ? '' : ' · horário previsto') +
          (item.consultavel ? '' : ' · sem intervalo real');
        const botao = criarItem(item.rota, descricao);
        botao.dataset.viagem = id;
        botao.disabled = !item.consultavel;
        botao.addEventListener('click', () => selecionarViagem(id));
        listaViagens.appendChild(botao);
      }
      proximaPagina = dados.proxima_pagina;
      maisViagens.hidden = !proximaPagina;
      maisViagens.textContent = 'Carregar viagens anteriores';
      el('viagens-contagem').textContent = inteiro.format(viagensListadas.size) + (proximaPagina ? '+' : '');
      el('viagens-status').textContent = !viagensListadas.size
        ? 'Nenhuma viagem realizada para este veículo.'
        : listaViagens.querySelector('button:not(:disabled)')
          ? 'Selecione uma viagem para consultar.'
          : 'As viagens listadas não possuem intervalo real utilizável.';
    } catch (erro) {
      if (erro.name !== 'AbortError' && pedidoViagens === pedido) {
        el('viagens-status').textContent = erro.message;
        proximaPagina = pagina;
        maisViagens.hidden = false;
        maisViagens.textContent = 'Tentar novamente';
      }
    } finally {
      if (pedidoViagens === pedido) {
        pedidoViagens = null;
        maisViagens.disabled = false;
      }
    }
  }

  function atualizarModo() {
    const porViagem = modo() === 'viagem';
    el('periodo').hidden = porViagem;
    el('viagem-bloco').hidden = !porViagem;
    inicio.disabled = fim.disabled = porViagem;
    inicio.required = fim.required = !porViagem;
    viagem.disabled = !porViagem;
    limparViagens();
    limparResultado();
    if (porViagem && veiculo.value) carregarViagens();
  }

  function popupPonto(ponto, titulo = 'Posição registrada') {
    const caixa = document.createElement('div');
    const cabecalho = document.createElement('strong');
    cabecalho.textContent = titulo;
    caixa.appendChild(cabecalho);
    for (const texto of [
      formatarHora(ponto.horario),
      Number.isFinite(ponto.velocidade_kmh)
        ? 'Velocidade: ' + decimal.format(ponto.velocidade_kmh) + ' km/h'
        : 'Velocidade não informada',
      'GPS: ' + ponto.latitude.toFixed(5) + ', ' + ponto.longitude.toFixed(5),
    ]) {
      const p = document.createElement('p');
      p.textContent = texto;
      caixa.appendChild(p);
    }
    return caixa;
  }

  function marcador(ponto, cor, titulo, destino, raio = 7) {
    return L.circleMarker([ponto.latitude, ponto.longitude], {
      color: '#fff', fillColor: cor, fillOpacity: 1, weight: 2, radius: raio,
    }).bindPopup(popupPonto(ponto, titulo)).addTo(destino);
  }

  function segmentosVisiveis() {
    return selecao === null ? segmentos : [segmentos[selecao]];
  }

  function atualizarPontos() {
    camadaPontos.clearLayers();
    const visiveis = segmentosVisiveis();
    const pontos = visiveis.flat();
    const avisos = [];
    if (visiveis.filter(trecho => trecho.length === 1).length > LIMITE_PONTOS_VISUAIS) {
      avisos.push('Há muitos registros isolados para desenhar todos de uma vez. Selecione um trecho para visualizá-lo.');
    }
    pontosCheck.disabled = !pontos.length;
    if (pontosCheck.checked && pontos.length > LIMITE_PONTOS_VISUAIS) {
      pontosCheck.checked = false;
      avisos.push('Há mais de ' + inteiro.format(LIMITE_PONTOS_VISUAIS) +
        ' posições no recorte. Selecione um trecho menor para exibir todos os pontos individuais.');
    }
    pontosStatus.textContent = avisos.join(' ');
    pontosStatus.hidden = !avisos.length;
    if (!pontosCheck.checked || !pontos.length) return;
    for (const ponto of pontos) marcador(ponto, '#465fff', 'Posição registrada', camadaPontos, 4);
    camadaExtremos.eachLayer(camada => camada.bringToFront());
  }

  function detalheOpcional(bloco, campo, valor) {
    el(bloco).hidden = !valor;
    el(campo).textContent = valor || '—';
  }

  function atualizarDetalhes(pontos) {
    const { veiculo: v, viagem: vi, periodo } = dadosAtuais;
    el('detalhes-titulo').textContent = selecao === null ? 'Detalhes do histórico' : 'Detalhes do trecho ' + (selecao + 1);
    el('detalhe-veiculo').textContent = [v.placa, v.nome || v.modelo].filter(Boolean).join(' — ');
    detalheOpcional('detalhe-viagem', 'detalhe-rota', vi ? vi.rota + ' · ' + vi.status : '');
    detalheOpcional('detalhe-motorista-bloco', 'detalhe-motorista', vi?.motorista);
    detalheOpcional('detalhe-origem-bloco', 'detalhe-origem', vi?.origem_planejada);
    detalheOpcional('detalhe-destino-bloco', 'detalhe-destino', vi?.destino_planejado);
    detalheOpcional('detalhe-intervalo-viagem-bloco', 'detalhe-intervalo-viagem',
      vi ? formatarHora(periodo.inicio) + ' — ' + formatarHora(periodo.fim) : '');
    detalheOpcional('detalhe-duracao-viagem-bloco', 'detalhe-duracao-viagem',
      vi ? duracao(periodo.inicio, periodo.fim) : '');
    const a = pontos[0], b = pontos[pontos.length - 1];
    el('primeiro').textContent = formatarHora(a?.horario);
    el('ultimo').textContent = formatarHora(b?.horario);
    el('duracao-registros').textContent = duracao(a?.horario, b?.horario);
    el('total').textContent = inteiro.format(pontos.length);
    let maxima = null;
    for (const p of pontos) {
      if (Number.isFinite(p.velocidade_kmh)) maxima = maxima === null ? p.velocidade_kmh : Math.max(maxima, p.velocidade_kmh);
    }
    el('velocidade-maxima').textContent = maxima === null ? 'Não informada' : decimal.format(maxima) + ' km/h';
    el('detalhe-nota').textContent = 'O intervalo entre registros não representa tempo em movimento. Linhas não conectam lacunas ou registros GPS inválidos.';
  }

  function renderizarMapa() {
    camada.clearLayers();
    camadaPontos.clearLayers();
    camadaExtremos.clearLayers();
    mapa.closePopup();
    const visiveis = segmentosVisiveis();
    const pontos = visiveis.flat();
    limitesAtuais = L.latLngBounds([]);
    // Um único objeto vetorial para todos os trechos contínuos, com lacunas preservadas.
    const linhas = [];
    const isolados = [];
    for (const segmento of visiveis) {
      for (const ponto of segmento) limitesAtuais.extend([ponto.latitude, ponto.longitude]);
      if (segmento.length === 1) isolados.push(segmento[0]);
      else linhas.push(segmento.map(p => [p.latitude, p.longitude]));
    }
    if (linhas.length) {
      L.polyline(linhas, { color: '#465fff', weight: selecao === null ? 4 : 5, opacity: .9 }).addTo(camada)
        .on('click', evento => {
          // Mantém a consulta de pontos mesmo com a camada individual desligada.
          let proximo = null, menor = Infinity;
          for (const segmento of visiveis) {
            if (segmento.length < 2) continue;
            for (const ponto of segmento) {
              const distancia = mapa.distance(evento.latlng, [ponto.latitude, ponto.longitude]);
              if (distancia < menor) { menor = distancia; proximo = ponto; }
            }
          }
          if (proximo) L.popup().setLatLng([proximo.latitude, proximo.longitude])
            .setContent(popupPonto(proximo)).openOn(mapa);
        });
    }
    // Evita milhares de objetos Leaflet; a interface informa quando o recorte
    // precisa ser reduzido. Todos os registros continuam no resultado e na lista.
    if (isolados.length <= LIMITE_PONTOS_VISUAIS) {
      for (const ponto of isolados) marcador(ponto, '#465fff', 'Registro isolado', camada, 4);
    }
    if (pontos.length === 1) marcador(pontos[0], '#12b76a', 'Único registro', camadaExtremos);
    else if (pontos.length > 1) {
      const a = pontos[0], b = pontos[pontos.length - 1];
      if (a.latitude === b.latitude && a.longitude === b.longitude) {
        const caixa = document.createElement('div');
        caixa.append(popupPonto(a, 'Primeiro registro'), popupPonto(b, 'Último registro'));
        L.circleMarker([a.latitude, a.longitude], {
          color: '#12b76a', fillColor: '#d92d20', fillOpacity: 1, weight: 3, radius: 8,
        }).bindPopup(caixa).addTo(camadaExtremos);
      } else {
        marcador(a, '#12b76a', 'Primeiro registro', camadaExtremos);
        marcador(b, '#d92d20', 'Último registro', camadaExtremos);
      }
    }
    atualizarPontos();
    camadaExtremos.eachLayer(camada => camada.bringToFront());
    atualizarDetalhes(pontos);
    enquadrar.disabled = !pontos.length;
    if (pontos.length) requestAnimationFrame(enquadrarMapa);
  }

  function atualizarSelecao(indice) {
    if (indice !== null && !segmentos[indice]) return;
    selecao = indice;
    el('todos-trechos').setAttribute('aria-pressed', String(indice === null));
    for (const botao of listaTrechos.querySelectorAll('button')) {
      botao.setAttribute('aria-pressed', String(indice !== null && Number(botao.dataset.trecho) === indice));
    }
    // Em telas estreitas, a lista fica em fluxo; recolhê-la expõe o mapa.
    if (raiz.clientWidth <= 880) painel('filtros', false, true);
    renderizarMapa();
  }

  function mostrarMaisTrechos() {
    const ate = Math.min(trechosExibidos + PAGINA_TRECHOS, segmentos.length);
    const fragmento = document.createDocumentFragment();
    for (let i = trechosExibidos; i < ate; i++) {
      const trecho = segmentos[i];
      const botao = criarItem('Trecho ' + (i + 1),
        formatarHora(trecho[0].horario) + ' — ' + formatarHora(trecho[trecho.length - 1].horario) +
        ' · ' + inteiro.format(trecho.length) + ' posição(ões)');
      botao.dataset.trecho = String(i);
      botao.addEventListener('click', () => atualizarSelecao(i));
      fragmento.appendChild(botao);
    }
    listaTrechos.appendChild(fragmento);
    trechosExibidos = ate;
    maisTrechos.hidden = ate >= segmentos.length;
  }

  function mostrarDados(dados) {
    if (!Array.isArray(dados.segmentos) || !dados.resumo || !dados.veiculo || !dados.periodo ||
        !Array.isArray(dados.intervalos_sem_vinculo) || !Array.isArray(dados.intervalos_confirmados)) {
      throw new Error('O servidor retornou um histórico inválido.');
    }
    dadosAtuais = dados;
    segmentos = dados.segmentos.filter(s => Array.isArray(s) && s.length);
    selecao = null;
    const avisos = [];
    if (!dados.intervalos_confirmados.length) {
      avisos.push('Não existe vínculo GPS confirmado para o veículo neste período. Não é possível atribuir posições ao veículo.');
    } else if (dados.intervalos_sem_vinculo.length) {
      const lacunas = dados.intervalos_sem_vinculo.slice(0, 3).map(intervalo =>
        formatarHora(intervalo.inicio) + ' — ' + formatarHora(intervalo.fim));
      const extras = dados.intervalos_sem_vinculo.length - lacunas.length;
      avisos.push('Sem vínculo GPS confirmado em: ' + lacunas.join('; ') +
        (extras > 0 ? '; e mais ' + extras + ' intervalo(s).' : '.') +
        ' Somente os intervalos comprovados são exibidos.');
    }
    if (dados.resumo.descartadas) {
      avisos.push(inteiro.format(dados.resumo.descartadas) + ' posição(ões) GPS inválida(s) descartada(s).');
    }
    mostrarAlerta(avisos.join(' '));
    el('trechos-bloco').hidden = !segmentos.length;
    el('trechos-contagem').textContent = inteiro.format(segmentos.length);
    listaTrechos.replaceChildren();
    trechosExibidos = 0;
    mostrarMaisTrechos();
    el('todos-trechos').setAttribute('aria-pressed', 'true');
    painel('detalhes', true);
    if (segmentos.length && raiz.clientWidth <= 880) painel('filtros', false, true);
    renderizarMapa();
    status.textContent = !segmentos.length
      ? (dados.intervalos_confirmados.length
        ? 'Nenhuma posição válida registrada nos intervalos confirmados.'
        : 'Sem cobertura de associação GPS.')
      : (dados.viagem ? dados.viagem.rota : dados.veiculo.placa) + ' · ' +
        inteiro.format(segmentos.length) + ' trecho(s) · ' +
        inteiro.format(dados.resumo.total_posicoes) + ' posições válidas no resultado.';
  }

  async function consultarDados() {
    if (!veiculo.value || (modo() === 'viagem' && !viagem.value) || !form.reportValidity()) return;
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
        limparResultado();
        mostrarAlerta(erro.message, 'erro');
        status.textContent = 'Falha na consulta.';
      }
    } finally {
      if (pedidoDados === pedido) {
        pedidoDados = null;
        atualizarBotao();
      }
    }
  }

  form.addEventListener('submit', evento => {
    evento.preventDefault();
    if (!consultar.disabled) consultarDados();
  });
  form.querySelectorAll('input[name="modo"]').forEach(item => item.addEventListener('change', atualizarModo));
  veiculo.addEventListener('change', atualizarModo);
  [inicio, fim].forEach(item => item.addEventListener('change', limparResultado));
  maisViagens.addEventListener('click', () => { if (proximaPagina) carregarViagens(proximaPagina); });
  maisTrechos.addEventListener('click', mostrarMaisTrechos);
  el('todos-trechos').addEventListener('click', () => atualizarSelecao(null));
  pontosCheck.addEventListener('change', atualizarPontos);
  atualizarModo();
})();
