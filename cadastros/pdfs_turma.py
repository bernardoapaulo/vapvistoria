"""
PDFs da turma com ReportLab (Python puro: funciona na Vercel e no Render, sem pacotes do sistema).

- Lista de presença: A4 paisagem, cabeçalho da empresa em TODAS as páginas, "Página X de Y", assinatura do instrutor no fim.
- Ofício de aprovados: A4 retrato, papel timbrado. CPF e identidade chegam JÁ mascarados (ver cursos.py): o PDF nunca
  recebe o dado completo.

Os arquivos são gerados na hora e devolvidos pela view; nada é gravado em pasta.
"""
from io import BytesIO
from xml.sax.saxutils import escape

from PIL import Image as ImagemPIL
from django.conf import settings
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfgen import canvas as pdfcanvas
from reportlab.platypus import (BaseDocTemplate, Frame, Image, KeepTogether, PageTemplate, Paragraph, Spacer, Table,
                                TableStyle)

from . import cursos

BASE = ParagraphStyle("base", fontName="Helvetica", fontSize=10, leading=13, alignment=TA_LEFT)
CELULA = ParagraphStyle("celula", parent=BASE, fontSize=9.5, leading=12)
CELULA_CENTRO = ParagraphStyle("celula_centro", parent=CELULA, alignment=TA_CENTER)
CABECALHO = ParagraphStyle("cabecalho", parent=CELULA, fontName="Helvetica-Bold", fontSize=9)
CABECALHO_CENTRO = ParagraphStyle("cabecalho_centro", parent=CABECALHO, alignment=TA_CENTER)
CORPO = ParagraphStyle("corpo", parent=BASE, fontSize=11, leading=17, alignment=TA_JUSTIFY)
DIREITA = ParagraphStyle("direita", parent=BASE, fontSize=11, alignment=TA_RIGHT)
TITULO = ParagraphStyle("titulo", parent=BASE, fontName="Helvetica-Bold", fontSize=15, leading=20, alignment=TA_CENTER)
CENTRO = ParagraphStyle("centro", parent=BASE, fontSize=11, alignment=TA_CENTER)
CINZA = colors.HexColor("#555555")
LINHA = colors.HexColor("#777777")


def _p(texto, estilo=BASE):
    return Paragraph(escape(texto or ""), estilo)


def empresa_de(cfg):
    return {"razao_social": cfg.razao_social, "cnpj": cfg.cnpj, "endereco": cfg.endereco, "cidade": cfg.cidade}


def _imagem_logo(cfg, altura):
    if cfg.logo:
        fonte = BytesIO(bytes(cfg.logo))
    else:
        fonte = settings.BASE_DIR / "static" / "img" / "logo-vap.png"
    with ImagemPIL.open(fonte) as imagem:
        largura, alto = imagem.size
    if cfg.logo:
        fonte.seek(0)
    return Image(fonte, width=altura * largura / alto, height=altura)


class _CanvasNumerado(pdfcanvas.Canvas):
    """Dois passos para saber o total de páginas ("Página X de Y")."""

    def __init__(self, *args, rodape_esquerdo="", **kwargs):
        super().__init__(*args, **kwargs)
        self._paginas = []
        self.rodape_esquerdo = rodape_esquerdo

    def showPage(self):
        self._paginas.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._paginas)
        for estado in self._paginas:
            self.__dict__.update(estado)
            self.setFont("Helvetica", 8)
            self.setFillColor(CINZA)
            largura, _ = self._pagesize
            self.drawString(1.5 * cm, 1.0 * cm, self.rodape_esquerdo)
            self.drawRightString(largura - 1.5 * cm, 1.0 * cm, f"Página {self._pageNumber} de {total}")
            super().showPage()
        super().save()


def _fabrica_canvas(rodape):
    def criar(*args, **kwargs):
        return _CanvasNumerado(*args, rodape_esquerdo=rodape, **kwargs)
    return criar


# ---------- Lista de presença ----------
def gerar_lista_presenca(turma, alunos, dia, cfg, emitido_em):
    """PDF A4 paisagem. `alunos` já vem filtrado (sem cancelados) e em ordem alfabética."""
    pagina = landscape(A4)
    margem = 1.5 * cm
    topo = 4.3 * cm
    empresa = empresa_de(cfg)
    curso = cursos.nome_curto_do_curso(turma)
    total = len(alunos)
    logo = _imagem_logo(cfg, 1.7 * cm)

    def cabecalho(canvas, doc):
        canvas.saveState()
        largura, altura = pagina
        logo.drawOn(canvas, margem, altura - 0.9 * cm - 1.7 * cm)
        x = margem + logo.drawWidth + 0.5 * cm
        y = altura - 1.35 * cm
        canvas.setFillColor(colors.black)
        canvas.setFont("Helvetica-Bold", 11)
        canvas.drawString(x, y, empresa["razao_social"])
        canvas.setFont("Helvetica", 9)
        canvas.drawString(x, y - 0.5 * cm, f"CNPJ: {empresa['cnpj']}")
        canvas.drawString(x, y - 0.95 * cm, empresa["endereco"])
        base = altura - 3.0 * cm
        canvas.setStrokeColor(LINHA)
        canvas.setLineWidth(1.2)
        canvas.line(margem, base, largura - margem, base)
        canvas.setFillColor(colors.black)
        canvas.setFont("Helvetica-Bold", 14)
        canvas.drawString(margem, base - 0.75 * cm, f"Lista de Presença ({total})")
        canvas.setFont("Helvetica", 10)
        canvas.drawRightString(largura - margem, base - 0.75 * cm, f"{curso} - {dia:%d/%m/%Y}")
        canvas.restoreState()

    buffer = BytesIO()
    doc = BaseDocTemplate(buffer, pagesize=pagina, leftMargin=margem, rightMargin=margem, topMargin=topo, bottomMargin=1.6 * cm,
                          title=f"Lista de presença - {turma.nome}", author=empresa["razao_social"])
    moldura = Frame(margem, 1.6 * cm, pagina[0] - 2 * margem, pagina[1] - topo - 1.6 * cm, id="corpo",
                    leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id="lista", frames=[moldura], onPage=cabecalho)])

    larguras = [1.2 * cm, 7.4 * cm, 4.7 * cm, 3.7 * cm, pagina[0] - 2 * margem - 17.0 * cm]
    linhas = [[_p("Nº", CABECALHO_CENTRO), _p("Nome completo", CABECALHO), _p("Empresa", CABECALHO),
               _p("CPF", CABECALHO), _p("Assinatura", CABECALHO)]]
    for n, a in enumerate(alunos, 1):
        linhas.append([_p(str(n), CELULA_CENTRO), _p(a.nome, CELULA), _p(a.empresa, CELULA), _p(a.cpf or "", CELULA), ""])
    if not alunos:
        linhas.append([_p("", CELULA), _p("Nenhum aluno ativo nesta turma.", CELULA), "", "", ""])
    tabela = Table(linhas, colWidths=larguras, repeatRows=1, splitByRow=1)
    tabela.setStyle(TableStyle([
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.black),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINHA),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 1), (-1, -1), 0.4 * cm), ("BOTTOMPADDING", (0, 1), (-1, -1), 0.4 * cm),
        ("TOPPADDING", (0, 0), (-1, 0), 4), ("BOTTOMPADDING", (0, 0), (-1, 0), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]))
    instrutor = [Spacer(1, 1.6 * cm),
                 Table([[""]], colWidths=[8 * cm], rowHeights=[1], hAlign="LEFT",
                       style=[("LINEABOVE", (0, 0), (-1, 0), 0.8, colors.black)]),
                 _p(turma.instrutor.strip() or cfg.instrutor_nome, ParagraphStyle("i1", parent=BASE, fontName="Helvetica-Bold")),
                 _p(cfg.instrutor_cargo, BASE)]
    elementos = [tabela, KeepTogether(instrutor)]
    doc.build(elementos, canvasmaker=_fabrica_canvas(f"Emitido em {emitido_em:%d/%m/%Y %H:%M}"))
    return buffer.getvalue()


# ---------- Ofício de aprovados ----------
def linhas_do_oficio(alunos):
    """Dados do ofício já MASCARADOS: [(nº, nome, identidade, cpf)]. É a única forma de os dados chegarem ao PDF."""
    return [(n, a.nome, cursos.mascarar_identidade(a.identidade, a.identidade_orgao), cursos.mascarar_cpf(a.cpf))
            for n, a in enumerate(alunos, 1)]


def gerar_oficio_aprovados(turma, alunos, data_emissao, cfg, emitido_em):
    """PDF A4 retrato no estilo de ofício. `alunos`: apenas Aprovados."""
    margem = 2 * cm
    pagina = A4
    empresa = empresa_de(cfg)
    datas = cursos.datas_da_turma(turma)
    logo = _imagem_logo(cfg, 2.2 * cm)

    buffer = BytesIO()
    doc = BaseDocTemplate(buffer, pagesize=pagina, leftMargin=margem, rightMargin=margem, topMargin=1.6 * cm,
                          bottomMargin=2 * cm, title=f"Ofício de aprovados - {turma.nome}", author=empresa["razao_social"])
    moldura = Frame(margem, 2 * cm, pagina[0] - 2 * margem, pagina[1] - 3.6 * cm, id="corpo")
    doc.addPageTemplates([PageTemplate(id="oficio", frames=[moldura])])

    texto_empresa = [_p(empresa["razao_social"], ParagraphStyle("e1", parent=BASE, fontName="Helvetica-Bold", fontSize=10.5)),
                     _p(f"CNPJ: {empresa['cnpj']}"), _p(empresa["endereco"])]
    topo = Table([[logo, texto_empresa]], colWidths=[logo.drawWidth + 0.6 * cm, None], hAlign="LEFT")
    topo.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))

    cidade = empresa["cidade"].strip()
    data_texto = cursos.data_por_extenso(data_emissao)
    local_data = f"{cidade} {data_texto}" if "," in cidade else (f"{cidade}, {data_texto}" if cidade else data_texto)
    paragrafo = cursos.texto_do_oficio(cfg.texto_oficio, cfg.texto_resolucao, turma, datas)

    dados = linhas_do_oficio(alunos)
    periodo = f"{cursos.periodo_curto(datas)}\n{cursos.sigla_do_curso(turma)}".strip()
    cabecalho = [_p("PERÍODO", CABECALHO_CENTRO), _p("ALUNO", CABECALHO_CENTRO), "", _p("IDENTIDADE", CABECALHO_CENTRO),
                 _p("CPF", CABECALHO_CENTRO)]
    linhas = [cabecalho]
    for n, nome, identidade, cpf in dados:
        linhas.append(["", _p(str(n), CELULA_CENTRO), _p(nome, CELULA), _p(identidade, CELULA), _p(cpf, CELULA_CENTRO)])
    if not dados:
        linhas.append(["", "", _p("Nenhum aluno aprovado nesta turma.", CELULA), "", ""])
    celula_periodo = Paragraph(escape(cursos.periodo_curto(datas)) + "<br/>" + escape(cursos.sigla_do_curso(turma)),
                               ParagraphStyle("per", parent=CELULA_CENTRO, fontSize=8.5, leading=11))
    linhas[1][0] = celula_periodo
    larguras = [2.7 * cm, 0.8 * cm, 7.0 * cm, 3.4 * cm, pagina[0] - 2 * margem - 13.9 * cm]
    tabela = Table(linhas, colWidths=larguras, repeatRows=1, splitByRow=1)
    estilo = [
        ("GRID", (0, 0), (-1, -1), 0.4, LINHA),
        ("SPAN", (1, 0), (2, 0)),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F2F2F2")),
    ]
    if len(dados) > 1:
        estilo.append(("SPAN", (0, 1), (0, len(dados))))     # Período mesclado em todas as linhas de alunos
    tabela.setStyle(TableStyle(estilo))

    assinatura = [Spacer(1, 1.8 * cm),
                  Table([[""]], colWidths=[7 * cm], rowHeights=[1], hAlign="CENTER",
                        style=[("LINEABOVE", (0, 0), (-1, 0), 0.8, colors.black)]),
                  _p(turma.instrutor.strip() or cfg.instrutor_nome, ParagraphStyle("a1", parent=CENTRO, fontName="Helvetica-Bold")),
                  _p(cfg.instrutor_cargo, CENTRO)]
    elementos = [
        topo, Spacer(1, 1.2 * cm), _p(local_data, DIREITA), Spacer(1, 1.2 * cm),
        _p(cursos.titulo_do_curso(turma), TITULO), Spacer(1, 1 * cm),
        _p(paragrafo, CORPO), Spacer(1, 0.9 * cm),
        tabela, Spacer(1, 1.4 * cm),
        KeepTogether([_p("Nos termos,", CORPO), Spacer(1, 0.5 * cm), _p("Pede deferimento.", CORPO), *assinatura]),
    ]
    doc.build(elementos, canvasmaker=_fabrica_canvas(f"Emitido em {emitido_em:%d/%m/%Y %H:%M}"))
    return buffer.getvalue()
