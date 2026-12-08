const editorPercurso = document.querySelector('[data-form-percurso]');
const listaPercurso = editorPercurso.querySelector('[data-lista-percurso]');
const modeloItem = editorPercurso.querySelector('[data-modelo-item]');
const entradaPercurso = editorPercurso.querySelector('input[name="percurso"]');
const botaoAdicionarPonto = editorPercurso.querySelector('[data-adicionar-ponto]');
const avisoPercurso = editorPercurso.querySelector('[data-percurso-aviso]');
const mapaPercurso = new MapaPercurso(
  editorPercurso.querySelector('[data-mapa-percurso]'),
  editorPercurso.querySelector('[data-status-percurso]'),
);
const roteamentoPercurso = new RoteamentoPercurso(
  editorPercurso,
  mapaPercurso,
  editorPercurso.closest('form').elements.csrfmiddlewaretoken.value,
  {
    distancia: editorPercurso.querySelector('input[name="distancia_km"]'),
    duracao: editorPercurso.querySelector('input[name="duracao_minutos"]'),
  },
);

const dialogoPonto = document.querySelector('[data-modal-ponto]');
const formularioPonto = dialogoPonto.querySelector('form');
const novoEndereco = dialogoPonto.querySelector('[data-novo-endereco-ponto]');
const camposNovoEndereco = novoEndereco.querySelector('fieldset');
const botaoNovoEndereco = dialogoPonto.querySelector('[data-trocar-por-novo-endereco]');
const erroPonto = dialogoPonto.querySelector('[data-erro-ponto]');
const enderecoCampos = Object.fromEntries(
  ['titulo', 'cep', 'logradouro', 'numero', 'bairro', 'cidade', 'uf', 'latitude', 'longitude']
    .map((campo) => [campo, formularioPonto.elements['ponto-' + campo]]),
);
const cancelarCep = configurarCep(novoEndereco);
const enderecos = new Map(
  JSON.parse(document.getElementById('enderecos-percurso').textContent).map((endereco) => [endereco.id, endereco]),
);
const buscaEndereco = configurarBuscaEndereco(
  dialogoPonto.querySelector('[data-busca-endereco]'), usarEnderecoCadastrado,
);

const elementoMapaPonto = dialogoPonto.querySelector('#mapa-ponto-percurso');
const botaoMapaPonto = dialogoPonto.querySelector('[data-abrir-mapa-ponto]');
const statusMapaPonto = dialogoPonto.querySelector('[data-status-mapa-ponto]');
let mapaPonto;
let marcadorPonto;
let indiceEditado;
let focoAnterior;
let enderecoSelecionado;
let pontos = [];

try {
  const valor = JSON.parse(entradaPercurso.value);
  if (Array.isArray(valor)) pontos = valor.filter((ponto) => ponto && typeof ponto === 'object');
} catch {
  // O Django exibe a mensagem quando o valor enviado é inválido.
}

function dadosEndereco(ponto) {
  return ponto.novo_endereco || enderecos.get(String(ponto.endereco_id));
}

function nomeExibido(ponto) {
  return dadosEndereco(ponto)?.titulo || 'Endereço indisponível';
}

function dadosMapa() {
  return pontos.map((ponto) => ({
    nome: nomeExibido(ponto), coordenadas: coordenadasPercurso(dadosEndereco(ponto)),
  }));
}

function renderizarPercurso() {
  const dados = dadosMapa();
  const tipos = { saida: 'Saída', intermediario: 'Intermediário', chegada: 'Chegada' };
  const itens = dados.map(({ nome, coordenadas }, indice) => {
    const item = modeloItem.content.firstElementChild.cloneNode(true);
    item.dataset.indice = indice;
    item.querySelector('[data-posicao]').textContent = (indice + 1) + ' · ' + tipos[tipoPontoPercurso(indice, dados.length)];
    item.querySelector('[data-nome]').textContent = nome;
    item.querySelector('[data-localizacao]').textContent = coordenadas ? '' : 'Sem localização marcada';
    const subir = item.querySelector('[data-acao="subir"]');
    const descer = item.querySelector('[data-acao="descer"]');
    subir.disabled = indice === 0;
    descer.disabled = indice === dados.length - 1;
    subir.setAttribute('aria-label', 'Mover ' + nome + ' para cima');
    descer.setAttribute('aria-label', 'Mover ' + nome + ' para baixo');
    return item;
  });
  listaPercurso.replaceChildren(...itens);
  entradaPercurso.value = JSON.stringify(pontos);
  mapaPercurso.atualizar(dados);
  roteamentoPercurso.atualizar(dados);
}

function redefinirMapaPonto() {
  marcadorPonto?.remove();
  mapaPonto?.remove();
  mapaPonto = null;
  marcadorPonto = null;
  elementoMapaPonto.hidden = true;
  statusMapaPonto.hidden = true;
  botaoMapaPonto.setAttribute('aria-expanded', 'false');
}

function abrirPonto(indice, botao) {
  indiceEditado = indice;
  focoAnterior = botao;
  const ponto = pontos[indice];
  formularioPonto.reset();
  cancelarCep();
  erroPonto.hidden = true;
  usarEnderecoCadastrado(enderecos.get(String(ponto?.endereco_id)));
  buscaEndereco.definir(enderecoSelecionado);
  for (const [campo, entrada] of Object.entries(enderecoCampos)) {
    entrada.value = ponto?.novo_endereco?.[campo] ?? '';
  }
  dialogoPonto.showModal();
  if (ponto?.novo_endereco) enderecoCampos.titulo.focus();
  else buscaEndereco.focar();
}

function usarEnderecoCadastrado(endereco) {
  cancelarCep();
  redefinirMapaPonto();
  erroPonto.hidden = true;
  enderecoSelecionado = endereco || null;
  if (endereco) enderecos.set(endereco.id, endereco);
  novoEndereco.hidden = Boolean(endereco);
  camposNovoEndereco.disabled = Boolean(endereco);
  botaoNovoEndereco.hidden = !endereco;
}

botaoNovoEndereco.addEventListener('click', () => {
  buscaEndereco.definir(null);
  usarEnderecoCadastrado(null);
  enderecoCampos.titulo.focus();
});

function atualizarMarcadorPonto(centralizar = false) {
  if (!mapaPonto) return;
  const coordenadas = coordenadasPercurso({
    latitude: enderecoCampos.latitude.value, longitude: enderecoCampos.longitude.value,
  });
  if (coordenadas) {
    if (marcadorPonto) marcadorPonto.setLngLat(coordenadas);
    else marcadorPonto = new window.maplibregl.Marker().setLngLat(coordenadas).addTo(mapaPonto);
    if (centralizar) mapaPonto.jumpTo({ center: coordenadas, zoom: 16 });
  } else {
    marcadorPonto?.remove();
    marcadorPonto = null;
  }
}

botaoMapaPonto.addEventListener('click', () => {
  if (mapaPonto) {
    redefinirMapaPonto();
    return;
  }

  statusMapaPonto.hidden = false;
  statusMapaPonto.textContent = 'Clique no mapa para marcar a localização.';
  elementoMapaPonto.hidden = false;
  try {
    const ponto = coordenadasPercurso({
      latitude: enderecoCampos.latitude.value, longitude: enderecoCampos.longitude.value,
    });
    const referencia = dadosMapa().filter((pontoRota) => pontoRota.coordenadas).at(-1)?.coordenadas;
    const centro = ponto || referencia || [-36.88, -7.67];
    const zoom = ponto ? 16 : referencia ? 13 : 10;
    mapaPonto = new window.maplibregl.Map({
      container: elementoMapaPonto,
      style: 'https://tiles.openfreemap.org/styles/liberty',
      center: centro,
      zoom,
    });
    mapaPonto.addControl(new window.maplibregl.NavigationControl({ showCompass: false }));
    adicionarBotaoVisaoMapa(mapaPonto, () => mapaPonto.jumpTo({ center: centro, zoom, bearing: 0, pitch: 0 }));
    mapaPonto.on('error', () => {
      statusMapaPonto.textContent = 'Falha ao carregar o mapa. Você pode informar as coordenadas.';
    });
    mapaPonto.on('click', ({ lngLat }) => {
      const { lat, lng } = lngLat.wrap();
      enderecoCampos.latitude.value = lat.toFixed(6);
      enderecoCampos.longitude.value = lng.toFixed(6);
      atualizarMarcadorPonto();
    });
    atualizarMarcadorPonto();
    botaoMapaPonto.setAttribute('aria-expanded', 'true');
  } catch {
    redefinirMapaPonto();
    statusMapaPonto.hidden = false;
    statusMapaPonto.textContent = 'Mapa indisponível. Você pode informar as coordenadas.';
  }
});

for (const campo of [enderecoCampos.latitude, enderecoCampos.longitude]) {
  campo.addEventListener('change', () => atualizarMarcadorPonto(true));
}

formularioPonto.addEventListener('submit', (evento) => {
  evento.preventDefault();
  const valores = Object.fromEntries(Object.entries(enderecoCampos).map(([campo, entrada]) => [campo, entrada.value.trim()]));
  const ponto = {};
  if (enderecoSelecionado) ponto.endereco_id = enderecoSelecionado.id;
  else {
    if (!valores.titulo) {
      erroPonto.textContent = 'Informe o título do endereço.';
      erroPonto.hidden = false;
      return;
    }
    if (Boolean(valores.latitude) !== Boolean(valores.longitude)
        || (valores.latitude && !coordenadasPercurso(valores))) {
      erroPonto.textContent = 'Informe latitude e longitude válidas.';
      erroPonto.hidden = false;
      return;
    }
    if (valores.cep && !/^[0-9]{5}-?[0-9]{3}$/.test(valores.cep)) {
      erroPonto.textContent = 'Informe um CEP com 8 dígitos.';
      erroPonto.hidden = false;
      return;
    }
    ponto.novo_endereco = valores;
  }

  pontos[indiceEditado] = ponto;
  renderizarPercurso();
  avisoPercurso.textContent = 'Ponto ' + (indiceEditado + 1) + ' atualizado.';
  focoAnterior = listaPercurso.children[indiceEditado].querySelector('[data-acao="editar"]');
  dialogoPonto.close();
});

dialogoPonto.querySelector('[data-cancelar-ponto]').addEventListener('click', () => dialogoPonto.close());
dialogoPonto.addEventListener('close', () => {
  buscaEndereco.pararBusca();
  cancelarCep();
  redefinirMapaPonto();
  focoAnterior?.focus();
});
botaoAdicionarPonto.addEventListener('click', () => abrirPonto(pontos.length, botaoAdicionarPonto));

listaPercurso.addEventListener('click', (evento) => {
  const botao = evento.target.closest('[data-acao]');
  if (!botao) return;
  const acao = botao.dataset.acao;
  const indice = Number(botao.closest('[data-indice]').dataset.indice);
  if (acao === 'editar') {
    abrirPonto(indice, botao);
    return;
  }

  let novaPosicao = indice;
  if (acao === 'remover') {
    pontos.splice(indice, 1);
    avisoPercurso.textContent = 'Ponto removido.';
  } else {
    novaPosicao = indice + (acao === 'subir' ? -1 : 1);
    if (novaPosicao < 0 || novaPosicao >= pontos.length) return;
    [pontos[indice], pontos[novaPosicao]] = [pontos[novaPosicao], pontos[indice]];
    avisoPercurso.textContent = 'Ponto movido para a posição ' + (novaPosicao + 1) + '.';
  }
  renderizarPercurso();
  const item = listaPercurso.children[Math.min(novaPosicao, pontos.length - 1)];
  const foco = item?.querySelector('[data-acao="' + acao + '"]:not(:disabled)')
    || item?.querySelector('[data-acao="editar"]') || botaoAdicionarPonto;
  foco.focus();
});

renderizarPercurso();
