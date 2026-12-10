"""CSV e PDF da lista filtrada, para conferir com a empresa terceirizada. SEM dados pessoais do cliente."""
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from dashboard.exportacao import numero_br, resposta_csv, texto_seguro
from financeiro.dinheiro import reais

from .regras import rotulo_situacao_repasse

CABECALHO = ["Placa", "Data", "Serviço", "Valor recebido (R$)", "Valor VAP (R$)", "Total a repassar (R$)", "Situação do repasse"]


def _linhas(qs):
    for a in qs:
        yield [a.veiculo.placa if a.veiculo_id else "", f"{a.data_atendimento:%d/%m/%Y}", a.tipo_servico.nome,
               a.valor_pago, a.valor_vap, a.a_repassar_total, rotulo_situacao_repasse(a.situacao_repasse)]


def csv_repasse(qs, totais):
    resposta, w = resposta_csv("repasse-servicos.csv")
    w.writerow(CABECALHO)
    for placa, data, servico, recebido, vap, repassar, situacao in _linhas(qs):
        w.writerow([texto_seguro(placa), data, texto_seguro(servico), numero_br(recebido), numero_br(vap), numero_br(repassar), situacao])
    w.writerow(["Total", "", "", numero_br(totais["recebido"]), numero_br(totais["vap"]), numero_br(totais["a_repassar"]), ""])
    return resposta


def pdf_repasse(qs, totais, empresa="", percentual=None, filtro_texto=""):
    saida = BytesIO()
    doc = SimpleDocTemplate(saida, pagesize=landscape(A4), leftMargin=1.5 * cm, rightMargin=1.5 * cm,
                            topMargin=1.5 * cm, bottomMargin=1.5 * cm, title="Repasse Serviços", author="VAP Vistoria")
    estilos = getSampleStyleSheet()
    pequeno = ParagraphStyle("p", parent=estilos["Normal"], fontSize=8.5, leading=11)
    elementos = [Paragraph("Repasse Serviços — pequenos reparos", estilos["Title"])]
    destino = f" para <b>{escape(empresa)}</b>" if empresa else ""
    regra = f" Percentual da VAP: {percentual}%." if percentual is not None else ""
    elementos.append(Paragraph(f"Conferência do repasse{destino}.{regra} {escape(filtro_texto)}", pequeno))
    elementos.append(Spacer(1, 0.4 * cm))
    dados = [CABECALHO[:3] + ["Valor recebido", "Valor VAP", "Total a repassar", "Situação do repasse"]]
    for placa, data, servico, recebido, vap, repassar, situacao in _linhas(qs):
        dados.append([placa, data, Paragraph(escape(servico), pequeno), reais(recebido), reais(vap), reais(repassar),
                      Paragraph(escape(situacao), pequeno)])
    dados.append(["Total", "", "", reais(totais["recebido"]), reais(totais["vap"]), reais(totais["a_repassar"]), ""])
    tabela = Table(dados, repeatRows=1, colWidths=[2.6 * cm, 2.4 * cm, 6 * cm, 3.2 * cm, 3 * cm, 3.4 * cm, 5.4 * cm])
    tabela.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E6EAEE")),
        ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#999999")), ("LINEABOVE", (0, -1), (-1, -1), 1, colors.black),
        ("ALIGN", (3, 0), (5, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    elementos.append(tabela)
    doc.build(elementos)
    return saida.getvalue()
