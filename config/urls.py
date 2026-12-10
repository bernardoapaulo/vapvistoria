from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

from servicos_rapidos.urls import rotas

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("contas.urls")),
    path("clientes/", include("cadastros.urls_clientes")),
    path("cursos/", include("cadastros.urls_alunos")),
    # A aba "Alunos" virou "Cursos": os endereços antigos continuam funcionando (redirecionam, com a busca e os filtros)
    path("alunos/", RedirectView.as_view(url="/cursos/", permanent=True, query_string=True)),
    path("alunos/<path:resto>", RedirectView.as_view(url="/cursos/%(resto)s", permanent=True, query_string=True)),
    path("veiculos/", include("cadastros.urls_veiculos")),
    path("servicos/", include("servicos.urls")),
    path("atendimentos/", include("atendimentos.urls")),
    path("agenda/", include("agenda.urls")),
    path("dashboard/", include("dashboard.urls")),
    path("financeiro/", include("financeiro.urls")),
    path("vip/", include("vip_preparacao.urls")),
    path("regravacoes/", include("regravacoes.urls")),
    path("repasse-servicos/", include("repasse.urls")),
    path("consultas/", include(rotas("consultas"))),
    path("vistoria-cautelar/", include(rotas("vistoria_cautelar"))),
]
