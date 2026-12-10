from django.urls import path

from . import views, views_compromissos as vc

urlpatterns = [
    path("", views.Calendario.as_view(), name="agenda_calendario"),
    path("eventos/", views.EventosJson.as_view(), name="agenda_eventos"),
    path("compromissos/salvar/", vc.CompromissoSalvar.as_view(), name="agenda_compromisso_salvar"),
    path("compromissos/mover/", vc.CompromissoMover.as_view(), name="agenda_compromisso_mover"),
    path("compromissos/excluir/", vc.CompromissoExcluir.as_view(), name="agenda_compromisso_excluir"),
    path("clientes/", vc.ClientesBusca.as_view(), name="agenda_clientes"),
    path("pdf/", vc.AgendaPdf.as_view(), name="agenda_pdf"),
    path("tags/", vc.TagLista.as_view(), name="agenda_tags"),
    path("tags/nova/", vc.TagCriar.as_view(), name="agenda_tag_nova"),
    path("tags/<int:pk>/editar/", vc.TagEditar.as_view(), name="agenda_tag_editar"),
    path("tags/<int:pk>/excluir/", vc.TagExcluir.as_view(), name="agenda_tag_excluir"),
    path("pendencias/", views.Pendencias.as_view(), name="agenda_pendencias"),
    path("horario/", views.HorarioFuncionamentoEditar.as_view(), name="agenda_horario"),
    path("lista/", views.AgendamentoLista.as_view(), name="agendamento_lista"),
    path("novo/", views.AgendamentoCriar.as_view(), name="agendamento_novo"),
    path("<int:pk>/", views.AgendamentoDetalhe.as_view(), name="agendamento_detalhe"),
    path("<int:pk>/editar/", views.AgendamentoEditar.as_view(), name="agendamento_editar"),
    path("<int:pk>/excluir/", views.AgendamentoExcluir.as_view(), name="agendamento_excluir"),
    path("<int:pk>/status/<str:novo>/", views.AgendamentoStatus.as_view(), name="agendamento_status"),
    path("<int:pk>/concluir/", views.AgendamentoConcluir.as_view(), name="agendamento_concluir"),
    path("<int:pk>/remarcar/", views.AgendamentoRemarcar.as_view(), name="agendamento_remarcar"),
]
