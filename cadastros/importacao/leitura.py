"""
Leitura SOMENTE LEITURA da pasta de origem (ano > mês > turma > FORMAÇÃO/RECICLAGEM > aluno).

- Só lê texto que já existe nos arquivos (PDF com texto, .pptx e .docx). Não usa OCR nem serviços externos.
- Nunca altera, move ou apaga nada na pasta de origem.
- Nunca inventa: o que não for claro fica em branco e vai para revisão.
"""
import os
import re
import unicodedata
import zipfile
from collections import Counter
from datetime import date
from io import BytesIO

from django.core.exceptions import ValidationError
from pypdf import PdfReader

from cadastros.textos import chave_de_comparacao, padronizar_nome_proprio
from cadastros.validators import validar_cpf

MESES = {"janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4, "maio": 5, "junho": 6, "julho": 7, "agosto": 8,
         "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12}
RE_COPIA = re.compile(r"\(\d+\)(\.[^.]+)?$")
RE_CPF = re.compile(r"(?<!\d)(\d{3}\.?\d{3}\.?\d{3}-?\d{2})(?!\d)")
RE_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
RE_DATA = re.compile(r"(\d{2})/(\d{2})/(\d{4})")


def sem_acento(t):
    return unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode()


def ignorar(nome):
    """Arquivos temporários do Word (~$) e cópias repetidas ("(1)", "(2)")."""
    return nome.startswith("~$") or bool(RE_COPIA.search(nome))


# ---------------------------------------------------------------------------------------------------------------
# Extração de texto (só o que já está digitalizado em texto)
def texto_pdf(caminho, paginas=3):
    try:
        leitor = PdfReader(caminho, strict=False)
        if leitor.is_encrypted:
            return ""
        return "\n".join((p.extract_text() or "") for p in leitor.pages[:paginas])
    except Exception:
        return ""


def _texto_ooxml(caminho, padrao_arquivo, marca):
    try:
        with zipfile.ZipFile(caminho) as z:
            partes = [z.read(n).decode("utf8", "ignore") for n in sorted(z.namelist()) if re.match(padrao_arquivo, n)]
    except Exception:
        return ""
    return "\n".join(re.sub(r"\s+", " ", " ".join(re.findall(marca, parte))) for parte in partes)


def texto_pptx(caminho):
    return _texto_ooxml(caminho, r"ppt/slides/slide\d+\.xml", r"<a:t>([^<]*)</a:t>")


# ---------------------------------------------------------------------------------------------------------------
def cpf_valido(texto):
    """Devolve o CPF formatado se tiver 11 dígitos e dígitos verificadores corretos; senão ''."""
    d = re.sub(r"\D", "", texto or "")
    if len(d) != 11:
        return ""
    f = f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"
    try:
        validar_cpf(f)
    except ValidationError:
        return ""
    return f


def data_br(texto):
    m = RE_DATA.search(texto or "")
    if not m:
        return None
    try:
        return date(int(m[3]), int(m[2]), int(m[1]))
    except ValueError:
        return None


def periodo_do_certificado(texto):
    """'no período de 26 a 27 de junho de 2025' ou '29 de maio a 02 de junho de 2025' -> (inicio, fim) ou (None, None)."""
    t = sem_acento(texto).lower()
    t = re.sub(r"\s+", " ", t)
    m = re.search(r"periodo de (\d{1,2})(?: de (\w+))? (?:a|e|ate) (\d{1,2}) de (\w+) de (\d{4})", t)
    if not m:
        return None, None
    d1, m1, d2, m2, ano = m[1], m[2] or m[4], m[3], m[4], int(m[5])
    if m1 not in MESES or m2 not in MESES:
        return None, None
    try:
        ini = date(ano, MESES[m1], int(d1))
        fim = date(ano, MESES[m2], int(d2))
    except ValueError:
        return None, None
    if ini > fim:
        return None, None
    return ini, fim


def carga_do_certificado(texto):
    m = re.search(r"carga hor[aá]ria de\s*(\d{1,3})\s*h", sem_acento(texto).lower().replace("á", "a"))
    return int(m[1]) if m else None


def ler_certificado(caminho):
    """Dados do certificado (.pptx ou .pdf com texto): cpf, período, carga horária, modalidade e o texto normalizado."""
    texto = texto_pptx(caminho) if caminho.lower().endswith(".pptx") else (texto_pdf(caminho) if caminho.lower().endswith(".pdf") else "")
    if not texto.strip():
        return {}
    ini, fim = periodo_do_certificado(texto)
    cpfs = {cpf_valido(c) for c in RE_CPF.findall(texto)} - {""}
    up = sem_acento(texto).upper()
    modalidade = "FORMACAO" if "FORMACAO" in up else ("RECICLAGEM" if "RECICLAGEM" in up else "")
    return {"cpfs": cpfs, "inicio": ini, "fim": fim, "carga": carga_do_certificado(texto), "modalidade": modalidade,
            "texto_norm": chave_de_comparacao(texto)}


ROTULOS_CERTIDAO = ["Data de Nascimento", "Nome do Pai", "Nome da Mãe", "Nome", "CPF", "Data de Expedição", "Validade", "Município",
                    "Bairro", "Logradouro", "Número", "Complemento", "CEP", "Email", "Telefone Fixo", "Telefone Celular"]
RE_ROTULO = re.compile(r"(" + "|".join(sorted((re.escape(r) for r in ROTULOS_CERTIDAO), key=len, reverse=True)) + r")\s*:", re.I)


def _campos_certidao(texto):
    """Lê os pares 'Rótulo: valor' (há dois por linha). Começa no 'Nome:' do requerente; '- Não informado -' vira vazio."""
    ini = re.search(r"(?m)^Nome\s*:", texto)
    corpo = texto[ini.start():] if ini else texto
    campos = {}
    for linha in corpo.splitlines()[:30]:
        marcas = list(RE_ROTULO.finditer(linha))
        for i, m in enumerate(marcas):
            fim = marcas[i + 1].start() if i + 1 < len(marcas) else len(linha)
            valor = re.sub(r"\s+", " ", linha[m.end():fim]).strip()
            if re.fullmatch(r"-\s*n[aã]o informad[oa]\s*-", valor, re.I):
                valor = ""
            campos.setdefault(m.group(1).lower(), valor)
    return campos


def ler_certidao(caminho):
    """Certidão negativa (PDF com texto): nome, CPF, nascimento, município, bairro, logradouro, número, CEP, e-mail e celular."""
    t = texto_pdf(caminho, paginas=2)
    if not t.strip():
        return {}
    c = _campos_certidao(t)
    emails = RE_EMAIL.findall(c.get("email", ""))
    celular = re.sub(r"[^\d()\- ]", "", c.get("telefone celular", "")).strip()
    municipio = re.split(r"\s*[/-]\s*[A-Z]{2}\s*$", c.get("município", ""))[0].strip()
    cep = re.sub(r"\D", "", c.get("cep", ""))
    cpf = cpf_valido(c.get("cpf", ""))
    return {
        "nome": c.get("nome", ""), "nascimento": data_br(c.get("data de nascimento", "")), "cidade": municipio,
        "bairro": c.get("bairro", ""), "logradouro": c.get("logradouro", ""), "numero": c.get("número", ""),
        "complemento": c.get("complemento", ""), "cep": f"{cep[:5]}-{cep[5:]}" if len(cep) == 8 else "",
        "email": emails[0].lower() if emails else "", "celular": celular, "cpfs": {cpf} if cpf else set(),
    }


def separar_logradouro(bruto):
    """'RUA TAL, 120 - CENTRO' -> (rua, número, bairro). O que não casar com o padrão fica só como rua (e vai para revisão)."""
    bruto = re.sub(r"\s+", " ", bruto or "").strip(" ,-")
    m = re.match(r"^(.*?)[,\s]+(\d+[A-Za-z]?|S/?N)\b\s*(?:[-–,]\s*(.+))?$", bruto)
    if not m:
        return bruto, "", "", False
    return m[1].strip(" ,-"), m[2].upper(), (m[3] or "").strip(), True


# ---------------------------------------------------------------------------------------------------------------
# Estrutura de pastas
def _subpastas(p):
    return sorted(d for d in os.listdir(p) if os.path.isdir(os.path.join(p, d)))


def _arquivos(p):
    return sorted(f for f in os.listdir(p) if os.path.isfile(os.path.join(p, f)))


def dias_da_pasta(nome, ano, mes):
    """'TURMA 13 E 14' em mês 10/2025 -> (13/10/2025, 14/10/2025). Um dia só: 'GUAÇU ... 18 julho' / 'POLÍCIA CIVIL - 02-09'."""
    n = sem_acento(nome).upper()
    m = re.search(r"(\d{1,2})\s*(?:E|A)\s*(\d{1,2})", n)
    try:
        if m and 1 <= int(m[1]) <= 31 and 1 <= int(m[2]) <= 31:
            return date(ano, mes, int(m[1])), date(ano, mes, int(m[2]))
        m = re.search(r"(\d{1,2})-(\d{2})\b", n)
        if m:
            return date(ano, int(m[2]), int(m[1])), date(ano, int(m[2]), int(m[1]))
        m = re.search(r"(\d{1,2})\s+([A-Z]+)\s*$", n)
        if m and m[2].lower() in MESES:
            d = date(ano, MESES[m[2].lower()], int(m[1]))
            return d, d
    except ValueError:
        pass
    return None, None


def percorrer(raiz):
    """
    Devolve (turmas, ignorados). Cada turma: {chave, ano, mes, pasta, caminho, inicio_pasta, fim_pasta, alunos:[...], avisos:[...]}.
    Cada aluno: {pasta, nome_pasta, modalidade_pasta, caminho, arquivos:[nomes válidos]}.
    """
    turmas, ignorados = [], []
    for ano_s in _subpastas(raiz):
        if not ano_s.isdigit():
            continue
        ano = int(ano_s)
        for mes_s in _subpastas(os.path.join(raiz, ano_s)):
            m = re.match(r"(\d{1,2})\s*-", mes_s)
            mes = int(m[1]) if m else 0
            for pasta in _subpastas(os.path.join(raiz, ano_s, mes_s)):
                cam = os.path.join(raiz, ano_s, mes_s, pasta)
                turma = {"chave": f"{ano}-{mes:02d}-{chave_de_comparacao(pasta).replace(' ', '-')}", "ano": ano, "mes": mes, "mes_pasta": mes_s,
                         "pasta": pasta, "caminho": cam, "alunos": [], "avisos": [], "arquivos_turma": []}
                turma["inicio_pasta"], turma["fim_pasta"] = dias_da_pasta(pasta, ano, mes) if mes else (None, None)
                for f in _arquivos(cam):
                    (ignorados if ignorar(f) else turma["arquivos_turma"]).append(os.path.join(cam, f) if ignorar(f) else f)
                for sub in _subpastas(cam):
                    up = sem_acento(sub).upper()
                    if up.startswith("CERTIFICADO"):
                        turma["avisos"].append("pasta CERTIFICADOS ignorada (conferir manualmente)")
                        continue
                    if up.startswith("FORMA") or up.startswith("RECICL"):
                        modalidade = "FORMACAO" if up.startswith("FORMA") else "RECICLAGEM"
                        for aluno in _subpastas(os.path.join(cam, sub)):
                            turma["alunos"].append(_aluno(os.path.join(cam, sub, aluno), aluno, modalidade, ignorados))
                    else:   # pasta de aluno direto na turma (sem Formação/Reciclagem): modalidade desconhecida
                        turma["alunos"].append(_aluno(os.path.join(cam, sub), sub, "", ignorados))
                turmas.append(turma)
    return turmas, ignorados


def _aluno(caminho, nome, modalidade, ignorados):
    validos = []
    for f in _arquivos(caminho):
        (ignorados if ignorar(f) else validos).append(os.path.join(caminho, f) if ignorar(f) else f)
    return {"caminho": caminho, "nome_pasta": nome, "modalidade_pasta": modalidade, "arquivos": validos}


def tipo_do_arquivo(nome):
    n = sem_acento(nome).upper()
    for k, t in (("CERTIFICADO", "certificado"), ("CERTID", "certidao"), ("NOTA FISCAL", "nota_fiscal"), ("ANTECEDENTES", "antecedentes"),
                 ("CNH", "cnh"), ("RG", "rg"), ("IDENTIDADE", "rg"), ("CPF", "cpf"), ("ENSINO", "ensino_medio"), ("FOTO", "foto"), ("SELFIE", "foto")):
        if k in n:
            return t
    return "outro"


def tokens_do_nome(nome):
    return [t for t in chave_de_comparacao(nome).split() if len(t) > 2 and t not in ("dos", "das", "del")]


def nome_confere(nome_pasta, texto_norm):
    """Fração dos nomes da pasta que aparece no texto do certificado (para achar 'nome divergente')."""
    toks = tokens_do_nome(nome_pasta)
    if not toks or not texto_norm:
        return None
    return sum(1 for t in toks if t in texto_norm) / len(toks)


def moda(valores):
    c = Counter(v for v in valores if v)
    return c.most_common(1)[0][0] if c else None


def nome_padrao(nome_pasta):
    return padronizar_nome_proprio(re.sub(r"\s+", " ", nome_pasta.replace("_", " ")).strip())

