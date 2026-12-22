from django import forms
from django.forms import BaseInlineFormSet, inlineformset_factory

from .models import Pacote, Viagem


class PacoteForm(forms.ModelForm):
    class Meta:
        model = Pacote
        fields = ['descricao', 'destinatario', 'telefone', 'observacoes']
        widgets = {
            'descricao': forms.Textarea(attrs={'rows': 2}),
            'telefone': forms.TextInput(attrs={'type': 'tel'}),
            'observacoes': forms.Textarea(attrs={'rows': 2}),
        }
        labels = {
            'telefone': 'Telefone do destinatário (opcional)',
            'observacoes': 'Observações (opcional)',
        }


class BasePacoteFormSet(BaseInlineFormSet):
    def __init__(self, *args, usuario, **kwargs):
        self.usuario = usuario
        super().__init__(*args, **kwargs)

    def add_fields(self, form, index):
        super().add_fields(form, index)
        if form.instance.pk:
            pendente = form.instance.status == Pacote.Status.PENDENTE
            form.pode_editar = pendente and self.usuario.has_perm('frota.change_pacote')
            form.pode_remover = pendente and self.usuario.has_perm('frota.delete_pacote')
        else:
            form.pode_editar = form.pode_remover = self.usuario.has_perm('frota.add_pacote')
        if not form.pode_editar:
            for nome in PacoteForm.Meta.fields:
                form.fields[nome].widget.attrs['readonly'] = True

    def clean(self):
        super().clean()
        if not self.management_form.is_valid():
            return
        gerenciamento = self.management_form.cleaned_data
        if not 0 <= gerenciamento['INITIAL_FORMS'] <= gerenciamento['TOTAL_FORMS'] <= self.absolute_max:
            raise forms.ValidationError('Quantidade de formulários de pacotes inválida.')
        existentes = {p.pk: p for p in self.get_queryset()}
        if self.initial_form_count() != len(existentes):
            raise forms.ValidationError('A lista de pacotes foi alterada. Recarregue a viagem.')
        recebidos = set()
        for indice, form in enumerate(self.forms):
            dados = form.cleaned_data
            identificador = dados.get('id')
            excluir = dados.get('DELETE', False)
            if indice < self.initial_form_count():
                if not identificador or identificador.pk not in existentes or identificador.pk in recebidos:
                    raise forms.ValidationError('Identificador de pacote inválido para esta viagem.')
                pacote = existentes[identificador.pk]
                recebidos.add(pacote.pk)
                alterado = bool(set(form.changed_data) - {'DELETE', 'id', 'viagem'})
                if (alterado or excluir) and pacote.status != Pacote.Status.PENDENTE:
                    raise forms.ValidationError('Pacotes com resultado registrado não podem ser alterados ou removidos.')
                if excluir and not self.usuario.has_perm('frota.delete_pacote'):
                    raise forms.ValidationError('Sem permissão para remover pacotes.')
                if alterado and not excluir and not self.usuario.has_perm('frota.change_pacote'):
                    raise forms.ValidationError('Sem permissão para editar pacotes.')
            else:
                if identificador:
                    raise forms.ValidationError('Não é permitido vincular pacotes de outra viagem.')
                if form.has_changed() and not excluir and not self.usuario.has_perm('frota.add_pacote'):
                    raise forms.ValidationError('Sem permissão para adicionar pacotes.')
        if recebidos != set(existentes):
            raise forms.ValidationError('A lista de pacotes está incompleta. Recarregue a viagem.')

    def tem_pacotes_ativos(self):
        return any(
            not form.cleaned_data.get('DELETE')
            and form.cleaned_data.get('descricao')
            and form.instance.status == Pacote.Status.PENDENTE
            for form in self.forms
        )


PacoteFormSet = inlineformset_factory(
    Viagem, Pacote, form=PacoteForm, formset=BasePacoteFormSet,
    extra=0, can_delete=True, max_num=100, validate_max=True, absolute_max=200,
)


class ResultadoPacoteForm(forms.Form):
    resultado = forms.ChoiceField(choices=[
        (Pacote.Status.ENTREGUE, 'Entregue'),
        (Pacote.Status.NAO_ENTREGUE, 'Não entregue'),
        (Pacote.Status.CANCELADO, 'Cancelado'),
    ])
    recebido_por = forms.CharField(label='Nome de quem recebeu', max_length=150, required=False)
    motivo = forms.CharField(label='Motivo (não entrega / cancelamento)', max_length=255, required=False)

    def clean(self):
        dados = super().clean()
        resultado = dados.get('resultado')
        if resultado == Pacote.Status.ENTREGUE:
            if not dados.get('recebido_por'):
                self.add_error('recebido_por', 'Informe quem recebeu o pacote.')
            if dados.get('motivo'):
                self.add_error('motivo', 'Não informe motivo para uma entrega confirmada.')
        elif resultado in (Pacote.Status.NAO_ENTREGUE, Pacote.Status.CANCELADO):
            if not dados.get('motivo'):
                self.add_error('motivo', 'Informe o motivo.')
            if dados.get('recebido_por'):
                self.add_error('recebido_por', 'Não informe recebedor sem uma entrega confirmada.')
        return dados
