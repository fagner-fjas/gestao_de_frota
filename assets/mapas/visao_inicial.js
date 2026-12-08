function adicionarBotaoVisaoMapa(mapa, restaurar) {
  const botao = document.createElement('button');
  botao.type = 'button';
  botao.className = 'mapa-visao-inicial';
  botao.textContent = '↻';
  botao.title = 'Restaurar visualização inicial';
  botao.setAttribute('aria-label', botao.title);
  botao.addEventListener('click', (evento) => {
    evento.stopPropagation();
    restaurar();
  });

  if (typeof mapa.jumpTo === 'function') {
    const grupo = document.createElement('div');
    grupo.className = 'maplibregl-ctrl';
    grupo.append(botao);
    mapa.addControl({ onAdd: () => grupo, onRemove: () => grupo.remove() }, 'top-left');
  } else {
    const controle = L.control({ position: 'topleft' });
    controle.onAdd = () => {
      const grupo = document.createElement('div');
      grupo.append(botao);
      L.DomEvent.disableClickPropagation(grupo);
      L.DomEvent.disableScrollPropagation(grupo);
      return grupo;
    };
    controle.addTo(mapa);
  }
}
