"""Página e endpoints de histórico GPS (somente para gestores autorizados)."""
import logging

from django import forms
from django.contrib.auth.decorators import login_required, permission_required
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from frota.models import Veiculo, Viagem
from .services.client import TraccarError
from .services.historico import (
    HistoricoInconsistente,
    HistoricoInvalido,
    consultar_historico_veiculo,
    intervalo_real_viagem,
)
from .services.localizacao import LimitePosicoesHistorico

logger = logging.getLogger(__name__)


class ConsultaHistoricoForm(forms.Form):
    veiculo_id = forms.IntegerField(min_value=1, max_value=2**63 - 1)
    modo = forms.ChoiceField(choices=(('periodo', 'Período'), ('viagem', 'Viagem')))
    inicio = forms.DateTimeField(required=False)
    fim = forms.DateTimeField(required=False)
    viagem_id = forms.IntegerField(required=False, min_value=1, max_value=2**63 - 1)

    def clean(self):
        dados = super().clean()
        if dados.get('modo') == 'periodo':
            if not dados.get('inicio') or not dados.get('fim'):
                raise forms.ValidationError('Preencha o início e o fim do período.')
        elif dados.get('modo') == 'viagem' and not dados.get('viagem_id'):
            raise forms.ValidationError('Selecione uma viagem.')
        return dados


def _erro(mensagem, status=400):
    return JsonResponse({'erro': mensagem}, status=status)


@never_cache
@require_GET
@login_required
@permission_required('rastreamento.view_dispositivogps', raise_exception=True)
def historico_localizacao(request):
    return render(request, 'rastreamento/historico.html', {
        'veiculos': Veiculo.objects.order_by('placa', 'pk'),
        'agora_local': timezone.localtime().strftime('%Y-%m-%dT%H:%M'),
        'inicio_hoje': timezone.localtime().strftime('%Y-%m-%dT00:00'),
    })


@never_cache
@require_GET
@login_required
@permission_required('rastreamento.view_dispositivogps', raise_exception=True)
def historico_viagens(request):
    try:
        veiculo_id = forms.IntegerField(min_value=1, max_value=2**63 - 1).clean(request.GET.get('veiculo_id'))
    except forms.ValidationError:
        return _erro('Selecione um veículo válido.')
    if not Veiculo.objects.filter(pk=veiculo_id).exists():
        return _erro('Veículo não encontrado.', 404)

    viagens = Viagem.objects.filter(veiculo_id=veiculo_id).exclude(
        status=Viagem.Status.AGENDADA,
    ).select_related('rota').order_by('-data_hora_partida', '-pk')
    pagina = Paginator(viagens, 50).get_page(request.GET.get('page', 1))
    agora = timezone.now()
    return JsonResponse({
        'viagens': [{
            'id': viagem.pk,
            'rota': f'{viagem.rota.origem} → {viagem.rota.destino}',
            'partida': viagem.iniciada_em or viagem.data_hora_partida,
            'partida_real': bool(viagem.iniciada_em),
            'status': viagem.get_status_display(),
            'consultavel': intervalo_real_viagem(viagem, agora) is not None,
        } for viagem in pagina.object_list],
        'proxima_pagina': pagina.next_page_number() if pagina.has_next() else None,
    })


@never_cache
@require_GET
@login_required
@permission_required('rastreamento.view_dispositivogps', raise_exception=True)
def historico_dados(request):
    formulario = ConsultaHistoricoForm(request.GET)
    if not formulario.is_valid():
        return _erro('; '.join(
            f'{erro}' for erros in formulario.errors.values() for erro in erros
        ))
    dados = formulario.cleaned_data
    veiculo = Veiculo.objects.filter(pk=dados['veiculo_id']).first()
    if veiculo is None:
        return _erro('Veículo não encontrado.', 404)

    agora = timezone.now()
    viagem = None
    if dados['modo'] == 'viagem':
        # Não é suficiente a viagem existir: deve pertencer ao veículo selecionado.
        viagem = Viagem.objects.filter(
            pk=dados['viagem_id'], veiculo=veiculo,
        ).select_related('rota').first()
        if viagem is None:
            return _erro('Viagem não encontrada para este veículo.', 404)
        intervalo = intervalo_real_viagem(viagem, agora)
        if intervalo is None:
            return _erro('A viagem não possui um intervalo real de execução registrado.', 409)
        inicio, fim = intervalo
    else:
        inicio, fim = dados['inicio'], dados['fim']

    try:
        resultado = consultar_historico_veiculo(
            veiculo, inicio, fim, viagem=viagem, agora=agora,
        )
    except HistoricoInvalido as exc:
        return _erro(str(exc))
    except HistoricoInconsistente as exc:
        return _erro(str(exc), 409)
    except LimitePosicoesHistorico as exc:
        return _erro(str(exc), 422)
    except TraccarError:
        logger.warning('Consulta de histórico GPS indisponível.', exc_info=True)
        return _erro('Não foi possível consultar o Traccar. Tente novamente.', 503)
    return JsonResponse(resultado)
