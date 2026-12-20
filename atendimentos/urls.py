from django.urls import path

from cadastros.crud import rotas_crud

from . import views, views_exclusao

urlpatterns = rotas_crud(
    "atendimento", views.AtendimentoLista, views.AtendimentoDetalhe,
    views.AtendimentoCriar, views.AtendimentoEditar, views_exclusao.AtendimentoExcluir,
) + [
    path("excluidos/", views_exclusao.Excluidos.as_view(), name="excluidos"),
    path("excluidos/<slug:tipo>/<int:pk>/restaurar/", views_exclusao.Restaurar.as_view(), name="restaurar_excluido"),
    path("<int:pk>/status/<str:novo>/", views.AtendimentoStatus.as_view(), name="atendimento_status"),
    path("<int:pk>/receber/", views.AtendimentoReceber.as_view(), name="atendimento_receber"),
    path("<int:pk>/concluir/", views.AtendimentoConcluir.as_view(), name="atendimento_concluir"),
    path("<int:pk>/pagar/", views.AtendimentoPagar.as_view(), name="atendimento_pagar"),
    path("<int:pk>/desfazer-pagamento/", views.AtendimentoDesfazerPagamento.as_view(), name="atendimento_desfazer_pagamento"),
    path("<int:pk>/reabrir-servico/", views.AtendimentoReabrirServico.as_view(), name="atendimento_reabrir_servico"),
]
