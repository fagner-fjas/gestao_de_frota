document.addEventListener('DOMContentLoaded', () => {
  const secao = document.querySelector('[data-pacotes]');
  const painel = document.getElementById('painel-pacote');
  if (!secao || !painel) return;
  const formulario = painel.querySelector('[data-pacote-dialog-form]');
  const container = secao.querySelector('[data-pacotes-campos]');
  const lista = secao.querySelector('[data-pacotes-lista]');
  const total = secao.querySelector('[name="pacotes-TOTAL_FORMS"]');
  const template = secao.querySelector('[data-pacote-template]');
  const adicionar = secao.querySelector('[data-novo-pacote]');
  const titulo = painel.querySelector('#titulo-painel-pacote');
  const confirmar = painel.querySelector('[data-confirmar-pacote]');
  const erro = painel.querySelector('[data-pacote-erro]');
  const campos = Array.from(painel.querySelectorAll('[data-campo-pacote]'));
  const permissao = {
    add: secao.dataset.podeAdicionar === 'true',
    edit: secao.dataset.podeEditar === 'true',
    remove: secao.dataset.podeRemover === 'true',
  };
  let editando = null;
  let focoAnterior = null;
  const campo = (linha, nome) => linha.querySelector('[name$="-' + nome + '"]');
  const excluido = linha => Boolean(campo(linha, 'DELETE')?.checked);
  const salvo = linha => Boolean(campo(linha, 'id')?.value);
  const linhas = () => Array.from(container.querySelectorAll('[data-pacote-campos]'));
  const ativas = () => linhas().filter(linha => !excluido(linha));
  const podeEditar = linha => (!salvo(linha) ? permissao.add : permissao.edit)
    && linha.dataset.status === 'PENDENTE';
  const podeRemover = linha => (!salvo(linha) ? permissao.add : permissao.remove)
    && linha.dataset.status === 'PENDENTE';

  function elemento(tag, classes, texto) {
    const el = document.createElement(tag);
    el.className = classes;
    if (texto !== undefined) el.textContent = texto;
    return el;
  }
  function botao(rotulo, callback) {
    const el = elemento('button', 'botao-secundario', rotulo);
    el.type = 'button';
    el.addEventListener('click', callback);
    return el;
  }
  function renderizar(focoIndice = null) {
    lista.replaceChildren();
    const visiveis = ativas();
    secao.querySelector('[data-contador-pacotes]').textContent = String(visiveis.length);
    secao.querySelector('[data-pacotes-vazio]').hidden = visiveis.length !== 0;
    if (adicionar) adicionar.disabled = visiveis.length >= 100 || Number(total.value) >= 200;
    visiveis.forEach((linha, indice) => {
      const item = elemento('div', 'flex flex-wrap items-center justify-between gap-3 rounded-lg border border-gray-200 p-3');
      const info = elemento('div', 'min-w-0 flex-1 break-words');
      info.append(elemento('p', 'text-sm font-medium text-gray-800', campo(linha, 'descricao').value || 'Pacote sem descrição'));
      info.append(elemento('p', 'text-xs text-gray-500',
        [campo(linha, 'destinatario').value, campo(linha, 'endereco_entrega').value].filter(Boolean).join(' · ')));
      if (linha.dataset.status !== 'PENDENTE') {
        info.append(elemento('p', 'mt-1 text-xs text-gray-500', linha.dataset.statusRotulo));
      }
      item.append(info);
      const acoes = elemento('div', 'flex flex-wrap items-center gap-2');
      if (podeEditar(linha)) acoes.append(botao('Editar', () => abrir(linha)));
      if (podeRemover(linha)) acoes.append(botao('Remover', () => {
        campo(linha, 'DELETE').checked = true;
        renderizar(indice);
      }));
      item.append(acoes);
      lista.append(item);
    });
    if (focoIndice !== null) {
      (lista.children[Math.min(focoIndice, lista.children.length - 1)]?.querySelector('button') || adicionar)?.focus();
    }
  }

  function abrir(linha = null) {
    if (linha ? !podeEditar(linha) : !permissao.add || ativas().length >= 100 || Number(total.value) >= 200) return;
    focoAnterior = document.activeElement;
    editando = linha;
    erro.hidden = true;
    titulo.textContent = linha ? 'Editar pacote' : 'Adicionar pacote à viagem';
    confirmar.textContent = linha ? 'Salvar alterações' : 'Adicionar pacote';
    campos.forEach(input => {
      input.value = linha ? campo(linha, input.dataset.campoPacote).value : '';
      input.setCustomValidity('');
    });
    painel.showModal();
    campos[0].focus();
  }
  function novaLinha() {
    const indice = Number(total.value);
    const fragmento = template.content.cloneNode(true);
    fragmento.querySelectorAll('[name],[id]').forEach(el => {
      for (const attr of ['name', 'id']) {
        if (el.hasAttribute(attr)) el.setAttribute(attr, el.getAttribute(attr).replaceAll('__prefix__', indice));
      }
    });
    const linha = fragmento.querySelector('[data-pacote-campos]');
    container.append(fragmento);
    total.value = indice + 1;
    return linha;
  }

  adicionar?.addEventListener('click', () => abrir());
  painel.querySelectorAll('[data-fechar-pacote]').forEach(botao => botao.addEventListener('click', () => painel.close()));
  painel.addEventListener('click', event => {
    if (event.target === painel) {
      const r = painel.getBoundingClientRect();
      if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) painel.close();
    }
  });
  painel.addEventListener('close', () => {
    if (focoAnterior?.isConnected) focoAnterior.focus();
    else (lista.querySelector('button') || adicionar)?.focus();
    editando = null;
  });
  campos.forEach(input => input.addEventListener('input', () => input.setCustomValidity('')));
  formulario.addEventListener('submit', event => {
    event.preventDefault();
    for (const input of campos) {
      input.setCustomValidity(input.required && !input.value.trim() ? 'Preencha este campo.' : '');
    }
    if (!formulario.reportValidity()) return;
    if (!editando && (!permissao.add || ativas().length >= 100 || Number(total.value) >= 200)) {
      erro.textContent = 'Limite de pacotes atingido. Salve a viagem antes de continuar.';
      erro.hidden = false;
      return;
    }
    const linha = editando || novaLinha();
    campos.forEach(input => {
      campo(linha, input.dataset.campoPacote).value = input.value.trim();
    });
    painel.close();
    renderizar();
  });
  renderizar();
});
