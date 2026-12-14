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
    return {"razao_social": cfg.razao_social, "cnpj": cfg.cnpj, "endereco": cfg.endereco, "cidade": cfg.cidade,
            "contato": contato_de(cfg)}


def contato_de(cfg):
    """"Tel.: ... · E-mail: ..." (só o que estiver preenchido)."""
    partes = []
    if cfg.telefones.strip():
        partes.append(f"Tel.: {cfg.telefones.strip()}")
    if cfg.email.strip():
        partes.append(f"E-mail: {cfg.email.strip()}")
    return " · ".join(partes)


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
def _periodo_da_turma(turma, dia):
    if dia:
        return f"{dia:%d/%m/%Y}"
    fim = turma.data_termino
    if fim and fim != turma.data_inicio:
        return f"{turma.data_inicio:%d/%m/%Y} a {fim:%d/%m/%Y}"
    return f"{turma.data_inicio:%d/%m/%Y}"


def gerar_lista_presenca(turma, alunos, dia, cfg, emitido_em):
    """PDF A4 paisagem. `alunos` já vem filtrado (sem cancelados nem interessados) e em ordem alfabética.
    `dia` vazio: o cabeçalho traz o período da turma. Turma com mais de um curso ganha a coluna "Curso"."""
    pagina = landscape(A4)
    margem = 1.5 * cm
    empresa = empresa_de(cfg)
    lista_cursos = cursos.cursos_dos_alunos(alunos)
    misturada = len(lista_cursos) > 1 or (lista_cursos and any(not a.curso_id for a in alunos))
    total = len(alunos)
    logo = _imagem_logo(cfg, 1.7 * cm)
    largura_util = pagina[0] - 2 * margem
    titulo = _p(f"{turma.nome} · {_periodo_da_turma(turma, dia)}", ParagraphStyle(
        "tp", parent=BASE, fontName="Helvetica-Bold", fontSize=10.5, alignment=TA_RIGHT))
    linha_cursos = _p(" · ".join(c.nome.upper() for c in lista_cursos), ParagraphStyle(
        "tc", parent=BASE, fontSize=9.5, leading=12, alignment=TA_RIGHT))
    largura_titulo = largura_util - 7 * cm
    _, alto_titulo = titulo.wrap(largura_titulo, 4 * cm)
    _, alto_cursos = linha_cursos.wrap(largura_titulo, 6 * cm) if lista_cursos else (0, 0)
    topo = 3.5 * cm + max(alto_titulo + alto_cursos, 0.8 * cm) + 0.4 * cm

    def cabecalho(canvas, doc):
        canvas.saveState()
        largura, altura = pagina
        logo.drawOn(canvas, margem, altura - 0.9 * cm - 1.7 * cm)
        x = margem + logo.drawWidth + 0.5 * cm
        y = altura - 1.25 * cm
        canvas.setFillColor(colors.black)
        canvas.setFont("Helvetica-Bold", 11)
        canvas.drawString(x, y, empresa["razao_social"])
        canvas.setFont("Helvetica", 9)
        canvas.drawString(x, y - 0.45 * cm, f"CNPJ: {empresa['cnpj']}")
        canvas.drawString(x, y - 0.85 * cm, empresa["endereco"])
        canvas.drawString(x, y - 1.25 * cm, empresa["contato"])
        base = altura - 3.0 * cm
        canvas.setStrokeColor(LINHA)
        canvas.setLineWidth(1.2)
        canvas.line(margem, base, largura - margem, base)
        canvas.setFillColor(colors.black)
        canvas.setFont("Helvetica-Bold", 14)
        canvas.drawString(margem, base - 0.75 * cm, f"Lista de Presença ({total})")
        titulo.drawOn(canvas, largura - margem - largura_titulo, base - 0.3 * cm - alto_titulo)
        if lista_cursos:
            linha_cursos.drawOn(canvas, largura - margem - largura_titulo, base - 0.3 * cm - alto_titulo - alto_cursos)
        canvas.restoreState()

    buffer = BytesIO()
    doc = BaseDocTemplate(buffer, pagesize=pagina, leftMargin=margem, rightMargin=margem, topMargin=topo, bottomMargin=1.6 * cm,
                          title=f"Lista de presença - {turma.nome}", author=empresa["razao_social"])
    moldura = Frame(margem, 1.6 * cm, largura_util, pagina[1] - topo - 1.6 * cm, id="corpo",
                    leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id="lista", frames=[moldura], onPage=cabecalho)])

    titulos = ["Nº", "Nome completo", "Empresa", "CPF"] + (["Curso"] if misturada else []) + ["Assinatura"]
    fixas = [1.2 * cm, 6.4 * cm, 3.6 * cm, 3.0 * cm, 4.2 * cm] if misturada else [1.2 * cm, 7.4 * cm, 4.7 * cm, 3.7 * cm]
    larguras = fixas + [largura_util - sum(fixas)]
    linhas = [[_p(t, CABECALHO_CENTRO if t == "Nº" else CABECALHO) for t in titulos]]
    for n, a in enumerate(alunos, 1):
        linha = [_p(str(n), CELULA_CENTRO), _p(a.nome, CELULA), _p(a.empresa, CELULA), _p(a.cpf or "", CELULA)]
        if misturada:
            linha.append(_p(a.curso.nome if a.curso_id else cursos.SEM_CURSO, CELULA))
        linhas.append(linha + [""])
    if not alunos:
        linhas.append([_p("", CELULA), _p("Nenhum aluno ativo nesta turma.", CELULA)] + [""] * (len(titulos) - 2))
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


def gerar_oficio_aprovados(turma, alunos, data_emissao, cfg, emitido_em, horario_aulas="", horario_provas=""):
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
                     _p(f"CNPJ: {empresa['cnpj']}"), _p(empresa["endereco"]), _p(empresa["contato"])]
    topo = Table([[logo, texto_empresa]], colWidths=[logo.drawWidth + 0.6 * cm, None], hAlign="LEFT")
    topo.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))

    cidade = empresa["cidade"].strip()
    data_texto = cursos.data_por_extenso(data_emissao)
    local_data = f"{cidade} {data_texto}" if "," in cidade else (f"{cidade}, {data_texto}" if cidade else data_texto)
    lista_cursos = cursos.cursos_dos_alunos(alunos)
    paragrafo = cursos.texto_do_oficio(cfg.texto_oficio, cfg.texto_resolucao, lista_cursos, datas, horario_aulas, horario_provas)
    titulo = " E ".join(cursos.titulo_do_curso(c) for c in lista_cursos) or turma.nome.upper()

    # Um grupo por curso (alunos sem curso ficam num grupo próprio); a coluna Período é mesclada dentro do grupo.
    grupos = [(c, [a for a in alunos if a.curso_id == c.pk]) for c in lista_cursos]
    resto = [a for a in alunos if not a.curso_id]
    if resto:
        grupos.append((None, resto))
    misturada = len(grupos) > 1
    linhas = [[_p("PERÍODO", CABECALHO_CENTRO), _p("ALUNO", CABECALHO_CENTRO), "", _p("IDENTIDADE", CABECALHO_CENTRO),
               _p("CPF", CABECALHO_CENTRO)]]
    estilo = [
        ("GRID", (0, 0), (-1, -1), 0.4, LINHA),
        ("SPAN", (1, 0), (2, 0)),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F2F2F2")),
    ]
    estilo_periodo = ParagraphStyle("per", parent=CELULA_CENTRO, fontSize=8.5, leading=11)
    numero = 0
    for curso, do_grupo in grupos:
        if misturada:
            linha = len(linhas)
            linhas.append([_p(curso.nome if curso else cursos.SEM_CURSO, CABECALHO), "", "", "", ""])
            estilo.append(("SPAN", (0, linha), (-1, linha)))
        primeira = len(linhas)
        for _, nome, identidade, cpf in linhas_do_oficio(do_grupo):
            numero += 1
            linhas.append(["", _p(str(numero), CELULA_CENTRO), _p(nome, CELULA), _p(identidade, CELULA), _p(cpf, CELULA_CENTRO)])
        sigla = curso.sigla_curso if curso else ""
        linhas[primeira][0] = Paragraph(escape(cursos.periodo_curto(datas)) + "<br/>" + escape(sigla), estilo_periodo)
        if len(do_grupo) > 1:
            estilo.append(("SPAN", (0, primeira), (0, len(linhas) - 1)))
    if not alunos:
        linhas.append(["", "", _p("Nenhum aluno aprovado nesta turma.", CELULA), "", ""])
    larguras = [2.7 * cm, 0.8 * cm, 7.0 * cm, 3.4 * cm, pagina[0] - 2 * margem - 13.9 * cm]
    tabela = Table(linhas, colWidths=larguras, repeatRows=1, splitByRow=1)
    tabela.setStyle(TableStyle(estilo))

    assinatura = [Spacer(1, 1.8 * cm),
                  Table([[""]], colWidths=[7 * cm], rowHeights=[1], hAlign="CENTER",
                        style=[("LINEABOVE", (0, 0), (-1, 0), 0.8, colors.black)]),
                  _p(turma.instrutor.strip() or cfg.instrutor_nome, ParagraphStyle("a1", parent=CENTRO, fontName="Helvetica-Bold")),
                  _p(cfg.instrutor_cargo, CENTRO)]
    elementos = [
        topo, Spacer(1, 1.2 * cm), _p(local_data, DIREITA), Spacer(1, 1.2 * cm),
        _p(titulo, TITULO), Spacer(1, 1 * cm),
        _p(paragrafo, CORPO), Spacer(1, 0.9 * cm),
        tabela, Spacer(1, 1.4 * cm),
        KeepTogether([_p("Nos termos,", CORPO), Spacer(1, 0.5 * cm), _p("Pede deferimento.", CORPO), *assinatura]),
    ]
    doc.build(elementos, canvasmaker=_fabrica_canvas(f"Emitido em {emitido_em:%d/%m/%Y %H:%M}"))
    return buffer.getvalue()
