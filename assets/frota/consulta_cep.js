function configurarCep(endereco) {
  const cep = endereco.querySelector('input[name$="-cep"]');
  const status = endereco.querySelector('[data-cep-status]');
  const campos = {
    logradouro: endereco.querySelector('input[name$="-logradouro"]'),
    bairro: endereco.querySelector('input[name$="-bairro"]'),
    localidade: endereco.querySelector('input[name$="-cidade"]'),
    uf: endereco.querySelector('select[name$="-uf"]'),
  };
  let consulta;

  cep.addEventListener('input', async () => {
    const digitos = cep.value.replace(/[^0-9]/g, '').slice(0, 8);
    cep.value = digitos.length > 5 ? digitos.slice(0, 5) + '-' + digitos.slice(5) : digitos;
    if (digitos === consulta?.cep) return;

    consulta?.controle.abort();
    consulta = null;
    status.textContent = '';
    if (digitos.length !== 8) return;

    const controle = new AbortController();
    const atual = { cep: digitos, controle };
    consulta = atual;
    const temporizador = window.setTimeout(() => controle.abort(), 8000);
    const valoresAntes = Object.fromEntries(
      Object.entries(campos).map(([chave, campo]) => [chave, campo.value]),
    );
    status.textContent = 'Consultando CEP…';

    try {
      const resposta = await fetch('https://viacep.com.br/ws/' + digitos + '/json/', {
        signal: controle.signal,
      });
      if (!resposta.ok) throw new Error('Falha na consulta do CEP');
      const dados = await resposta.json();
      if (consulta !== atual || endereco.hidden) return;
      if (dados.erro === true || dados.erro === 'true') {
        status.textContent = 'CEP não encontrado. Confira o código ou preencha o endereço manualmente.';
        return;
      }
      for (const [chave, campo] of Object.entries(campos)) {
        if (typeof dados[chave] === 'string' && campo.value === valoresAntes[chave]) {
          campo.value = dados[chave];
        }
      }
      status.textContent = 'Confira os dados e complete o endereço.';
    } catch {
      if (consulta === atual) {
        consulta = null;
        status.textContent = 'Consulta indisponível. Você pode preencher o endereço manualmente.';
      }
    } finally {
      window.clearTimeout(temporizador);
    }
  });
  return () => {
    consulta?.controle.abort();
    consulta = null;
    status.textContent = '';
  };
}
