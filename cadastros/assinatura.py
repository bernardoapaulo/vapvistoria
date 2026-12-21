"""
Imagem da assinatura: recorte das bordas vazias e cálculo do tamanho no PDF.

Por que recortar: uma assinatura costuma vir com muita margem transparente ou branca ao redor do traço. Aumentar a
imagem inteira só aumentaria a margem. O sistema guarda o original e usa uma CÓPIA recortada (o traço não é alterado
nem redimensionado: só se retiram as bordas vazias). O tamanho no documento é decidido pelo TRAÇO visível.
"""
from io import BytesIO

from django.core.exceptions import ValidationError
from PIL import Image, ImageChops
from reportlab.lib.units import mm

TAMANHO_MIN, TAMANHO_MAX, TAMANHO_PADRAO = 50, 250, 100        # % do tamanho-base de cada documento
LIMIAR_BRANCO = 235            # canal acima disto (nos três canais) conta como fundo branco
LIMIAR_ALFA = 20               # alfa abaixo disto conta como transparente
FOLGA_RECORTE = 0.01           # margem mínima deixada ao redor do traço (1% do lado maior)
LARGURA_MINIMA_PX = 450        # abaixo disto a assinatura pode ficar serrilhada no tamanho padrão do certificado

# Tamanho-base (100%) do traço visível no certificado. A largura é uma fração da linha de assinatura; a altura é o teto.
FRENTE = {"linha": 84 * mm, "fracao": 0.65, "altura": 26 * mm, "largura_limite": 140 * mm}
VERSO = {"linha": 68 * mm, "fracao": 0.65, "altura": 17 * mm, "largura_limite": 62 * mm}


def validar_tamanho(valor):
    if valor is None or not TAMANHO_MIN <= valor <= TAMANHO_MAX:
        raise ValidationError(f"Informe um tamanho entre {TAMANHO_MIN}% e {TAMANHO_MAX}%.", code="tamanho_assinatura")


def recortar(dados):
    """PNG (bytes) sem as bordas transparentes/brancas. Sem traço visível ou imagem ilegível: devolve o que recebeu."""
    try:
        with Image.open(BytesIO(dados)) as aberta:
            imagem = aberta.convert("RGBA")
    except Exception:
        return dados
    r, g, b, alfa = imagem.split()
    escuro = ImageChops.darker(ImageChops.darker(r, g), b).point(lambda v: 255 if v < LIMIAR_BRANCO else 0)
    opaco = alfa.point(lambda v: 255 if v > LIMIAR_ALFA else 0)
    caixa = ImageChops.multiply(escuro, opaco).getbbox()
    if not caixa:
        return dados
    esquerda, topo, direita, base = caixa
    folga = max(2, round(max(direita - esquerda, base - topo) * FOLGA_RECORTE))
    caixa = (max(0, esquerda - folga), max(0, topo - folga), min(imagem.width, direita + folga), min(imagem.height, base + folga))
    saida = BytesIO()
    imagem.crop(caixa).save(saida, "PNG", optimize=True)
    return saida.getvalue()


def tamanho_da_imagem(dados):
    with Image.open(BytesIO(dados)) as imagem:
        return imagem.size


def dimensionar(largura_px, altura_px, base, percentual, altura_livre):
    """(largura, altura) em pontos do traço no PDF.
    O tamanho-base é uma caixa (fração da linha × altura-base) multiplicada pelo percentual; a caixa nunca passa do
    limite de largura nem da altura livre acima da linha (para não cobrir o texto de cima)."""
    fator = percentual / 100
    largura_caixa = min(base["linha"] * base["fracao"] * fator, base["largura_limite"])
    altura_caixa = min(base["altura"] * fator, altura_livre)
    escala = min(largura_caixa / largura_px, altura_caixa / altura_px)
    return largura_px * escala, altura_px * escala


def aviso_de_resolucao(dados):
    """Texto para o administrador quando a imagem (já recortada) tem pouca resolução; vazio quando está boa."""
    if not dados:
        return ""
    largura, _ = tamanho_da_imagem(dados)
    if largura >= LARGURA_MINIMA_PX:
        return ""
    return (f"A assinatura recortada tem só {largura} px de largura e pode ficar serrilhada. "
            f"Envie uma imagem com o traço de pelo menos {LARGURA_MINIMA_PX} px de largura (de preferência PNG com fundo transparente).")


def assinatura_ficticia():
    """Rabisco de exemplo (PNG com margem transparente) para a pré-visualização quando ainda não há assinatura cadastrada."""
    from PIL import ImageDraw
    imagem = Image.new("RGBA", (1200, 500), (0, 0, 0, 0))
    desenho = ImageDraw.Draw(imagem)
    pontos = [(180, 330), (260, 190), (330, 310), (420, 170), (500, 320), (600, 200), (700, 300), (820, 190), (1000, 330)]
    desenho.line(pontos, fill=(20, 40, 120, 255), width=9, joint="curve")
    desenho.line([(240, 360), (950, 340)], fill=(20, 40, 120, 255), width=7)
    saida = BytesIO()
    imagem.save(saida, "PNG")
    return saida.getvalue()
