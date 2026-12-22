import re
from datetime import date, timedelta

from django import forms
from django.contrib.contenttypes.forms import BaseGenericInlineFormSet, generic_inlineformset_factory
from django.db.models import Q
from django.utils import timezone

from .models import Endereco, Motorista, Passageiro, PontoRota, ProgramacaoRecorrente, Rota, Veiculo, Viagem
from .services.agenda import conflitos_de_agenda


def campo_data():
    return forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'})


def campo_com_mascara(mascara):
    return forms.TextInput(attrs={
        'inputmode': 'numeric', 'data-mascara': mascara,
    })


def cpf_formatado(valor):
    if not re.fullmatch(r'[0-9]{11}|[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}', valor):
        raise forms.ValidationError('Informe um CPF com 11 dígitos.')
    digitos = re.sub(r'[^0-9]', '', valor)
    if len(set(digitos)) == 1:
        raise forms.ValidationError('CPF inválido.')
    for tamanho in (9, 10):
        soma = sum(int(digito) * peso for digito, peso in zip(
            digitos[:tamanho], range(tamanho + 1, 1, -1),
        ))
        if (soma * 10 % 11) % 10 != int(digitos[tamanho]):
            raise forms.ValidationError('CPF inválido.')
    return f'{digitos[:3]}.{digitos[3:6]}.{digitos[6:9]}-{digitos[9:]}'


class ContatoForm(forms.ModelForm):
    telefone = forms.CharField(max_length=20, widget=campo_com_mascara('telefone'))

    def limpar_cpf(self, campo):
        cpf = cpf_formatado(self.cleaned_data[campo])
        cpf_sem_mascara = re.sub(r'[^0-9]', '', cpf)
        if self._meta.model.objects.filter(**{campo: cpf_sem_mascara}).exclude(
            pk=self.instance.pk,
        ).exists():
            raise forms.ValidationError('Já existe um cadastro com este CPF.')
        return cpf

    def clean_telefone(self):
        telefone = self.cleaned_data['telefone']
        if not re.fullmatch(r'[0-9]{10,11}|\([0-9]{2}\) [0-9]{4,5}-[0-9]{4}', telefone):
            raise forms.ValidationError('Informe o DDD e um telefone com 10 ou 11 dígitos.')
        digitos = re.sub(r'[^0-9]', '', telefone)
        return f'({digitos[:2]}) {digitos[2:-4]}-{digitos[-4:]}'


def coordenada_ponto(limite):
    return forms.DecimalField(
        required=False, min_value=-limite, max_value=limite, max_digits=9,
        decimal_places=6, widget=forms.HiddenInput,
    )


class RotaForm(forms.ModelForm):
    percurso = forms.JSONField(required=False, widget=forms.HiddenInput)
    endereco_origem = forms.ModelChoiceField(
        queryset=Endereco.objects.all(), required=False,
    )
    endereco_destino = forms.ModelChoiceField(
        queryset=Endereco.objects.all(), required=False,
    )
    origem_latitude = coordenada_ponto(90)
    origem_longitude = coordenada_ponto(180)
    destino_latitude = coordenada_ponto(90)
    destino_longitude = coordenada_ponto(180)

    class Meta:
        model = Rota
        fields = [
            'nome', 'origem', 'destino', 'endereco_origem', 'endereco_destino',
            'distancia_km', 'duracao_minutos', 'observacoes', 'ativa',
        ]
        widgets = {'observacoes': forms.Textarea(attrs={'rows': 3})}
        labels = {'origem': 'Nome do ponto de partida', 'destino': 'Nome do ponto de chegada'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['origem'].required = False
        self.fields['destino'].required = False
        self.fields['distancia_km'].required = self.is_bound and self.add_prefix('percurso') not in self.data
        self.pontos_marcados = {}
        self.pontos_validados = None
        if not self.is_bound:
            self.initial['percurso'] = [
                {'endereco_id': str(ponto.endereco_id)} if ponto.endereco_id else
                {'novo_endereco': {'titulo': ponto.nome}}
                for ponto in self.instance.pontos_percurso()
            ]

    def clean(self):
        dados = super().clean()
        if self.add_prefix('percurso') in self.data:
            if 'percurso' in dados:
                self.pontos_validados = self.validar_percurso(dados['percurso'])
                if self.pontos_validados is not None:
                    dados['origem'] = self.pontos_validados[0][0]
                    dados['destino'] = self.pontos_validados[-1][0]
            return dados

        for campo, rotulo in (('origem', 'Ponto de partida'), ('destino', 'Ponto de chegada')):
            endereco = f'endereco_{campo}'
            latitude = f'{campo}_latitude'
            longitude = f'{campo}_longitude'
            if any(chave not in dados for chave in (campo, endereco, latitude, longitude)):
                continue

            lat, lng = dados[latitude], dados[longitude]
            if (lat is None) != (lng is None):
                self.add_error(endereco, 'Marque novamente o ponto no mapa para obter as duas coordenadas.')
            elif lat is not None:
                if dados[endereco]:
                    self.add_error(endereco, 'Escolha um endereço cadastrado ou marque um ponto no mapa.')
                    continue
                self.pontos_marcados[endereco] = (lat, lng)
                dados[campo] = dados[campo] or rotulo
            elif dados[endereco]:
                dados[campo] = dados[campo] or str(dados[endereco])[:100]
            elif not dados[campo]:
                self.add_error(campo, 'Informe um nome, escolha um endereço cadastrado ou marque no mapa.')
        return dados

    def validar_percurso(self, dados):
        if not isinstance(dados, list) or len(dados) < 2:
            self.add_error('percurso', 'Adicione pelo menos dois pontos para definir a saída e a chegada.')
            return None

        pontos = []
        for indice, dados_ponto in enumerate(dados, start=1):
            formulario = PontoPercursoForm(dados_ponto if isinstance(dados_ponto, dict) else {})
            if not formulario.is_valid():
                for erros in formulario.errors.values():
                    for erro in erros:
                        self.add_error('percurso', f'Ponto {indice}: {erro}')
                continue
            pontos.append(formulario.ponto)
        return pontos if len(pontos) == len(dados) else None


class MotoristaForm(ContatoForm):
    cnh_categoria = forms.MultipleChoiceField(
        label='Categorias da CNH', choices=Motorista.CategoriaCNH.choices,
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = Motorista
        fields = '__all__'
        widgets = {
            'cpf': campo_com_mascara('cpf'),
            'cnh_numero': campo_com_mascara('cnh'),
            'data_nascimento': campo_data(),
            'cnh_validade': campo_data(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial['cnh_categoria'] = list(self.initial.get('cnh_categoria') or '')

    def clean_cpf(self):
        return self.limpar_cpf('cpf')

    def clean_cnh_categoria(self):
        return ''.join(sorted(set(self.cleaned_data['cnh_categoria'])))

    def clean_cnh_numero(self):
        numero = self.cleaned_data['cnh_numero'].strip()
        if not re.fullmatch(r'[0-9]{11}', numero):
            raise forms.ValidationError('A CNH deve ter 11 dígitos numéricos.')
        return numero

    def clean_data_nascimento(self):
        nascimento = self.cleaned_data['data_nascimento']
        hoje = date.today()
        aniversario_passou = (hoje.month, hoje.day) >= (nascimento.month, nascimento.day)
        idade = hoje.year - nascimento.year - (0 if aniversario_passou else 1)
        if idade < 18:
            raise forms.ValidationError('O motorista deve ser maior de 18 anos.')
        return nascimento


class VeiculoForm(forms.ModelForm):
    class Meta:
        model = Veiculo
        fields = [
            'nome', 'placa', 'marca', 'modelo', 'ano', 'tipo', 'capacidade',
            'quilometragem', 'situacao',
        ]

    def clean_placa(self):
        placa = self.cleaned_data['placa'].upper().replace('-', '').strip()
        if not re.fullmatch(r'[A-Z]{3}\d[A-Z0-9]\d{2}', placa):
            raise forms.ValidationError('Placa inválida. Use ABC1234 ou ABC1D23.')
        return placa

    def clean_ano(self):
        ano = self.cleaned_data['ano']
        if not 1950 <= ano <= date.today().year:
            raise forms.ValidationError(f'Informe um ano entre 1950 e {date.today().year}.')
        return ano


class PassageiroForm(ContatoForm):
    class Meta:
        model = Passageiro
        fields = '__all__'
        labels = {'documento': 'CPF'}
        widgets = {'documento': campo_com_mascara('cpf')}

    def clean_documento(self):
        return self.limpar_cpf('documento')


class EnderecoForm(forms.ModelForm):
    class Meta:
        model = Endereco
        fields = [
            'titulo', 'cep', 'logradouro', 'numero', 'bairro', 'cidade', 'uf', 'latitude', 'longitude',
        ]
        widgets = {'cep': forms.TextInput(attrs={
            'inputmode': 'numeric', 'autocomplete': 'postal-code', 'placeholder': '00000-000',
        })}

    def clean_cep(self):
        cep = self.cleaned_data['cep']
        if not cep:
            return ''
        if not re.fullmatch(r'[0-9]{5}-?[0-9]{3}', cep):
            raise forms.ValidationError('Informe um CEP com 8 dígitos.')
        return f'{cep[:5]}-{cep[-3:]}'


class EnderecoVinculadoFormSet(BaseGenericInlineFormSet):
    def delete_existing(self, obj, commit=True):
        if commit and PontoRota.objects.filter(endereco=obj).exists():
            obj.proprietario = None
            obj.save(update_fields=['content_type', 'object_id'])
            return
        super().delete_existing(obj, commit=commit)


EnderecoFormSet = generic_inlineformset_factory(
    Endereco, form=EnderecoForm, formset=EnderecoVinculadoFormSet, extra=0,
)


class PontoPercursoForm(forms.Form):
    endereco_id = forms.ModelChoiceField(queryset=Endereco.objects.all(), required=False)
    novo_endereco = forms.JSONField(required=False, widget=forms.HiddenInput)

    def clean(self):
        dados = super().clean()
        if self.errors:
            return dados
        endereco = dados.get('endereco_id')
        novo = dados.get('novo_endereco')
        if novo is not None:
            if endereco is not None or not isinstance(novo, dict):
                raise forms.ValidationError('Escolha um único endereço para este ponto.')
            formulario = EnderecoForm(novo)
            if not formulario.is_valid():
                raise forms.ValidationError([
                    erro for erros in formulario.errors.values() for erro in erros
                ])
            endereco = formulario.save(commit=False)
        if endereco is None:
            raise forms.ValidationError('Selecione ou cadastre o endereço do ponto.')
        self.ponto = endereco.titulo, endereco
        return dados


class ViagemForm(forms.ModelForm):
    class Meta:
        model = Viagem
        fields = ['data_hora_partida', 'rota', 'veiculo', 'motorista', 'passageiros']
        widgets = {
            'data_hora_partida': forms.DateTimeInput(
                format='%Y-%m-%dT%H:%M', attrs={'type': 'datetime-local'}
            ),
            'passageiros': forms.CheckboxSelectMultiple,
        }

    def __init__(self, *args, permitir_sem_passageiros=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['data_hora_partida'].input_formats = ['%Y-%m-%dT%H:%M']
        self.fields['passageiros'].required = not permitir_sem_passageiros

        atual = self.instance
        self.fields['rota'].queryset = Rota.objects.filter(Q(ativa=True) | Q(pk=atual.rota_id))
        self.fields['motorista'].queryset = Motorista.objects.filter(
            Q(ativo=True) | Q(pk=atual.motorista_id)
        )
        self.fields['veiculo'].queryset = Veiculo.objects.filter(
            Q(situacao=Veiculo.Situacao.DISPONIVEL) | Q(pk=atual.veiculo_id)
        )
        self.fields['passageiros'].queryset = Passageiro.objects.filter(ativo=True)

    def clean(self):
        dados = super().clean()
        partida = dados.get('data_hora_partida')
        rota = dados.get('rota')
        veiculo = dados.get('veiculo')
        motorista = dados.get('motorista')
        passageiros = dados.get('passageiros')

        mudou_data = not self.instance.pk or 'data_hora_partida' in self.changed_data
        if (partida and self.instance.programacao_recorrente_id
                and self.instance.data_programada
                and timezone.localtime(partida).date() != self.instance.data_programada):
            self.add_error('data_hora_partida', 'A data de uma viagem recorrente não pode ser alterada.')

        if partida and mudou_data and partida < timezone.now():
            self.add_error('data_hora_partida', 'A data e hora de partida não podem estar no passado.')

        if partida and motorista and motorista.cnh_validade < timezone.localtime(partida).date():
            self.add_error('motorista', 'A CNH do motorista estará vencida na data da viagem.')

        if veiculo and passageiros and len(passageiros) > veiculo.capacidade:
            self.add_error(
                'passageiros',
                f'Selecionados {len(passageiros)} passageiros, mas o veículo '
                f'{veiculo.placa} comporta {veiculo.capacidade}.',
            )

        if partida and rota:
            self.verificar_conflitos(partida, rota, veiculo, motorista, passageiros)

        return dados

    def verificar_conflitos(self, partida, rota, veiculo, motorista, passageiros):
        for campo, mensagem in conflitos_de_agenda(
            partida, rota, veiculo, motorista, passageiros, excluir_id=self.instance.pk
        ):
            self.add_error(campo, mensagem)


DIAS_SEMANA = [
    ('0', 'Segunda-feira'), ('1', 'Terça-feira'), ('2', 'Quarta-feira'),
    ('3', 'Quinta-feira'), ('4', 'Sexta-feira'), ('5', 'Sábado'), ('6', 'Domingo'),
]


class ProgramacaoRecorrenteForm(forms.ModelForm):
    dias_semana = forms.MultipleChoiceField(
        choices=DIAS_SEMANA, widget=forms.CheckboxSelectMultiple,
        label='Dias da semana',
    )

    class Meta:
        model = ProgramacaoRecorrente
        fields = [
            'nome', 'rota', 'dias_semana', 'hora_partida', 'data_inicio',
            'data_fim', 'motorista_padrao', 'veiculo_padrao', 'passageiros', 'ativa',
        ]
        widgets = {
            'data_inicio': campo_data(),
            'data_fim': campo_data(),
            'hora_partida': forms.TimeInput(format='%H:%M', attrs={'type': 'time'}),
            'passageiros': forms.CheckboxSelectMultiple,
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['hora_partida'].input_formats = ['%H:%M']
        if self.instance.pk:
            self.initial['dias_semana'] = self.instance.dias_semana.split(',')
        else:
            self.initial['dias_semana'] = ['0', '1', '2', '3', '4']
        self.fields['rota'].queryset = Rota.objects.filter(
            Q(ativa=True) | Q(pk=self.instance.rota_id)
        )
        self.fields['motorista_padrao'].queryset = Motorista.objects.filter(
            Q(ativo=True) | Q(pk=self.instance.motorista_padrao_id)
        )
        self.fields['veiculo_padrao'].queryset = Veiculo.objects.filter(
            Q(situacao=Veiculo.Situacao.DISPONIVEL) | Q(pk=self.instance.veiculo_padrao_id)
        )
        self.fields['passageiros'].queryset = Passageiro.objects.filter(
            Q(ativo=True) | Q(programacaorecorrente=self.instance)
        ).distinct() if self.instance.pk else Passageiro.objects.filter(ativo=True)
        self.fields['passageiros'].required = True

    def clean_dias_semana(self):
        dias = self.cleaned_data['dias_semana']
        return ','.join(sorted(dias))

    def clean(self):
        dados = super().clean()
        veiculo = dados.get('veiculo_padrao')
        passageiros = dados.get('passageiros')
        motorista = dados.get('motorista_padrao')
        inicio = dados.get('data_inicio')
        fim = dados.get('data_fim')
        if veiculo and passageiros and len(passageiros) > veiculo.capacidade:
            self.add_error('passageiros', 'Passageiros acima da capacidade do veículo padrão.')
        if motorista and inicio and motorista.cnh_validade < inicio:
            self.add_error('motorista_padrao', 'CNH vencida na data de início.')
        if inicio and fim and fim < inicio:
            self.add_error('data_fim', 'A data final não pode ser anterior à inicial.')
        return dados


class ConfirmacaoEmbarqueForm(forms.Form):
    motorista = forms.ModelChoiceField(queryset=Motorista.objects.none())
    veiculo = forms.ModelChoiceField(queryset=Veiculo.objects.none(), label='Veículo utilizado')
    passageiros_embarcados = forms.IntegerField(min_value=0, label='Passageiros embarcados')

    def __init__(self, *args, viagem, **kwargs):
        super().__init__(*args, **kwargs)
        self.viagem = viagem
        self.fields['motorista'].queryset = Motorista.objects.filter(
            Q(ativo=True) | Q(pk=viagem.motorista_id)
        )
        self.fields['veiculo'].queryset = Veiculo.objects.filter(
            Q(situacao=Veiculo.Situacao.DISPONIVEL) | Q(pk=viagem.veiculo_id)
        )
        self.initial.update({
            'motorista': viagem.motorista_id,
            'veiculo': viagem.veiculo_id,
            'passageiros_embarcados': viagem.passageiros.count(),
        })

    def clean(self):
        dados = super().clean()
        motorista = dados.get('motorista')
        veiculo = dados.get('veiculo')
        total = dados.get('passageiros_embarcados')
        partida = self.viagem.data_hora_partida
        if total is not None and veiculo and total > veiculo.capacidade:
            self.add_error('passageiros_embarcados', 'A contagem excede a capacidade do veículo.')
        if motorista and not motorista.ativo:
            self.add_error('motorista', 'Motorista inativo.')
        if veiculo and veiculo.situacao != Veiculo.Situacao.DISPONIVEL:
            self.add_error('veiculo', 'Veículo indisponível para confirmação.')
        if motorista and motorista.cnh_validade < timezone.localtime(partida).date():
            self.add_error('motorista', 'CNH vencida para esta viagem.')
        if motorista and veiculo:
            for campo, mensagem in conflitos_de_agenda(
                partida, self.viagem.rota, veiculo, motorista,
                self.viagem.passageiros.all(), excluir_id=self.viagem.pk,
            ):
                if campo in ('motorista', 'veiculo'):
                    self.add_error(campo, mensagem)
                else:
                    self.add_error(None, mensagem)
        return dados
