from django.urls import include, path

from . import views, views_turmas
from .crud import rotas_crud

rotas_turmas = rotas_crud(
    "turma", views_turmas.TurmaLista, views_turmas.TurmaDetalhe,
    views_turmas.TurmaCriar, views_turmas.TurmaEditar, views_turmas.TurmaExcluir,
) + [
    path("<int:pk>/adicionar-aluno/", views_turmas.TurmaAlunoAdicionar.as_view(), name="turma_aluno_adicionar"),
    path("<int:pk>/mover-aluno/<int:aluno_pk>/", views_turmas.TurmaAlunoMover.as_view(), name="turma_aluno_mover"),
]

# Tudo sob /alunos/: o módulo "alunos" da central de acesso cobre Alunos, Turmas e certificados.
urlpatterns = [
    path("turmas/", include(rotas_turmas)),
    path("exportar/", views.AlunoExportar.as_view(), name="aluno_exportar"),
] + rotas_crud(
    "aluno", views.AlunoLista, views.AlunoDetalhe,
    views.AlunoCriar, views.AlunoEditar, views.AlunoExcluir,
) + [
    path("<int:pk>/documento/<str:campo>/", views.AlunoDocumento.as_view(), name="aluno_documento"),
    path("<int:pk>/certificado/", views.CertificadoAnexar.as_view(), name="aluno_certificado_anexar"),
    path("<int:pk>/certificado/remover/", views.CertificadoRemover.as_view(), name="aluno_certificado_remover"),
    path("<int:pk>/certificado/baixar/", views.CertificadoBaixar.as_view(), name="aluno_certificado_baixar"),
]
