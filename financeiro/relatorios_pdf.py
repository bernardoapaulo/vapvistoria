"""
Desenho dos PDFs do Financeiro (ReportLab). Aqui não se calcula nada: recebe as seções já montadas
(financeiro/relatorios.py) e escreve cabeçalho da empresa, índice, tabelas, gráfico e "Página X de Y".
"""
from dataclasses import dataclass, field
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.charts.legends import Legend
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.pdfgen import canvas as canvas_rl
from reportlab.platypus import CondPageBreak, LongTable, PageBreak, Paragraph, SimpleDocTemplate, Spacer, TableStyle
from reportlab.platypus.tableofcontents import TableOfContents

from regravacoes.documentos.pdf import _logo

MARGEM = 1.5 * cm
_base = getSampleStyleSheet()
NORMAL = ParagraphStyle("rn", parent=_base["Normal"], fontSize=8.5, leading=11)
DIREITA = ParagraphStyle("rd", parent=NORMAL, alignment=TA_RIGHT)
CENTRO = ParagraphStyle("rc", parent=NORMAL, alignment=TA_CENTER)
NEGRITO = ParagraphStyle("rb", parent=NORMAL, fontName="Helvetica-Bold")
NEGRITO_D = ParagraphStyle("rbd", parent=NEGRITO, alignment=TA_RIGHT)
TITULO = ParagraphStyle("rt", parent=_base["Title"], fontSize=16, leading=20)
SECAO = ParagraphStyle("rs", parent=_base["Heading2"], fontSize=12.5, leading=16, spaceBefore=4, spaceAfter=4)
BLOCO = ParagraphStyle("rbl", parent=NEGRITO, fontSize=9.5, leading=13, spaceBefore=6, spaceAfter=2, keepWithNext=1)
# Tabela longa: o título não "prende" a tabela inteira (senão a primeira página fica vazia); só pede espaço para o começo dela.
BLOCO_LONGO = ParagraphStyle("rbll", parent=BLOCO, keepWithNext=0)


# ---------- O que uma seção pode conter ----------
@dataclass
class Tabela:
    titulo: str
    cabecalho: list                      # [(texto, peso_da_largura, alinhar_a_direita)]
    linhas: list                         # listas de textos já formatados
    totais: list = field(default_factory=list)   # linhas em destaque no fim
    vazio: str = "Nenhum registro."
    destaques: tuple = ()                # índices de linhas (subtotais) em negrito


@dataclass
class Grafico:
    titulo: str
    rotulos: list
    series: list                         # [(nome, [números], "#cor")]


@dataclass
class Aviso:
    texto: str


@dataclass
class Secao:
    titulo: str
    elementos: list
    nota: str = ""                       # ex.: "Posição em 17/12/2026"


def canvas_numerado(rodape):
    class Numerado(canvas_rl.Canvas):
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
                largura = self._pagesize[0]
                self.setFont("Helvetica", 7.5)
                self.setFillColor(colors.HexColor("#444444"))
                self.drawString(MARGEM, 1.0 * cm, rodape)
                self.drawRightString(largura - MARGEM, 1.0 * cm, f"Página {self._pageNumber} de {total}")
                super().showPage()
            super().save()

    return Numerado


class _Documento(SimpleDocTemplate):
    """Anota no índice o título de cada seção."""

    def afterFlowable(self, flowable):
        if isinstance(flowable, Paragraph) and flowable.style.name == SECAO.name:
            self.notify("TOCEntry", (0, flowable.getPlainText(), self.page))


def _tabela(t, largura):
    soma = sum(p for _, p, _ in t.cabecalho) or 1
    larguras = [largura * p / soma for _, p, _ in t.cabecalho]
    direita = [d for _, _, d in t.cabecalho]

    denso = len(t.cabecalho) >= 9                      # muitas colunas (ex.: com placa, marca e modelo): letra e margens menores
    est = {k: ParagraphStyle(f"{e.name}d", parent=e, fontSize=7, leading=9) if denso else e
           for k, e in (("n", NORMAL), ("d", DIREITA), ("b", NEGRITO), ("bd", NEGRITO_D))}

    def celula(texto, i, destaque=False):
        estilo = (est["bd"] if direita[i] else est["b"]) if destaque else (est["d"] if direita[i] else est["n"])
        return Paragraph(escape(str(texto)), estilo)

    dados = [[celula(nome, i, True) for i, (nome, _, _) in enumerate(t.cabecalho)]]
    dados += [[celula(v, i, n in t.destaques) for i, v in enumerate(linha)] for n, linha in enumerate(t.linhas)]
    if not t.linhas:
        dados.append([Paragraph(escape(t.vazio), NORMAL)] + [""] * (len(t.cabecalho) - 1))
    primeira_total = len(dados)
    dados += [[celula(v, i, True) for i, v in enumerate(linha)] for linha in t.totais]
    estilo = [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E6EAEE")), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
              ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#999999"))]
    if not t.linhas:
        estilo.append(("SPAN", (0, 1), (-1, 1)))
    if t.totais:
        estilo.append(("LINEABOVE", (0, primeira_total), (-1, primeira_total), 1, colors.black))
    if denso:
        estilo += [("LEFTPADDING", (0, 0), (-1, -1), 2.5), ("RIGHTPADDING", (0, 0), (-1, -1), 2.5)]
    tabela = LongTable(dados, colWidths=larguras, repeatRows=1)        # cabeçalho repetido; linha não se parte
    tabela.setStyle(TableStyle(estilo))
    return tabela


def _grafico(g, largura):
    if not any(v for _, valores, _ in g.series for v in valores):
        return Paragraph("Sem valores no período.", NORMAL)
    desenho = Drawing(largura, 5.6 * cm)
    barras = VerticalBarChart()
    barras.x, barras.y, barras.width, barras.height = 1.7 * cm, 0.8 * cm, largura - 2 * cm, 4 * cm
    barras.data = [[float(v) for v in valores] for _, valores, _ in g.series]
    barras.categoryAxis.categoryNames = g.rotulos
    barras.categoryAxis.labels.fontSize = 6.5
    barras.valueAxis.labels.fontSize = 6.5
    barras.valueAxis.valueMin = min(0, min((min(d) for d in barras.data if d), default=0))
    barras.valueAxis.labelTextFormat = lambda v: f"{v:,.0f}".replace(",", ".")
    for i, (_, _, cor) in enumerate(g.series):
        barras.bars[i].fillColor = colors.HexColor(cor)
        barras.bars[i].strokeColor = None
    legenda = Legend()
    legenda.x, legenda.y = 1.7 * cm, 5.4 * cm
    legenda.fontSize, legenda.alignment, legenda.columnMaximum = 7, "right", 1
    legenda.colorNamePairs = [(colors.HexColor(cor), nome) for nome, _, cor in g.series]
    desenho.add(barras)
    desenho.add(legenda)
    return desenho


def gerar(secoes, *, empresa, logo, titulo, periodo_texto, filtros_texto, emitido_em, emitido_por, paisagem,
          avisos=(), com_indice=False):
    pagina = landscape(A4) if paisagem else A4
    saida = BytesIO()
    doc = _Documento(saida, pagesize=pagina, leftMargin=MARGEM, rightMargin=MARGEM, topMargin=1.4 * cm,
                     bottomMargin=1.8 * cm, title=titulo, author=empresa.get("razao_social") or "VAP Vistoria")
    largura = pagina[0] - 2 * MARGEM
    el = [_logo(logo), Spacer(1, 0.15 * cm)]
    linha_empresa = " · ".join(x for x in (empresa.get("razao_social"),
                                           f"CNPJ {empresa['cnpj']}" if empresa.get("cnpj") else "") if x)
    for texto in (linha_empresa, empresa.get("endereco"), empresa.get("contato")):
        if texto:
            el.append(Paragraph(escape(texto), CENTRO))
    el += [Spacer(1, 0.2 * cm), Paragraph(escape(titulo), TITULO)]
    if periodo_texto:
        el.append(Paragraph(f"<b>Período:</b> {escape(periodo_texto)}", CENTRO))
    el.append(Paragraph(f"<b>Filtros:</b> {escape(filtros_texto or 'nenhum')}", CENTRO))
    el.append(Paragraph(f"<b>Emitido em:</b> {emitido_em:%d/%m/%Y %H:%M} por {escape(emitido_por)}", CENTRO))
    for aviso in avisos:
        el.append(Paragraph(f"<b>{escape(aviso)}</b>", CENTRO))
    el.append(Spacer(1, 0.4 * cm))
    if com_indice:
        indice = TableOfContents()
        indice.levelStyles = [ParagraphStyle("toc", parent=NORMAL, fontSize=10, leading=15)]
        el += [Paragraph("Índice", BLOCO), indice]
    for n, secao in enumerate(secoes):
        if com_indice:
            el.append(PageBreak())
        el.append(Paragraph(escape(secao.titulo), SECAO))
        if secao.nota:
            el.append(Paragraph(escape(secao.nota), NORMAL))
        for item in secao.elementos:
            if isinstance(item, Tabela):
                longa = len(item.linhas) > 12
                if item.titulo:
                    if longa:
                        el.append(CondPageBreak(4 * cm))
                    el.append(Paragraph(escape(item.titulo), BLOCO_LONGO if longa else BLOCO))
                el.append(_tabela(item, largura))
            elif isinstance(item, Grafico):
                el += [Paragraph(escape(item.titulo), BLOCO), _grafico(item, largura)]
            elif isinstance(item, Aviso):
                el += [Spacer(1, 0.15 * cm), Paragraph(escape(item.texto), NORMAL)]
        if not com_indice:                       # com índice há quebra de página: o espaço criaria folha em branco
            el.append(Spacer(1, 0.3 * cm))
    rodape = f"{empresa.get('razao_social') or 'VAP Vistoria'} · emitido em {emitido_em:%d/%m/%Y %H:%M}"
    construir = doc.multiBuild if com_indice else doc.build
    construir(el, canvasmaker=canvas_numerado(rodape))
    return saida.getvalue()
