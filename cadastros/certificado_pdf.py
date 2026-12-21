"""
Certificado do aluno em PDF (A4 paisagem), todo desenhado pelo sistema: texto e formas em vetor, sem imagem escaneada.
Frente: moldura, marca d'água, logotipo, faixa "CERTIFICADO", texto, assinaturas e selo. Verso (opcional): conteúdo
programático do curso.

Logotipo: se existir `static/img/logo-certificado.png` (a versão com "curso de identificação veicular"), é usada como
está; senão vai o logotipo do sistema com a legenda desenhada embaixo.
"""
from io import BytesIO
from pathlib import Path

from django.conf import settings
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as pdfcanvas

from . import assinatura as assinaturas

FONTE_NOME = "GreatVibes"                     # cursiva de licença livre (OFL), embutida no PDF
ARQUIVO_FONTE = Path(__file__).with_name("fontes") / "GreatVibes-Regular.ttf"
LEGENDA_LOGO = "curso de identificação veicular"

AZUL = colors.HexColor("#2F86D6")
AZUL_ESCURO = colors.HexColor("#1D5FA3")
TINTA = colors.HexColor("#2B2B2B")
MOLDURA = colors.HexColor("#8E9276")
SELO = colors.HexColor("#B9BF9B")

LARGURA, ALTURA = landscape(A4)
MEIO = LARGURA / 2


def _registrar_fonte():
    if FONTE_NOME not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(FONTE_NOME, str(ARQUIVO_FONTE)))


def _logo(bytes_da_empresa):
    """(imagem, já_traz_a_legenda)"""
    proprio = Path(settings.BASE_DIR) / "static" / "img" / "logo-certificado.png"
    if proprio.exists():
        return ImageReader(str(proprio)), True
    if bytes_da_empresa:
        return ImageReader(BytesIO(bytes_da_empresa)), False
    return ImageReader(str(Path(settings.BASE_DIR) / "static" / "img" / "logo-vap.png")), False


def _imagem_centrada(c, imagem, centro_x, base_y, altura_max, largura_max):
    largura, altura = imagem.getSize()
    escala = min(altura_max / altura, largura_max / largura)
    w, h = largura * escala, altura * escala
    c.drawImage(imagem, centro_x - w / 2, base_y, w, h, mask="auto")


def _linhas_que_cabem(texto, fonte, tamanho, largura):
    linhas, atual = [], ""
    for palavra in texto.split():
        tentativa = f"{atual} {palavra}".strip()
        if atual and pdfmetrics.stringWidth(tentativa, fonte, tamanho) > largura:
            linhas.append(atual)
            atual = palavra
        else:
            atual = tentativa
    return linhas + ([atual] if atual else [])


def ajustar(texto, fonte, largura, maior, menor, max_linhas=2):
    """(tamanho, linhas): reduz a letra até caber numa linha; muito longo, quebra em até `max_linhas`."""
    for tamanho in range(maior, int(maior * 0.62) - 1, -1):
        if pdfmetrics.stringWidth(texto, fonte, tamanho) <= largura:
            return tamanho, [texto]
    for tamanho in range(int(maior * 0.8), menor - 1, -1):
        linhas = _linhas_que_cabem(texto, fonte, tamanho, largura)
        if len(linhas) <= max_linhas and all(pdfmetrics.stringWidth(x, fonte, tamanho) <= largura for x in linhas):
            return tamanho, linhas
    return menor, _linhas_que_cabem(texto, fonte, menor, largura)[:max_linhas]


def _moldura(c):
    c.saveState()
    c.setStrokeColor(MOLDURA)
    c.setLineWidth(3)
    c.rect(7 * mm, 7 * mm, LARGURA - 14 * mm, ALTURA - 14 * mm)
    c.setLineWidth(0.8)
    c.rect(9.5 * mm, 9.5 * mm, LARGURA - 19 * mm, ALTURA - 19 * mm)
    c.restoreState()


def _faixa(c, base, altura):
    """Faixa azul levemente ondulada, de borda a borda da moldura."""
    x0, x1, onda = 10 * mm, LARGURA - 10 * mm, 4 * mm
    p = c.beginPath()
    p.moveTo(x0, base + altura)
    p.curveTo(x0 + 70 * mm, base + altura + onda, MEIO + 20 * mm, base + altura - onda, x1, base + altura)
    p.lineTo(x1, base)
    p.curveTo(MEIO + 20 * mm, base - onda, x0 + 70 * mm, base + onda, x0, base)
    p.close()
    c.saveState()
    c.setFillColor(AZUL)
    c.setStrokeColor(AZUL_ESCURO)
    c.setLineWidth(1)
    c.drawPath(p, fill=1, stroke=1)
    c.setFillColor(colors.white)
    c.setFont("Times-Roman", 54)
    c.drawCentredString(MEIO, base + altura / 2 - 17, "CERTIFICADO")
    c.restoreState()


def _linha_de_assinatura(c, centro_x, y, nome, *legendas):
    c.setStrokeColor(TINTA)
    c.setLineWidth(0.7)
    c.line(centro_x - 42 * mm, y, centro_x + 42 * mm, y)
    c.setFillColor(TINTA)
    tamanho, linhas = ajustar(nome, "Times-Italic", 90 * mm, 12, 8, max_linhas=1)
    c.setFont("Times-Italic", tamanho)
    c.drawCentredString(centro_x, y - 5 * mm, linhas[0] if linhas else "")
    c.setFont("Times-Roman", 10)
    for i, texto in enumerate(t for t in legendas if t):
        c.drawCentredString(centro_x, y - (9.3 + 4.2 * i) * mm, texto)


def _assinatura_digitalizada(c, dados, centro_x, y, base, altura_livre):
    """Assinatura do instrutor (já recortada), centralizada em `centro_x`, com a base do traço tocando levemente `y`.
    O tamanho segue o traço visível: `base` (frente ou verso) × o percentual configurado, limitado à altura livre."""
    if not dados.get("assinatura"):
        return
    imagem = ImageReader(BytesIO(dados["assinatura"]))
    largura_px, altura_px = imagem.getSize()
    w, h = assinaturas.dimensionar(largura_px, altura_px, base, dados.get("escala_assinatura", 100), altura_livre)
    c.drawImage(imagem, centro_x - w / 2, y - 0.4 * mm, w, h, mask="auto")


def _frente(c, dados):
    imagem, com_legenda = _logo(dados.get("logo"))
    c.saveState()
    c.setFillAlpha(0.07)
    _imagem_centrada(c, imagem, MEIO, 28 * mm, 95 * mm, 210 * mm)
    c.restoreState()
    _moldura(c)

    if com_legenda:
        _imagem_centrada(c, imagem, MEIO, ALTURA - 46 * mm, 33 * mm, 150 * mm)
    else:
        _imagem_centrada(c, imagem, MEIO, ALTURA - 37 * mm, 24 * mm, 120 * mm)
        largura = pdfmetrics.stringWidth(LEGENDA_LOGO, "Helvetica-Bold", 11) + 10 * mm
        c.setFillColor(AZUL)
        c.roundRect(MEIO - largura / 2, ALTURA - 46 * mm, largura, 7 * mm, 2 * mm, fill=1, stroke=0)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 11)
        c.drawCentredString(MEIO, ALTURA - 43.8 * mm, LEGENDA_LOGO)

    _faixa(c, ALTURA - 76 * mm, 25 * mm)

    c.setFillColor(TINTA)
    abertura = f"O {dados['centro']} – CNPJ: {dados['cnpj']} conceder este certificado a"
    tamanho, linhas = ajustar(abertura, "Times-Roman", LARGURA - 34 * mm, 14, 10, max_linhas=1)
    c.setFont("Times-Roman", tamanho)
    c.drawCentredString(MEIO, ALTURA - 87 * mm, linhas[0])

    tamanho, linhas = ajustar(dados["nome"], FONTE_NOME, LARGURA - 50 * mm, 50, 22)
    c.setFont(FONTE_NOME, tamanho)
    if len(linhas) == 1:
        c.drawCentredString(MEIO, ALTURA - 106 * mm, linhas[0])
    else:
        for i, linha in enumerate(linhas):
            c.drawCentredString(MEIO, ALTURA - 98 * mm - i * tamanho * 0.95, linha)

    documentos = f"CPF: {dados['cpf']}" + (f"  /  RG: {dados['rg']}" if dados.get("rg") else "")
    c.setFont("Times-Roman", 10.5)
    c.drawCentredString(MEIO, ALTURA - 116 * mm, documentos)
    c.setFont("Times-Roman", 14)
    c.drawCentredString(MEIO, ALTURA - 124 * mm, "Por ter participado com aproveitamento do curso de")
    tamanho, linhas = ajustar(dados["curso"].upper(), "Times-Bold", LARGURA - 50 * mm, 15, 11)
    y = ALTURA - 131 * mm
    c.setFont("Times-Bold", tamanho)
    for linha in linhas:
        c.drawCentredString(MEIO, y, linha)
        y -= 6 * mm
    c.setFont("Times-Roman", 13.5)
    for texto in (f"no período de {dados['periodo']}", f"com carga horária de {dados['carga']}h."):
        c.drawCentredString(MEIO, y, texto)
        y -= 6 * mm
    y_data = y - 1 * mm
    c.drawCentredString(MEIO, y_data, f"{dados['cidade']}, {dados['data']}")

    # Rodapé: só o instrutor, centralizado (o aluno não assina o certificado). Sem assinatura digitalizada, fica a linha em branco.
    base = 29 * mm
    _assinatura_digitalizada(c, dados, MEIO, base, assinaturas.FRENTE, y_data - 4 * mm - base)
    _linha_de_assinatura(c, MEIO, base, dados["instrutor"], dados["cargo"], dados["qualificacao"])

    # selo decorativo
    x, y = LARGURA - 24 * mm, 25 * mm
    c.saveState()
    c.setFillColor(SELO)
    c.circle(x, y, 10 * mm, fill=1, stroke=0)
    c.setStrokeColor(colors.white)
    c.setLineWidth(0.8)
    c.circle(x, y, 8.2 * mm, fill=0, stroke=1)
    c.setFillColor(colors.white)
    c.setFont("Times-Bold", 12)
    c.drawCentredString(x, y - 4, "VAP")
    c.restoreState()

    if dados.get("numero"):
        c.setFillColor(MOLDURA)
        c.setFont("Helvetica", 7.5)
        c.drawString(13 * mm, 12 * mm, f"Certificado nº {dados['numero']}")


def _verso(c, dados):
    _moldura(c)
    c.setFillColor(TINTA)
    c.setFont("Times-Bold", 18)
    c.drawString(20 * mm, ALTURA - 24 * mm, "CONTEÚDO PROGRAMÁTICO")
    topo, base, x, largura = ALTURA - 33 * mm, 18 * mm, 20 * mm, LARGURA - 40 * mm
    itens = [linha.strip() for linha in dados["conteudo"].splitlines() if linha.strip()]
    quadro_largura = 68 * mm
    quadro_altura = 40 * mm if dados.get("assinatura") else 30 * mm        # com assinatura, o quadro ganha altura
    # escolhe a maior letra em que tudo cabe (em uma coluna larga e, se preciso, em duas)
    for tamanho, colunas in ((12, 1), (11, 1), (10.5, 1), (10, 1), (11, 2), (10, 2), (9, 2), (8, 2), (7, 2)):
        espaco = tamanho * 1.25
        largura_coluna = largura if colunas == 2 else largura - quadro_largura - 6 * mm
        largura_coluna = (largura_coluna - 6 * mm * (colunas - 1)) / colunas
        linhas = [parte for item in itens for parte in _linhas_que_cabem(item, "Times-Roman", tamanho, largura_coluna)]
        base_util = base if colunas == 1 else base + quadro_altura + 4 * mm
        por_coluna = int((topo - base_util) // espaco)
        if len(linhas) <= por_coluna * colunas:
            break
    c.setFont("Times-Roman", tamanho)
    for i, linha in enumerate(linhas[:por_coluna * colunas]):
        coluna, posicao = divmod(i, por_coluna)
        c.drawString(x + coluna * (largura_coluna + 6 * mm), topo - posicao * espaco, linha)

    qx, qy = LARGURA - 20 * mm - quadro_largura, 18 * mm
    c.setDash(2, 2)
    c.rect(qx, qy, quadro_largura, quadro_altura)
    c.setDash()
    centro = qx + quadro_largura / 2
    c.setFont("Times-Roman", 11)
    c.drawCentredString(centro, qy + quadro_altura - 6 * mm, f"CARGA HORÁRIA: {dados['carga']} Horas.")
    topo_livre = quadro_altura - 6 * mm - 3 * mm - 12 * mm      # entre a carga horária e o nome
    _assinatura_digitalizada(c, dados, centro, qy + 12 * mm, assinaturas.VERSO, topo_livre)
    c.setFont("Helvetica-Bold", 10)
    c.drawCentredString(centro, qy + 8 * mm, dados["instrutor"].upper())
    c.setFont("Times-Roman", 10)
    c.drawCentredString(centro, qy + 3.5 * mm, dados["cargo"])


def gerar(dados):
    """Devolve os bytes do PDF. O verso só existe quando `dados["conteudo"]` tem texto."""
    _registrar_fonte()
    saida = BytesIO()
    c = pdfcanvas.Canvas(saida, pagesize=(LARGURA, ALTURA))
    c.setTitle(f"Certificado - {dados['nome']}")
    c.setAuthor(dados["centro"])
    _frente(c, dados)
    c.showPage()
    if (dados.get("conteudo") or "").strip():
        _verso(c, dados)
        c.showPage()
    c.save()
    return saida.getvalue()


def gerar_exemplo(assinatura, escala, nome="Maria Aparecida de Souza Lima"):
    """PDF de exemplo com dados FICTÍCIOS (frente e verso), para o administrador conferir o tamanho da assinatura."""
    return gerar({
        "centro": "Centro de Capacitação (exemplo)", "cnpj": "00.000.000/0001-00", "nome": nome, "cpf": "000.000.000-00",
        "rg": "0000000", "curso": "Curso de Identificação Veicular (exemplo)", "carga": 40,
        "periodo": "01/01/2026 a 05/01/2026", "cidade": "Cidade Exemplo", "data": "5 de janeiro de 2026",
        "instrutor": "Instrutor Exemplo da Silva", "cargo": "Instrutor", "qualificacao": "PC-APC Esp.",
        "assinatura": assinatura or assinaturas.recortar(assinaturas.assinatura_ficticia()), "escala_assinatura": escala,
        "numero": "EXEMPLO", "logo": None,
        "conteudo": "\n".join(f"Tópico {i} do conteúdo programático (exemplo)" for i in range(1, 15)),
    })
