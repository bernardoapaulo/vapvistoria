"""
FASE 1 da importação dos alunos antigos: LÊ a pasta de origem (somente leitura) e gera planilhas de REVISÃO locais.
NÃO grava nada no banco. Os CSV ficam em `importacao_local/` (fora do git) e levam dados pessoais: guarde-os só neste computador.

Uso:  python manage.py extrair_alunos_antigos "C:\\caminho\\da\\pasta" [--saida importacao_local]

Tudo roda localmente (sem OCR nem serviços externos): só se lê o texto que já existe nos PDFs, .pptx e .docx. O relatório
.txt traz só contagens (nunca CPF, RG ou nomes).
"""
import csv
import os
from collections import Counter, defaultdict
from datetime import date

from django.core.management.base import BaseCommand, CommandError

from cadastros.importacao import leitura as L
from dashboard.exportacao import texto_seguro

MODALIDADE = {"FORMACAO": "Formação", "RECICLAGEM": "Reciclagem", "": "(não informada)"}
COLUNAS_ALUNO = [
    "importar", "linha", "ano", "mes", "pasta_turma", "turma_chave", "modalidade", "turma_sugerida", "nome", "cpf", "data_nascimento", "celular",
    "email", "cidade", "bairro", "rua", "numero", "cep", "carga_horaria", "periodo_inicio", "periodo_fim", "certificado_arquivo",
    "certificado_formato", "outros_arquivos", "fontes", "pessoa_grupo", "situacao", "observacoes",
]
COLUNAS_TURMA = [
    "importar", "turma_chave", "ano", "mes", "pasta_turma", "modalidade", "turma_sugerida", "data_inicio", "data_termino", "origem_das_datas",
    "carga_horaria", "alunos", "com_certificado_lido", "status_sugerido", "situacao", "observacoes",
]
PREFERENCIA = {".pdf": 0, ".jpeg": 1, ".jpg": 1, ".png": 1, ".pptx": 2}


def fmt(d):
    return d.strftime("%d/%m/%Y") if d else ""


def nome_da_turma(pasta, ano, mes, modalidade):
    base = " ".join(pasta.replace("_", " ").split())
    base = base[:1].upper() + base[1:].lower() if base.isupper() else base
    return f"{base} ({mes:02d}/{ano}) - {MODALIDADE[modalidade]}"[:100]


class Command(BaseCommand):
    help = "Lê a pasta dos alunos antigos (somente leitura) e gera planilhas de revisão LOCAIS. Não grava no banco."

    def add_arguments(self, parser):
        parser.add_argument("origem", help="Pasta de origem (ano > mês > turma > FORMAÇÃO/RECICLAGEM > aluno).")
        parser.add_argument("--saida", default="importacao_local", help="Pasta de saída dos CSV (padrão: importacao_local, fora do git).")

    def handle(self, *args, origem, saida, **opcoes):
        if not os.path.isdir(origem):
            raise CommandError("Pasta de origem não encontrada.")
        os.makedirs(saida, exist_ok=True)
        turmas, ignorados = L.percorrer(origem)
        linhas, resumo_turmas = [], []
        hoje = date.today()
        n = 0
        for t in turmas:
            por_mod = defaultdict(list)
            for a in t["alunos"]:
                n += 1
                linha = self._aluno(t, a, n)
                por_mod[a["modalidade_pasta"]].append(linha)
                linhas.append(linha)
            for mod in (por_mod or {"": []}):
                resumo_turmas.append(self._turma(t, mod, por_mod.get(mod, []), hoje))
        self._duplicados(linhas)
        self._gravar(os.path.join(saida, "revisao_alunos.csv"), COLUNAS_ALUNO, linhas)
        self._gravar(os.path.join(saida, "revisao_turmas.csv"), COLUNAS_TURMA, resumo_turmas)
        self._relatorio(os.path.join(saida, "relatorio_extracao.txt"), turmas, linhas, resumo_turmas, ignorados)
        self.stdout.write(self.style.SUCCESS(
            f"Planilhas geradas em '{saida}': {len(resumo_turmas)} turmas e {len(linhas)} alunos. Nada foi gravado no banco."))

    # ---------------------------------------------------------------------------------------------------------
    def _aluno(self, t, a, n):
        obs, sit, fontes = [], [], []
        certs = sorted((f for f in a["arquivos"] if L.tipo_do_arquivo(f) == "certificado"),
                       key=lambda f: ("EDITAVEL" in L.sem_acento(f).upper(), PREFERENCIA.get(os.path.splitext(f)[1].lower(), 9)))
        cert, cert_arq = {}, ""
        for f in certs:
            cert_arq = cert_arq or f
            dados = L.ler_certificado(os.path.join(a["caminho"], f))
            if dados:
                cert, cert_arq = dados, f
                break
        formato = os.path.splitext(cert_arq)[1].lower().strip(".") if cert_arq else ""
        if cert:
            fontes.append("certificado")
        certidao = {}
        for f in (x for x in a["arquivos"] if L.tipo_do_arquivo(x) == "certidao" and x.lower().endswith(".pdf")):
            d = L.ler_certidao(os.path.join(a["caminho"], f))
            if d.get("nome") or d.get("cpfs"):
                certidao = d
                fontes.append("certidão negativa")
                break
        # CPF: só se houver um único valor válido entre as fontes
        cpfs = set(cert.get("cpfs", ())) | set(certidao.get("cpfs", ()))
        cpf = next(iter(cpfs)) if len(cpfs) == 1 else ""
        if len(cpfs) > 1:
            sit.append("CPF conflitante")
            obs.append("CPFs diferentes nos documentos: escolha o correto")
        # nome: pasta é a referência; confere com os documentos
        nome = L.nome_padrao(a["nome_pasta"])
        for rotulo, texto in (("certificado", cert.get("texto_norm")), ("certidão", L.chave_de_comparacao(certidao.get("nome", "")))):
            fr = L.nome_confere(a["nome_pasta"], texto)
            if fr is not None and fr < 0.6:
                sit.append("nome divergente")
                obs.append(f"nome da pasta não bate com o do(a) {rotulo}")
        # endereço
        rua, numero, bairro = certidao.get("logradouro", ""), certidao.get("numero", ""), certidao.get("bairro", "")
        mod = a["modalidade_pasta"]
        if cert.get("modalidade") and mod and cert["modalidade"] != mod:
            sit.append("modalidade divergente")
            obs.append("modalidade do certificado difere da pasta")
        if not mod:
            sit.append("modalidade desconhecida")
        if cert_arq and not cert:
            obs.append("certificado sem texto legível (imagem): dados a preencher à mão")
        if formato == "pptx":
            obs.append("certificado em .pptx (precisa virar PDF para anexar)")
        if not cert_arq:
            sit.append("sem certificado")
        outros = [f for f in a["arquivos"] if L.tipo_do_arquivo(f) != "certificado"]
        faltando = [c for c, v in (("cpf", cpf), ("nascimento", certidao.get("nascimento")), ("celular", certidao.get("celular")),
                                    ("cidade", certidao.get("cidade"))) if not v]
        if faltando:
            sit.append("campo faltando")
            obs.append("faltando: " + ", ".join(faltando))
        return {
            "importar": "sim", "linha": n, "ano": t["ano"], "mes": t["mes"], "pasta_turma": t["pasta"], "turma_chave": t["chave"], "modalidade": MODALIDADE[mod],
            "turma_sugerida": nome_da_turma(t["pasta"], t["ano"], t["mes"], mod), "nome": nome, "cpf": cpf,
            "data_nascimento": fmt(certidao.get("nascimento")), "celular": certidao.get("celular", ""), "email": certidao.get("email", ""),
            "cidade": L.padronizar_nome_proprio(certidao.get("cidade", "")), "bairro": L.padronizar_nome_proprio(bairro),
            "rua": L.padronizar_nome_proprio(rua), "numero": numero, "cep": certidao.get("cep", ""), "carga_horaria": cert.get("carga") or "",
            "periodo_inicio": fmt(cert.get("inicio")), "periodo_fim": fmt(cert.get("fim")),
            "certificado_arquivo": os.path.relpath(os.path.join(a["caminho"], cert_arq), os.path.dirname(os.path.dirname(os.path.dirname(t["caminho"])))) if cert_arq else "",
            "certificado_formato": formato, "outros_arquivos": len(outros), "fontes": "; ".join(fontes) or "só a pasta",
            "pessoa_grupo": "", "situacao": "; ".join(dict.fromkeys(sit)) or "ok", "observacoes": " | ".join(obs),
            "_nome_norm": L.chave_de_comparacao(a["nome_pasta"]),
        }

    def _turma(self, t, mod, alunos, hoje):
        obs, sit = list(t["avisos"]), []
        periodos = [(a["periodo_inicio"], a["periodo_fim"]) for a in alunos if a["periodo_inicio"]]
        cert_p = L.moda(periodos)
        ini_pasta, fim_pasta = t["inicio_pasta"], t["fim_pasta"]
        if cert_p:
            inicio, termino, origem = cert_p[0], cert_p[1], "certificados dos alunos"
            if len(set(periodos)) > 1:
                sit.append("datas divergentes")
                obs.append("alunos com períodos diferentes nos certificados")
            if ini_pasta and (fmt(ini_pasta), fmt(fim_pasta)) != cert_p:
                sit.append("datas divergentes")
                obs.append("datas do certificado diferem das deduzidas pela pasta")
        elif ini_pasta:
            inicio, termino, origem = fmt(ini_pasta), fmt(fim_pasta), "deduzidas pelo nome da pasta (conferir)"
            sit.append("datas a confirmar")
        else:
            inicio = termino = origem = ""
            sit.append("datas em branco")
        cargas = L.moda(a["carga_horaria"] for a in alunos)
        fim_d = L.data_br(termino) if termino else None
        return {
            "importar": "sim", "turma_chave": t["chave"], "ano": t["ano"], "mes": t["mes"], "pasta_turma": t["pasta"], "modalidade": MODALIDADE[mod],
            "turma_sugerida": nome_da_turma(t["pasta"], t["ano"], t["mes"], mod), "data_inicio": inicio, "data_termino": termino,
            "origem_das_datas": origem, "carga_horaria": cargas or "", "alunos": len(alunos),
            "com_certificado_lido": sum(1 for a in alunos if a["periodo_inicio"]),
            "status_sugerido": "Concluída" if (fim_d and fim_d < hoje) else "", "situacao": "; ".join(dict.fromkeys(sit)) or "ok",
            "observacoes": " | ".join(dict.fromkeys(obs)),
        }

    def _duplicados(self, linhas):
        por_cpf, por_nome = defaultdict(list), defaultdict(list)
        for l in linhas:
            if l["cpf"]:
                por_cpf[l["cpf"]].append(l)
            por_nome[l["_nome_norm"]].append(l)
        grupo = 0
        for cpf, ls in por_cpf.items():
            nomes = {x["_nome_norm"] for x in ls}
            if len(ls) > 1:
                grupo += 1
                for x in ls:
                    x["pessoa_grupo"] = f"P{grupo:03d}"
                    x["situacao"] = self._somar(x["situacao"], "possível duplicado")
                    x["observacoes"] = (x["observacoes"] + " | " if x["observacoes"] else "") + (
                        f"mesmo CPF em {len(ls)} pastas (mesma pessoa em mais de uma turma)" + ("; NOMES DIFERENTES" if len(nomes) > 1 else ""))
        for nome, ls in por_nome.items():
            if len(ls) > 1 and not all(x["pessoa_grupo"] and x["pessoa_grupo"] == ls[0]["pessoa_grupo"] for x in ls):
                grupo += 1
                for x in ls:
                    x["pessoa_grupo"] = x["pessoa_grupo"] or f"P{grupo:03d}"
                    x["situacao"] = self._somar(x["situacao"], "possível duplicado")
                    x["observacoes"] = (x["observacoes"] + " | " if x["observacoes"] else "") + f"mesmo nome em {len(ls)} pastas (conferir se é a mesma pessoa)"

    @staticmethod
    def _somar(situacao, novo):
        partes = [] if situacao == "ok" else situacao.split("; ")
        return "; ".join(dict.fromkeys(partes + [novo]))

    @staticmethod
    def _gravar(caminho, colunas, linhas):
        with open(caminho, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(colunas)
            for l in linhas:
                w.writerow([texto_seguro(l.get(c, "")) if isinstance(l.get(c, ""), str) else l.get(c, "") for c in colunas])

    def _relatorio(self, caminho, turmas, linhas, resumo_turmas, ignorados):
        sit = Counter()
        for l in linhas:
            for s in l["situacao"].split("; "):
                sit[s] += 1
        pessoas = len({l["pessoa_grupo"] for l in linhas if l["pessoa_grupo"]})
        campos = {c: sum(1 for l in linhas if l[c]) for c in ("cpf", "data_nascimento", "celular", "email", "cidade", "bairro", "rua", "numero", "periodo_inicio")}
        txt = [
            "RELATÓRIO DA EXTRAÇÃO (somente contagens; sem dados pessoais)",
            f"Turmas (pastas): {len(turmas)} | turmas por modalidade: {len(resumo_turmas)} | alunos (pastas): {len(linhas)}",
            f"Arquivos ignorados (temporários e cópias): {len(ignorados)}",
            "Alunos por situação: " + ", ".join(f"{k}={v}" for k, v in sorted(sit.items())),
            f"Grupos de pessoa repetida/possível duplicado: {pessoas}",
            "Campos preenchidos (de %d alunos): " % len(linhas) + ", ".join(f"{k}={v}" for k, v in campos.items()),
            "Turmas por origem das datas: " + ", ".join(f"{k or 'em branco'}={v}" for k, v in sorted(Counter(r["origem_das_datas"] for r in resumo_turmas).items())),
        ]
        with open(caminho, "w", encoding="utf-8") as f:
            f.write("\n".join(txt) + "\n")
        self.stdout.write("\n".join(txt))
