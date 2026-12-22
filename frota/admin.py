from django.contrib import admin

from .models import AcessoMotorista, Motorista, Passageiro, Rota, Veiculo, Viagem

admin.site.register([Rota, Motorista, Veiculo, Passageiro])


@admin.register(Viagem)
class ViagemAdmin(admin.ModelAdmin):
    # As transições na plataforma registram estado e horários atomicamente.
    readonly_fields = ('status', 'iniciada_em', 'finalizada_em')

    def get_readonly_fields(self, request, obj=None):
        campos = super().get_readonly_fields(request, obj)
        if obj and (obj.status != Viagem.Status.AGENDADA or obj.confirmado_em):
            return (*campos, 'veiculo', 'rota', 'data_hora_partida', 'motorista', 'passageiros')
        return campos


@admin.register(AcessoMotorista)
class AcessoMotoristaAdmin(admin.ModelAdmin):
    list_display = ('motorista', 'usuario')
    search_fields = ('motorista__nome', 'usuario__username')

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    has_add_permission = has_view_permission
    has_change_permission = has_view_permission

    def get_readonly_fields(self, request, obj=None):
        return ('usuario',) if obj else ()

    def has_delete_permission(self, request, obj=None):
        return False
