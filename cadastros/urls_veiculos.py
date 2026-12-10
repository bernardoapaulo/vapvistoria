from django.urls import path
from django.views.generic import RedirectView

from . import views
from .crud import rotas_crud

# A aba lateral "Veículos" virou "Repasse Serviços": o endereço antigo redireciona para a nova aba (links salvos continuam
# funcionando). O cadastro de veículos continua existindo (novo, detalhe, editar) e a lista fica em /veiculos/cadastrados/.
urlpatterns = [
    path("", RedirectView.as_view(pattern_name="repasse_lista", permanent=True), name="veiculo_raiz"),
    path("cadastrados/", views.VeiculoLista.as_view(), name="veiculo_lista"),
    *[p for p in rotas_crud(
        "veiculo", views.VeiculoLista, views.VeiculoDetalhe,
        views.VeiculoCriar, views.VeiculoEditar, views.VeiculoExcluir,
    ) if p.name != "veiculo_lista"],
]
