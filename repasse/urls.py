from django.urls import path

from . import views

urlpatterns = [
    path("", views.Lista.as_view(), name="repasse_lista"),
    path("csv/", views.ExportarCsv.as_view(), name="repasse_csv"),
    path("pdf/", views.ExportarPdf.as_view(), name="repasse_pdf"),
    path("pdf/selecionados/", views.PdfSelecionados.as_view(), name="repasse_pdf_selecionados"),
    path("repassar-placas/", views.RepassarPlacas.as_view(), name="repasse_repassar_placas"),
    path("configuracao/", views.Configuracao.as_view(), name="repasse_configuracao"),
]
