document.addEventListener('DOMContentLoaded', () => {
  const seletor = document.querySelector('[data-motorista-select]');
  seletor?.addEventListener('change', () => seletor.form.submit());
  const chamada = document.querySelector('[data-chamada]');
  const dialogo = document.querySelector('#confirm-dialog');
  if (chamada) {
    const itens = [...chamada.querySelectorAll('[name="faltas"]')];
    const chave = 'frota-chamada:' + chamada.dataset.rascunho;
    const previstos = itens.map(i => i.value).join(',');
    try {
      const rascunho = JSON.parse(sessionStorage.getItem(chave) || 'null');
      if (chamada.dataset.restaurar === 'sim' && rascunho?.previstos === previstos) {
        itens.forEach(i => i.checked = rascunho.faltas.includes(i.value));
      }
    } catch {}
    function guardar() {
      try { sessionStorage.setItem(chave, JSON.stringify({previstos, faltas: itens.filter(i => i.checked).map(i => i.value)})); }
      catch {}
    }
    function atualizar() {
      const faltas = itens.filter(i => i.checked).length;
      const presentes = itens.length - faltas;
      document.querySelector('#present-count').textContent = presentes;
      document.querySelector('#absent-count').textContent = faltas;
      const nota = document.querySelector('#presence-note');
      if (nota) nota.textContent = itens.length ? presentes + ' de ' + itens.length + ' passageiros presentes' : 'Sem passageiros previstos';
      const resumo = document.querySelector('#dialog-counts');
      if (resumo) resumo.textContent = presentes + (presentes === 1 ? ' presente' : ' presentes') + ' · ' + faltas + (faltas === 1 ? ' falta' : ' faltas');
    }
    chamada.addEventListener('change', () => { atualizar(); guardar(); });
    atualizar();
    if (dialogo && typeof dialogo.showModal === 'function') {
      let confirmado = false;
      chamada.addEventListener('submit', evento => {
        if (confirmado) {
          try { sessionStorage.removeItem(chave); } catch {}
          return;
        }
        evento.preventDefault();
        atualizar();
        dialogo.showModal();
      });
      document.querySelector('#dialog-cancel').addEventListener('click', () => dialogo.close());
      document.querySelector('#dialog-confirm').addEventListener('click', () => {
        confirmado = true;
        dialogo.close();
        chamada.requestSubmit();
      });
    }
  }
  document.querySelectorAll('[data-pacote-form]').forEach(form => {
    const resultado = form.querySelector('[name="resultado"]');
    function atualizar(limpar) {
      for (const [nome, requerido] of [['recebido_por', resultado.value === 'ENTREGUE'], ['motivo', resultado.value === 'NAO_ENTREGUE']]) {
        const bloco = form.querySelector('[data-pacote-campo="' + nome + '"]');
        const campo = bloco.querySelector('input');
        bloco.hidden = !requerido && (limpar || !bloco.querySelector('[role="alert"]'));
        campo.required = requerido;
        if (!requerido && limpar) campo.value = '';
      }
    }
    resultado.addEventListener('change', () => atualizar(true));
    atualizar(false);
  });
});
