/* Formsets inline: os campos reais do Django fazem parte do formulário
 * da viagem. Não há cópias dos valores, modal ou envio separado. */
document.addEventListener('DOMContentLoaded', () => {
  const secao = document.querySelector('[data-pacotes]');
  if (secao) {
    const lista = secao.querySelector('[data-lista-pacotes]');
    const total = secao.querySelector('[name="pacotes-TOTAL_FORMS"]');
    const iniciais = secao.querySelector('[name="pacotes-INITIAL_FORMS"]');
    const modelo = secao.querySelector('[data-novo-pacote]');
    const adicionar = secao.querySelector('[data-adicionar-pacote]');
    const status = secao.querySelector('[data-pacotes-status]');
    const registros = () => Array.from(lista.querySelectorAll('[data-pacote]'));
    const visiveis = () => registros().filter(pacote => !pacote.hidden);

    function atualizar() {
      if (adicionar) adicionar.disabled = visiveis().length >= 100 || registros().length >= 200;
      status.textContent = visiveis().length + ' pacote(s) na viagem.';
    }

    function ajustarObrigatorios(pacote) {
      const editavel = pacote.dataset.editavel === 'true' && !pacote.hidden;
      for (const nome of ['descricao', 'destinatario']) {
        const campo = pacote.querySelector('[name$="-' + nome + '"]');
        if (campo) campo.required = editavel;
      }
    }

    function trocarPrefixo(pacote, novoPrefixo) {
      const anterior = pacote.dataset.formPrefix;
      if (anterior === novoPrefixo) return;
      for (const elemento of [pacote, ...pacote.querySelectorAll('*')]) {
        for (const atributo of ['id', 'name', 'for', 'aria-describedby', 'aria-labelledby']) {
          if (elemento.hasAttribute(atributo)) {
            elemento.setAttribute(atributo, elemento.getAttribute(atributo)
              .replaceAll(anterior + '-', novoPrefixo + '-'));
          }
        }
      }
      pacote.dataset.formPrefix = novoPrefixo;
    }

    function configurar(pacote) {
      ajustarObrigatorios(pacote);
      const remover = pacote.querySelector('[data-remover-pacote]');
      if (!remover) return;
      remover.addEventListener('click', () => {
        const visiveisAntes = visiveis();
        const indice = visiveisAntes.indexOf(pacote);
        const indiceForm = Number(pacote.dataset.formPrefix.split('-').pop());
        const exclusao = pacote.querySelector('[data-excluir-pacote] input');
        if (indiceForm >= Number(iniciais.value)) {
          pacote.remove();
          // Os formulários existentes mantêm seus índices; somente os extras
          // são compactados quando um novo pacote é descartado.
          registros().forEach((registro, i) => {
            if (i >= Number(iniciais.value)) trocarPrefixo(registro, 'pacotes-' + i);
          });
          total.value = registros().length;
        } else {
          if (!exclusao) return;
          exclusao.checked = true;
          pacote.hidden = true;
          ajustarObrigatorios(pacote);
        }
        atualizar();
        const proximos = visiveis();
        const seguinte = proximos[Math.min(indice, proximos.length - 1)];
        (seguinte?.querySelector('[data-remover-pacote]') || adicionar)?.focus();
      });
    }

    registros().forEach(configurar);
    adicionar?.addEventListener('click', () => {
      if (!modelo || visiveis().length >= 100 || registros().length >= 200) return;
      const indice = Number(total.value);
      if (!Number.isInteger(indice) || indice < 0 || indice !== registros().length) return;
      const fragmento = modelo.content.cloneNode(true);
      const pacote = fragmento.querySelector('[data-pacote]');
      trocarPrefixo(pacote, 'pacotes-' + indice);
      lista.append(fragmento);
      total.value = indice + 1;
      configurar(pacote);
      atualizar();
      pacote.querySelector('[name$="-descricao"]')?.focus();
    });
    atualizar();
  }

  // No detalhe da viagem, exibir apenas o dado relevante ao resultado.
  document.querySelectorAll('[data-resultado-pacote]').forEach(form => {
    const resultado = form.querySelector('[name="resultado"]');
    if (!resultado) return;
    function atualizarCampos(limpar) {
      const entregue = resultado.value === 'ENTREGUE';
      for (const [nome, necessario] of [['recebido_por', entregue], ['motivo', !entregue]]) {
        const bloco = form.querySelector('[data-resultado-campo="' + nome + '"]');
        const input = bloco?.querySelector('input');
        if (!input) continue;
        bloco.hidden = !necessario && (limpar || !bloco.querySelector('[role="alert"]'));
        input.required = necessario;
        if (!necessario && limpar) input.value = '';
      }
    }
    resultado.addEventListener('change', () => atualizarCampos(true));
    atualizarCampos(false);
  });
});
