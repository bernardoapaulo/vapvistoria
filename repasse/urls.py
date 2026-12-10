from django.urls import path

from . import views

urlpatterns = [
    path("", views.Lista.as_view(), name="repasse_lista"),
    path("csv/", views.ExportarCsv.as_view(), name="repasse_csv"),
    path("pdf/", views.ExportarPdf.as_view(), name="repasse_pdf"),
    path("configuracao/", views.Configuracao.as_view(), name="repasse_configuracao"),
]
