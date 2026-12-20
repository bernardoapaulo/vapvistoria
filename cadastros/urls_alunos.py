from django.urls import include, path

from . import views, views_certificado, views_turmas
from .crud import rotas_crud

rotas_turmas = rotas_crud(
    "turma", views_turmas.TurmaLista, views_turmas.TurmaDetalhe,
    views_turmas.TurmaCriar, views_turmas.TurmaEditar, views_turmas.TurmaExcluir,
) + [
    path("<int:pk>/adicionar-aluno/", views_turmas.TurmaAlunoAdicionar.as_view(), name="turma_aluno_adicionar"),
    path("<int:pk>/mover-aluno/<int:aluno_pk>/", views_turmas.TurmaAlunoMover.as_view(), name="turma_aluno_mover"),
    path("<int:pk>/situacao/", views_turmas.TurmaSituacaoEmLote.as_view(), name="turma_situacao_lote"),
    path("<int:pk>/lista-de-presenca/", views_turmas.TurmaListaPresenca.as_view(), name="turma_lista_presenca"),
    path("<int:pk>/oficio-de-aprovados/", views_turmas.TurmaOficioAprovados.as_view(), name="turma_oficio_aprovados"),
]

# Tudo sob /cursos/: o módulo "cursos" da central de acesso cobre Turmas, Alunos, certificados, comprovantes e listas em PDF.
urlpatterns = [
    path("turmas/", include(rotas_turmas)),
    path("exportar/", views.AlunoExportar.as_view(), name="aluno_exportar"),
    path("filtro-cpf/", views.AlunoFiltroCpf.as_view(), name="aluno_filtro_cpf"),
] + rotas_crud(
    "aluno", views.AlunoLista, views.AlunoDetalhe,
    views.AlunoCriar, views.AlunoEditar, views.AlunoExcluir,
) + [
    path("<int:pk>/documento/<str:campo>/", views.AlunoDocumento.as_view(), name="aluno_documento"),
    path("<int:pk>/certificado/", views.CertificadoAnexar.as_view(), name="aluno_certificado_anexar"),
    path("<int:pk>/certificado/gerar/", views_certificado.CertificadoGerar.as_view(), name="aluno_certificado_gerar"),
    path("<int:pk>/certificado/remover/", views.CertificadoRemover.as_view(), name="aluno_certificado_remover"),
    path("<int:pk>/certificado/baixar/", views.CertificadoBaixar.as_view(), name="aluno_certificado_baixar"),
    path("<int:pk>/comprovante/", views.ComprovanteAnexar.as_view(), name="aluno_comprovante_anexar"),
    path("<int:pk>/comprovante/remover/", views.ComprovanteRemover.as_view(), name="aluno_comprovante_remover"),
    path("<int:pk>/comprovante/baixar/", views.ComprovanteBaixar.as_view(), name="aluno_comprovante_baixar"),
]
