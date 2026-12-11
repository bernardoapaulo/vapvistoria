from django.urls import path

from . import views
from .modulos import MODULOS


def rotas(slug):
    """As mesmas 4 rotas para cada módulo; os nomes levam o slug (consultas_lista, vistoria_cautelar_novo...)."""
    m = MODULOS[slug]
    return [
        path("", views.Lista.as_view(modulo=m), name=f"{slug}_lista"),
        path("novo/", views.Novo.as_view(modulo=m), name=f"{slug}_novo"),
        path("veiculo/", views.VeiculoPorPlaca.as_view(modulo=m), name=f"{slug}_veiculo"),
        path("<int:pk>/receber/", views.Receber.as_view(modulo=m), name=f"{slug}_receber"),
        path("<int:pk>/concluir/", views.Concluir.as_view(modulo=m), name=f"{slug}_concluir"),
        path("<int:pk>/pagar/", views.Pagar.as_view(modulo=m), name=f"{slug}_pagar"),
        path("<int:pk>/desfazer-pagamento/", views.DesfazerPagamento.as_view(modulo=m), name=f"{slug}_desfazer_pagamento"),
        path("<int:pk>/reabrir-servico/", views.ReabrirServico.as_view(modulo=m), name=f"{slug}_reabrir_servico"),
        path("cliente/<int:cliente_pk>/receber-tudo/", views.ReceberTudo.as_view(modulo=m), name=f"{slug}_receber_tudo"),
    ]
