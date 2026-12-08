function configurarBuscaEndereco(raiz, aoSelecionar) {
  const entrada = raiz.querySelector('input');
  const lista = raiz.querySelector('[role="listbox"]');
  const status = raiz.querySelector('[data-status-busca]');
  let resultados = [];
  let indiceAtivo = -1;
  let selecionado;
  let controle;
  let temporizador;

  function fecharLista() {
    lista.hidden = true;
    entrada.setAttribute('aria-expanded', 'false');
    entrada.removeAttribute('aria-activedescendant');
    indiceAtivo = -1;
  }

  function pararBusca() {
    window.clearTimeout(temporizador);
    controle?.abort();
    fecharLista();
    if (status.textContent === 'Buscando endereços…') status.textContent = '';
  }

  function definir(endereco) {
    pararBusca();
    selecionado = endereco || null;
    entrada.value = selecionado?.titulo || '';
    status.textContent = '';
  }

  function selecionar(indice) {
    const endereco = resultados[indice];
    if (!endereco) return;
    definir(endereco);
    aoSelecionar(endereco);
  }

  function mudarAtivo(indice) {
    indiceAtivo = indice;
    for (const [posicao, item] of Array.from(lista.children).entries()) {
      item.setAttribute('aria-selected', String(posicao === indice));
    }
    const ativo = lista.children[indice];
    entrada.setAttribute('aria-activedescendant', ativo.id);
    ativo.scrollIntoView({ block: 'nearest' });
  }

  function mostrar(enderecos) {
    resultados = enderecos;
    lista.replaceChildren(...enderecos.map((endereco, indice) => {
      const item = document.createElement('li');
      item.id = lista.id + '-' + indice;
      item.dataset.indice = indice;
      item.setAttribute('role', 'option');
      item.setAttribute('aria-selected', 'false');
      const titulo = document.createElement('strong');
      titulo.textContent = endereco.titulo;
      const resumo = document.createElement('span');
      resumo.className = 'text-xs text-gray-600';
      const rua = [endereco.logradouro, endereco.numero].filter(Boolean).join(', ');
      resumo.textContent = [rua, endereco.bairro, endereco.cidade, endereco.uf, endereco.cep].filter(Boolean).join(' · ');
      item.append(titulo, resumo);
      return item;
    }));
    lista.hidden = enderecos.length === 0;
    entrada.setAttribute('aria-expanded', String(!lista.hidden));
    status.textContent = enderecos.length
      ? enderecos.length + ' endereço(s) encontrado(s).'
      : 'Nenhum endereço encontrado.';
  }

  entrada.addEventListener('input', () => {
    pararBusca();
    if (selecionado) {
      selecionado = null;
      aoSelecionar(null);
    }
    const termo = entrada.value.trim();
    if (termo.length < 2) {
      status.textContent = termo ? 'Digite pelo menos dois caracteres.' : '';
      return;
    }
    controle = new AbortController();
    const { signal } = controle;
    status.textContent = 'Buscando endereços…';
    temporizador = window.setTimeout(async () => {
      const url = new URL(raiz.dataset.url, window.location.href);
      url.searchParams.set('q', termo);
      try {
        const resposta = await fetch(url, { signal });
        if (!resposta.ok) throw new Error('Busca indisponível');
        const dados = await resposta.json();
        if (!signal.aborted) mostrar(dados.enderecos);
      } catch {
        if (!signal.aborted) status.textContent = 'Não foi possível consultar os endereços.';
      }
    }, 300);
  });

  entrada.addEventListener('keydown', (evento) => {
    if (lista.hidden) return;
    if (evento.key === 'ArrowDown' || evento.key === 'ArrowUp') {
      evento.preventDefault();
      const direcao = evento.key === 'ArrowDown' ? 1 : -1;
      const inicio = indiceAtivo < 0 && direcao < 0 ? 0 : indiceAtivo;
      mudarAtivo((inicio + direcao + resultados.length) % resultados.length);
    } else if (evento.key === 'Enter') {
      evento.preventDefault();
      selecionar(Math.max(0, indiceAtivo));
    } else if (evento.key === 'Escape') {
      evento.preventDefault();
      fecharLista();
    }
  });

  entrada.addEventListener('blur', pararBusca);
  lista.addEventListener('mousedown', (evento) => evento.preventDefault());
  lista.addEventListener('click', (evento) => {
    const item = evento.target.closest('[data-indice]');
    if (item) selecionar(Number(item.dataset.indice));
  });

  return { definir, pararBusca, focar: () => entrada.focus() };
}
