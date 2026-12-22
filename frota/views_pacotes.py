from django.core.exceptions import PermissionDenied
from django.db import transaction

from .forms_pacotes import PacoteFormSet


class CadastroViagemComPacotes:
    """Integra os pacotes ao formulário existente, sem afetar as recorrências."""

    def _habilitar_pacotes(self):
        usuario = self.request.user
        viagem = self.object
        recorrente = viagem and viagem.programacao_recorrente_id
        existentes = bool(viagem and viagem.pk and viagem.pacotes.exists())
        permissao_viagem = 'frota.change_viagem' if viagem and viagem.pk else 'frota.add_viagem'
        habilitado = (
            not recorrente
            and usuario.has_perms(('frota.view_pacote', permissao_viagem))
            and (existentes or usuario.has_perm('frota.add_pacote'))
        )
        dados_pacotes = any(chave.startswith('pacotes-') for chave in self.request.POST)
        if (existentes or dados_pacotes) and not habilitado:
            raise PermissionDenied
        return habilitado

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['permitir_sem_passageiros'] = self._habilitar_pacotes()
        return kwargs

    def get_pacotes(self):
        if not self._habilitar_pacotes():
            return None
        if hasattr(self, '_pacotes_formset'):
            return self._pacotes_formset
        dados = self.request.POST if self.request.method == 'POST' else None
        viagem = self.object
        # Compatibilidade com clientes anteriores, apenas se realmente não há
        # pacotes nem campos do formset no POST.
        if dados is not None and not any(k.startswith('pacotes-') for k in dados):
            if not (viagem and viagem.pk and viagem.pacotes.exists()):
                dados = dados.copy()
                dados.update({'pacotes-TOTAL_FORMS': '0', 'pacotes-INITIAL_FORMS': '0'})
        self._pacotes_formset = PacoteFormSet(
            dados, instance=viagem, prefix='pacotes', usuario=self.request.user,
        )
        return self._pacotes_formset

    def get_context_data(self, **kwargs):
        kwargs.setdefault('pacotes_formset', self.get_pacotes())
        return super().get_context_data(**kwargs)

    def form_valid(self, form):
        pacotes = self.get_pacotes()
        if pacotes is None:
            return super().form_valid(form)
        if not pacotes.is_valid():
            return self.render_to_response(self.get_context_data(form=form, pacotes_formset=pacotes))
        if not form.cleaned_data['passageiros'] and not pacotes.tem_pacotes_ativos():
            form.add_error(None, 'Adicione pelo menos um passageiro ou um pacote à viagem.')
            return self.render_to_response(self.get_context_data(form=form, pacotes_formset=pacotes))
        with transaction.atomic():
            resposta = super().form_valid(form)
            pacotes.instance = self.object
            pacotes.save()
        return resposta
