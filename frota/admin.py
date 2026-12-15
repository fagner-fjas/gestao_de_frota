from django.contrib import admin

from .models import Motorista, Passageiro, Rota, Veiculo, Viagem

admin.site.register([Rota, Motorista, Veiculo, Passageiro])


@admin.register(Viagem)
class ViagemAdmin(admin.ModelAdmin):
    # As transições na plataforma registram estado e horários atomicamente.
    readonly_fields = ('status', 'iniciada_em', 'finalizada_em')

    def get_readonly_fields(self, request, obj=None):
        campos = super().get_readonly_fields(request, obj)
        if obj and (obj.status != Viagem.Status.AGENDADA or obj.confirmado_em):
            return (*campos, 'veiculo', 'rota', 'data_hora_partida', 'motorista')
        return campos
