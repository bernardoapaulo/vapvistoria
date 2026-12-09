"""
Preparo LOCAL dos documentos dos alunos antigos: descobre a que campo cada arquivo pertence, comprime, junta em um só PDF
quando há vários e converte os certificados .pptx (LibreOffice). Nada aqui acessa a rede nem altera a pasta de origem.
"""
import os
import re
import shutil
import subprocess
import tempfile
from io import BytesIO

from django.core.exceptions import ValidationError
from PIL import Image, ImageOps
from pypdf import PdfReader, PdfWriter

from regravacoes import anexos

from .leitura import sem_acento

EXT_IMAGEM = (".jpg", ".jpeg", ".png")
LIMITE_DOCUMENTO = 5 * 1024 * 1024
LIMITE_CERTIFICADO = 10 * 1024 * 1024
# (lado máximo em pixels, qualidade JPEG): do mais nítido ao mais compacto; só desce se o arquivo não couber no limite
NIVEIS = ((2000, 75), (1600, 65), (1300, 55))
NIVEL_FOTO = ((1200, 80), (1000, 70))
PDF_PEQUENO = 300 * 1024          # abaixo disto não vale recomprimir
MAX_PIXELS = 80_000_000


def _tem(nome, *palavras):
    """Palavra inteira: "RG" não pode casar com "JORGE" (os nomes de arquivo trazem nomes de pessoas)."""
    return any(re.search(rf"(?<![A-Z]){p}(?![A-Z])", nome) for p in palavras)


def campo_do_arquivo(nome_arquivo):
    """Campo do cadastro para o arquivo, ou "" quando não dá para saber (não se adivinha)."""
    base, ext = os.path.splitext(nome_arquivo)
    ext = ext.lower()
    if ext not in (".pdf", ".pptx") + EXT_IMAGEM:
        return ""
    n = re.sub(r"[_\-.]+", " ", sem_acento(base).upper())
    if _tem(n, "NOTA FISCAL", "COMPROVANTE", "RESIDENCIA", "NASCIMENTO", "CASAMENTO", "CONTRATO", "RECIBO"):
        campo = ""
    elif _tem(n, "ENSINO", "ESCOLAR", "ESCOLARIDADE", "HISTORICO", "DIPLOMA"):
        campo = "conclusao_ensino_medio"
    elif _tem(n, "CERTIDAO", "CERTIDOES"):
        campo = "certidao_negativa"
    elif _tem(n, "ANTECEDENTE", "ANTECEDENTES"):
        campo = "antecedentes_criminais"
    elif _tem(n, "CERTIFICADO"):
        campo = "certificado"
    elif _tem(n, "CNH", "RG", "CPF", "IDENTIDADE"):
        campo = "documento_identificacao"
    elif _tem(n, "FOTO", "SELFIE", "3X4"):
        campo = "foto" if ext in EXT_IMAGEM else ""
    else:
        campo = ""
    if ext == ".pptx" and campo != "certificado":
        return ""
    return campo


def ordem_do_certificado(nome):
    ext = os.path.splitext(nome)[1].lower()
    return ("EDITAVEL" in sem_acento(nome).upper(), {".pdf": 0, ".jpeg": 1, ".jpg": 1, ".png": 1}.get(ext, 2), nome)


def ordem_da_identificacao(nome):
    n = sem_acento(nome).upper()
    return (0 if "CNH" in n else 1 if "CPF" not in n else 2, n)


# --- imagens --------------------------------------------------------------------------------------------------
def _abrir_imagem(dados):
    imagem = Image.open(BytesIO(dados))
    if imagem.width * imagem.height > MAX_PIXELS:
        raise ValueError("imagem grande demais")
    imagem = ImageOps.exif_transpose(imagem)          # corrige a orientação antes de descartar o EXIF
    if imagem.mode in ("RGBA", "LA", "P"):
        imagem = imagem.convert("RGBA")
        fundo = Image.new("RGB", imagem.size, (255, 255, 255))
        fundo.paste(imagem, mask=imagem.getchannel("A"))
        return fundo
    return imagem.convert("RGB")


def jpeg(dados, lado, qualidade):
    imagem = _abrir_imagem(dados)
    imagem.thumbnail((lado, lado), Image.Resampling.LANCZOS)
    saida = BytesIO()
    imagem.save(saida, "JPEG", quality=qualidade, optimize=True)      # sem exif=: nada de GPS
    return saida.getvalue()


def imagem_em_pdf(dados, lado, qualidade):
    imagem = Image.open(BytesIO(jpeg(dados, lado, qualidade)))
    saida = BytesIO()
    # resolução calculada para a página ficar no tamanho de uma folha A4 (lado maior)
    imagem.save(saida, "PDF", resolution=max(imagem.size) / 11.7, quality=qualidade)
    return saida.getvalue()


# --- PDF ------------------------------------------------------------------------------------------------------
def pdf_aceito(dados):
    try:
        anexos._validar_pdf(dados)
        return True
    except ValidationError:
        return False


def _abrir_pdf(dados):
    leitor = PdfReader(BytesIO(dados), strict=False)
    if leitor.is_encrypted and not leitor.decrypt(""):       # só a proteção contra edição (sem senha para abrir)
        raise ValueError("PDF com senha")
    return leitor


def _reduzir_imagens(pagina, lado, qualidade):
    try:
        imagens = list(pagina.images)
    except Exception:
        return
    for item in imagens:
        try:
            imagem = item.image
            # preto e branco puro já é compacto; transparência se perderia no JPEG
            if imagem.mode not in ("RGB", "L", "CMYK") or len(item.data) < 60 * 1024:
                continue
            nova = imagem.convert("RGB") if imagem.mode == "CMYK" else imagem.copy()
            nova.thumbnail((lado, lado), Image.Resampling.LANCZOS)
            teste = BytesIO()
            nova.save(teste, "JPEG", quality=qualidade)
            if teste.tell() < len(item.data) * 0.9:
                item.replace(nova, quality=qualidade)
        except Exception:
            continue                                         # imagem que não dá para trocar fica como está


def juntar_pdfs(lista, lado, qualidade):
    """Reescreve só as páginas (descarta scripts e anexos do documento) e reduz as imagens grandes."""
    escritor = PdfWriter()
    for dados in lista:
        for pagina in _abrir_pdf(dados).pages:
            escritor.add_page(pagina)
    for pagina in escritor.pages:
        if "/AA" in pagina:
            del pagina["/AA"]
        _reduzir_imagens(pagina, lado, qualidade)
        pagina.compress_content_streams()
    saida = BytesIO()
    escritor.write(saida)
    return saida.getvalue()


# --- montagem de um campo -------------------------------------------------------------------------------------
def montar(campo, fontes):
    """
    fontes = [(extensão, bytes)] já sem .pptx. Devolve (extensão, bytes) pronto para anexar, ou levanta ValueError.
    O original é mantido quando já é pequeno/aceito ou quando a cópia não fica pelo menos 10% menor.
    """
    limite = LIMITE_CERTIFICADO if campo == "certificado" else LIMITE_DOCUMENTO
    if campo == "foto" or (len(fontes) == 1 and fontes[0][0] in EXT_IMAGEM):
        niveis = NIVEL_FOTO if campo == "foto" else NIVEIS
        for lado, qualidade in niveis:
            saida = jpeg(fontes[0][1], lado, qualidade)
            if len(saida) <= limite:
                return "jpg", saida
        raise ValueError("não coube no limite de tamanho")

    original = fontes[0][1] if len(fontes) == 1 else None
    original_serve = original is not None and len(original) <= limite and pdf_aceito(original)
    # PDF pequeno ou assinado digitalmente (reescrever invalidaria a assinatura): fica exatamente como está
    if original_serve and (len(original) <= PDF_PEQUENO or b"/ByteRange" in original):
        return "pdf", original
    for lado, qualidade in NIVEIS:
        pdfs = [d if e == ".pdf" else imagem_em_pdf(d, lado, qualidade) for e, d in fontes]
        saida = juntar_pdfs(pdfs, lado, qualidade)
        if original_serve and len(saida) > len(original) * 0.9:
            return "pdf", original
        if len(saida) <= limite and pdf_aceito(saida):
            return "pdf", saida
    if original_serve:
        return "pdf", original
    raise ValueError("não coube no limite de tamanho ou o PDF não é aceito")


# --- .pptx → PDF ----------------------------------------------------------------------------------------------
def achar_libreoffice():
    for caminho in (shutil.which("soffice"), r"C:\Program Files\LibreOffice\program\soffice.exe",
                    r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"):
        if caminho and os.path.isfile(caminho):
            return caminho
    return None


def converter_pptx(caminhos, lote=20):
    """Converte cópias dos .pptx em PDF numa pasta temporária. Devolve {caminho original: bytes do PDF} (os que deram certo)."""
    programa = achar_libreoffice()
    if not caminhos or not programa:
        return {}
    resultado = {}
    with tempfile.TemporaryDirectory(prefix="vap_pptx_", ignore_cleanup_errors=True) as tmp:
        entrada, saida, perfil = (os.path.join(tmp, p) for p in ("entrada", "saida", "perfil"))
        os.makedirs(entrada)
        os.makedirs(saida)
        copias = []
        for i, caminho in enumerate(caminhos):
            copia = os.path.join(entrada, f"{i:05d}.pptx")          # nome neutro: sem colisão e sem dados pessoais
            shutil.copyfile(caminho, copia)
            copias.append(copia)
        for inicio in range(0, len(copias), lote):
            subprocess.run(
                [programa, "--headless", "--norestore", "-env:UserInstallation=file:///" + perfil.replace("\\", "/"),
                 "--convert-to", "pdf", "--outdir", saida] + copias[inicio:inicio + lote],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=900, check=False)
        for i, caminho in enumerate(caminhos):
            pdf = os.path.join(saida, f"{i:05d}.pdf")
            if os.path.isfile(pdf):
                with open(pdf, "rb") as f:
                    resultado[caminho] = f.read()
    return resultado
