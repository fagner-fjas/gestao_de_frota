const formatarDocumento = (digitos, formato) => {
  if (formato === 'cnh') return digitos;
  if (formato === 'cpf') {
    const corpo = digitos.slice(0, 9).match(/[0-9]{1,3}/g)?.join('.') || '';
    const verificadores = digitos.slice(9);
    return verificadores ? corpo + '-' + verificadores : corpo;
  }

  const ddd = digitos.slice(0, 2);
  const numero = digitos.slice(2);
  if (!numero) return ddd;
  const divisao = numero.length === 9 ? 5 : 4;
  const final = numero.slice(divisao);
  return '(' + ddd + ') ' + numero.slice(0, divisao) + (final ? '-' + final : '');
};

document.querySelectorAll('[data-mascara]').forEach((campo) => {
  const somenteDigitos = (valor) => valor.replace(/[^0-9]/g, '');
  const aplicar = (evento) => {
    const cursor = campo.selectionStart;
    const antes = somenteDigitos(campo.value.slice(0, cursor)).length;
    const digitos = somenteDigitos(campo.value).slice(0, 11);
    campo.value = formatarDocumento(digitos, campo.dataset.mascara);
    if (!evento) return;

    let posicao = 0;
    let restantes = antes;
    while (posicao < campo.value.length && restantes > 0) {
      if (/[0-9]/.test(campo.value[posicao])) restantes--;
      posicao++;
    }
    campo.setSelectionRange(posicao, posicao);
  };

  if (/^[0-9]{10,11}$/.test(campo.value)) aplicar();
  campo.addEventListener('input', aplicar);
});
