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


# ---------- PDF "Repasse de serviços" agrupado por placa ----------
def pdf_por_placa(grupos, totais, empresa, logo, periodo_texto, emitido_em, filtro_texto=""):
    """
    Documento A4: cabeçalho da empresa (logo, razão social, CNPJ, endereço), título, período e data de emissão; resumo
    com uma linha por placa; um bloco por placa (serviços e subtotal, sem separar o bloco se couber na página); total
    geral; "Página X de Y". Sem dados pessoais de cliente.
    """
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4 as PAGINA
    from reportlab.pdfgen import canvas as canvas_rl
    from reportlab.platypus import KeepTogether

    from regravacoes.documentos.pdf import _logo

    estilos = getSampleStyleSheet()
    normal = ParagraphStyle("n", parent=estilos["Normal"], fontSize=9, leading=12)
    pequeno = ParagraphStyle("pq", parent=normal, fontSize=8, leading=10)
    centro = ParagraphStyle("c", parent=normal, alignment=TA_CENTER)
    titulo = ParagraphStyle("t", parent=estilos["Title"], fontSize=18, leading=22)
    h2 = ParagraphStyle("h2", parent=normal, fontName="Helvetica-Bold", fontSize=10.5, leading=14, spaceBefore=6)

    class NumeradoCanvas(canvas_rl.Canvas):
        """Guarda as páginas e escreve "Página X de Y" no fim, quando o total já é conhecido."""
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._paginas = []

        def showPage(self):
            self._paginas.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._paginas)
            for estado in self._paginas:
                self.__dict__.update(estado)
                self.setFont("Helvetica", 7.5)
                self.setFillColor(colors.HexColor("#444444"))
                self.drawString(1.8 * cm, 1.1 * cm, f"{empresa.get('razao_social', '')} · emitido em {emitido_em:%d/%m/%Y %H:%M}")
                self.drawRightString(PAGINA[0] - 1.8 * cm, 1.1 * cm, f"Página {self._pageNumber} de {total}")
                super().showPage()
            super().save()

    saida = BytesIO()
    doc = SimpleDocTemplate(saida, pagesize=PAGINA, leftMargin=1.8 * cm, rightMargin=1.8 * cm, topMargin=1.5 * cm,
                            bottomMargin=1.9 * cm, title="Repasse de serviços", author=empresa.get("razao_social", "VAP Vistoria"))
    el = [_logo(logo), Spacer(1, 0.2 * cm)]
    dados_empresa = " · ".join(x for x in (empresa.get("razao_social"), f"CNPJ {empresa['cnpj']}" if empresa.get("cnpj") else "") if x)
    if dados_empresa:
        el.append(Paragraph(escape(dados_empresa), centro))
    if empresa.get("endereco"):
        el.append(Paragraph(escape(empresa["endereco"]), centro))
    if empresa.get("contato"):
        el.append(Paragraph(escape(empresa["contato"]), centro))
    el += [Spacer(1, 0.3 * cm), Paragraph("Repasse de serviços", titulo),
           Paragraph(f"<b>Período:</b> {escape(periodo_texto)} &nbsp;&nbsp; <b>Emitido em:</b> {emitido_em:%d/%m/%Y}"
                     + (f"<br/>{escape(filtro_texto)}" if filtro_texto else ""), centro), Spacer(1, 0.4 * cm)]

    cab = ["Placa", "Veículo", "Serv.", "Recebido", "VAP", "A repassar", "Repasse"]
    resumo = [cab] + [[g.placa, Paragraph(escape(g.veiculo_texto), pequeno), g.quantidade, reais(g.recebido), reais(g.vap),
                       reais(g.a_repassar), Paragraph(escape(g.situacao_repasse_texto), pequeno)] for g in grupos]
    resumo.append(["Total", "", totais["servicos"], reais(totais["recebido"]), reais(totais["vap"]), reais(totais["a_repassar"]), ""])
    estilo_tab = [("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                  ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E6EAEE")),
                  ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#999999")), ("LINEABOVE", (0, -1), (-1, -1), 1, colors.black),
                  ("ALIGN", (2, 0), (5, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]
    t = Table(resumo, repeatRows=1, colWidths=[2.2 * cm, 3.6 * cm, 1.2 * cm, 2.4 * cm, 2.2 * cm, 2.4 * cm, 3 * cm])
    t.setStyle(TableStyle(estilo_tab))
    el += [Paragraph("Resumo por placa", h2), t, Spacer(1, 0.5 * cm), Paragraph("Detalhe por placa", h2)]

    for g in grupos:
        linhas = [["Data", "Serviço", "Recebido", "VAP", "A repassar", "Repasse"]]
        for a in g.servicos:
            linhas.append([f"{a.data_atendimento:%d/%m/%Y}", Paragraph(escape(a.tipo_servico.nome), pequeno), reais(a.valor_pago),
                           reais(a.valor_vap), reais(a.a_repassar_total), Paragraph(escape(rotulo_situacao_repasse(a.situacao_repasse)), pequeno)])
        linhas.append(["Subtotal", "", reais(g.recebido), reais(g.vap), reais(g.a_repassar), ""])
        tb = Table(linhas, repeatRows=1, colWidths=[2.2 * cm, 5.2 * cm, 2.4 * cm, 2.2 * cm, 2.4 * cm, 2.6 * cm])
        tb.setStyle(TableStyle([("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                                ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F1F3F5")),
                                ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#BBBBBB")),
                                ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.black), ("ALIGN", (2, 0), (4, -1), "RIGHT"),
                                ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
        el.append(KeepTogether([Paragraph(f"<b>{escape(g.placa)}</b> — {escape(g.veiculo_texto)} · {g.quantidade} serviço(s)", normal), tb,
                                Spacer(1, 0.35 * cm)]))
    el += [Spacer(1, 0.2 * cm), Paragraph(
        f"<b>Total geral:</b> recebido {reais(totais['recebido'])} · VAP {reais(totais['vap'])} · a repassar {reais(totais['a_repassar'])}", normal)]
    doc.build(el, canvasmaker=NumeradoCanvas)
    return saida.getvalue()
