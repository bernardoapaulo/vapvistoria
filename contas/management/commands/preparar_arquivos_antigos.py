"""
Gera NESTE COMPUTADOR as cópias comprimidas dos documentos dos alunos antigos, para você conferir antes de enviar.
Não grava no banco, não envia nada e não altera a pasta de origem.

  python manage.py preparar_arquivos_antigos "C:\\pasta de origem" --pasta importacao_local/so_2026

Saída (dados pessoais; fora do git): <saida>/<linha - nome>/<campo>.<ext>, <saida>/manifesto.csv e
<saida>/ficaram_de_fora.csv. Na tela aparecem só contagens.
"""
import csv
import os
import shutil
from collections import Counter, defaultdict

from django.core.management.base import BaseCommand, CommandError

from cadastros.importacao import arquivos as A
from cadastros.importacao import leitura as L

from .importar_alunos_antigos import _importar, _ler, _txt

COLUNAS_MANIFESTO = ["linha", "campo", "arquivo", "tamanho", "tamanho_original", "origens"]
COLUNAS_FORA = ["linha", "nome", "arquivo", "motivo"]


def pastas_por_linha(origem):
    """A mesma numeração de `extrair_alunos_antigos`: linha da planilha → pasta do aluno."""
    turmas, _ = L.percorrer(origem)
    saida, n = {}, 0
    for t in turmas:
        for a in t["alunos"]:
            n += 1
            saida[n] = (t["chave"], a)
    return saida


class Command(BaseCommand):
    help = "Comprime e organiza (só localmente) os documentos dos alunos antigos para conferência."

    def add_arguments(self, parser):
        parser.add_argument("origem")
        parser.add_argument("--pasta", default="importacao_local", help="Pasta com a planilha revisao_alunos.csv.")
        parser.add_argument("--saida", default="importacao_local/arquivos_prontos")

    def handle(self, *args, origem, pasta, saida, **opcoes):
        planilha = os.path.join(pasta, "revisao_alunos.csv")
        if not os.path.isdir(origem) or not os.path.isfile(planilha):
            raise CommandError("Pasta de origem ou planilha revisao_alunos.csv não encontrada.")
        if os.path.abspath(saida).startswith(os.path.abspath(origem)):
            raise CommandError("A saída não pode ficar dentro da pasta de origem.")
        pastas = pastas_por_linha(origem)
        alunos = [a for a in _ler(planilha) if _importar(a)]
        for a in alunos:
            chave, _ = pastas.get(int(a["linha"]), (None, None))
            if chave != _txt(a["turma_chave"]):
                raise CommandError(f"A pasta de origem não bate com a planilha (linha {a['linha']}). Rode a extração de novo.")
        if os.path.isdir(saida):
            shutil.rmtree(saida)                 # só contém cópias geradas por este comando
        os.makedirs(saida)

        planos, fora = [], []
        for a in alunos:
            linha, nome = int(a["linha"]), _txt(a["nome"])
            pasta_aluno = pastas[linha][1]["caminho"]
            por_campo = defaultdict(list)
            for f in sorted(pastas[linha][1]["arquivos"]):
                campo = A.campo_do_arquivo(f)
                if campo:
                    por_campo[campo].append(f)
                else:
                    fora.append((linha, nome, os.path.join(pasta_aluno, f), "tipo não identificado ou sem campo no cadastro"))
            for campo, lista in por_campo.items():
                if campo == "certificado":
                    lista = sorted(lista, key=A.ordem_do_certificado)[:1]          # um certificado por aluno
                elif campo == "foto":
                    for extra in lista[1:]:
                        fora.append((linha, nome, os.path.join(pasta_aluno, extra), "só cabe uma foto"))
                    lista = lista[:1]
                elif campo == "documento_identificacao":
                    lista = sorted(lista, key=A.ordem_da_identificacao)
                planos.append((linha, nome, campo, [os.path.join(pasta_aluno, f) for f in lista]))

        pptx = [c for _, _, _, cs in planos for c in cs if c.lower().endswith(".pptx")]
        if pptx and not A.achar_libreoffice():
            self.stdout.write("Atenção: LibreOffice não encontrado; os certificados .pptx ficarão de fora.")
        convertidos = A.converter_pptx(pptx)

        manifesto, stats, antes, depois = [], Counter(), 0, 0
        for linha, nome, campo, caminhos in planos:
            fontes, vistos, original = [], set(), 0
            for c in caminhos:
                ext = os.path.splitext(c)[1].lower()
                if ext == ".pptx":
                    if c not in convertidos:
                        fora.append((linha, nome, c, "não foi possível converter o .pptx"))
                        continue
                    original += os.path.getsize(c)
                    ext, dados = ".pdf", convertidos[c]
                else:
                    with open(c, "rb") as f:                  # somente leitura
                        dados = f.read()
                    original += len(dados)
                if dados not in vistos:                       # arquivos idênticos entram uma vez
                    vistos.add(dados)
                    fontes.append((ext, dados))
            if not fontes:
                continue
            try:
                ext, conteudo = A.montar(campo, fontes)
            except Exception as erro:          # um arquivo ruim não derruba os outros
                for c in caminhos:
                    fora.append((linha, nome, c, f"não processado ({type(erro).__name__})"))
                stats[f"não processados: {campo}"] += 1
                continue
            limpo = "".join(ch for ch in nome if ch.isalnum() or ch == " ").strip()[:60]
            relativo = f"{linha:03d} - {limpo}/{campo}.{ext}"
            os.makedirs(os.path.join(saida, os.path.dirname(relativo)), exist_ok=True)
            with open(os.path.join(saida, relativo), "wb") as f:
                f.write(conteudo)
            manifesto.append((linha, campo, relativo, len(conteudo), original, len(fontes)))
            stats[f"prontos: {campo}"] += 1
            antes += original
            depois += len(conteudo)

        for arquivo, colunas, linhas in (("manifesto.csv", COLUNAS_MANIFESTO, manifesto), ("ficaram_de_fora.csv", COLUNAS_FORA, fora)):
            with open(os.path.join(saida, arquivo), "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f, delimiter=";")
                w.writerow(colunas)
                w.writerows(linhas)
        for chave, valor in sorted(stats.items()):
            self.stdout.write(f"{chave}: {valor}")
        self.stdout.write(f"arquivos prontos: {len(manifesto)} | ficaram de fora: {len(fora)}")
        self.stdout.write(f"tamanho: {antes / 1e6:.1f} MB de origem -> {depois / 1e6:.1f} MB prontos")
        self.stdout.write(self.style.SUCCESS(f"Confira em '{saida}'. Nada foi gravado no banco nem enviado."))
