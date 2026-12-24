(() => {
  const raiz = document.documentElement;
  const chave = raiz.dataset.sidebarPreference || 'gestao_frota.sidebar_recolhida';
  let recolhida = false;

  try {
    recolhida = localStorage.getItem(chave) === 'true';
  } catch {}

  raiz.dataset.sidebarCollapsed = String(recolhida);

  document.addEventListener('DOMContentLoaded', () => {
    const sidebar = document.getElementById('app-sidebar');
    const botao = document.getElementById('app-sidebar-toggle');
    const tooltip = document.getElementById('app-sidebar-tooltip');

    if (!sidebar || !botao || !tooltip) return;

    const desktop = window.matchMedia('(min-width: 1280px)');
    const movimentoReduzido = window.matchMedia('(prefers-reduced-motion: reduce)');
    let temporizadorResize;

    function atualizarBotao() {
      const rotulo = recolhida ? 'Expandir menu' : 'Recolher menu';
      botao.setAttribute('aria-expanded', String(!recolhida));
      botao.setAttribute('aria-label', rotulo);
      botao.title = rotulo;
    }

    function ocultarTooltip() {
      tooltip.hidden = true;
    }

    function mostrarTooltip(item) {
      if (!recolhida || !desktop.matches) return;

      const rotulo = item.querySelector('.sidebar-label')?.textContent.trim();
      if (!rotulo) return;

      const rect = item.getBoundingClientRect();
      tooltip.textContent = rotulo;
      tooltip.hidden = false;
      tooltip.style.left = `${Math.min(rect.right + 12, window.innerWidth - tooltip.offsetWidth - 8)}px`;
      const metade = tooltip.offsetHeight / 2;
      const centro = rect.top + rect.height / 2;
      tooltip.style.top = `${Math.max(metade + 8, Math.min(centro, window.innerHeight - metade - 8))}px`;
    }

    function notificarResize() {
      clearTimeout(temporizadorResize);
      temporizadorResize = undefined;
      window.dispatchEvent(new Event('resize'));
    }

    atualizarBotao();

    botao.addEventListener('click', () => {
      if (!desktop.matches) return;
      recolhida = !recolhida;
      raiz.dataset.sidebarCollapsed = String(recolhida);
      atualizarBotao();
      ocultarTooltip();

      try {
        localStorage.setItem(chave, String(recolhida));
      } catch {}

      clearTimeout(temporizadorResize);
      temporizadorResize = setTimeout(notificarResize, movimentoReduzido.matches ? 0 : 320);
    });

    sidebar.addEventListener('transitionend', evento => {
      if (evento.target === sidebar && evento.propertyName === 'width' && temporizadorResize !== undefined) {
        notificarResize();
      }
    });

    sidebar.querySelectorAll('.menu-item').forEach(item => {
      item.addEventListener('mouseenter', () => mostrarTooltip(item));
      item.addEventListener('mouseleave', ocultarTooltip);
      item.addEventListener('focus', () => mostrarTooltip(item));
      item.addEventListener('blur', ocultarTooltip);
    });

    sidebar.addEventListener('scroll', ocultarTooltip, { passive: true });
    window.addEventListener('resize', ocultarTooltip);
    document.addEventListener('keydown', evento => {
      if (evento.key === 'Escape') ocultarTooltip();
    });
  });
})();
