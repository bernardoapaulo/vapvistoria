"""
FASE 2 da importação dos alunos antigos: lê as planilhas de revisão (já corrigidas por você), NÃO os documentos.

  python manage.py importar_alunos_antigos                 # simulação (padrão): mostra o que seria criado, não grava nada
  python manage.py importar_alunos_antigos --gravar        # grava de verdade (antes, copia o banco SQLite para backups/)

- Idempotente: rodar de novo não duplica turmas nem alunos (aluno = CPF; sem CPF = nome + turma).
- Uma transação por turma. Registros marcados com origem "importado" e a data da importação.
- Vazio fica vazio (nunca inventa). Turma sem data de início confirmada NÃO é importada (vai para a lista de pendências).
- Pessoa repetida (mesmo CPF em mais de uma turma): entra UMA vez, na turma mais recente; as anteriores vão na observação.
- Coluna "importar" das planilhas: escreva "não" para deixar uma linha de fora.
- Não importa certificados nem documentos (isso é outra etapa). Não usa a turma provisória "Sem turma (migração)".
- Em banco que não seja SQLite local (ex.: produção/Neon) o comando se recusa, a menos que você passe --banco-nao-local.
- O relatório (importacao_local/relatorio_importacao.txt) e a saída trazem só contagens e números de linha da planilha:
  nunca CPF, nomes ou outros dados pessoais.
"""
import csv
import os
import shutil
from collections import Counter, defaultdict
from datetime import date, datetime

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from cadastros.importacao.leitura import cpf_valido
from cadastros import catalogo_cursos as catalogo
from cadastros.models import Aluno, Origem, Turma

NAO = {"nao", "não", "n", "0", "false", "excluir"}


def _txt(v):
    v = (v or "").strip()
    return v[1:] if v[:2] in ("'=", "'+", "'-", "'@") else v        # desfaz a proteção contra fórmula do Excel


def _data(v):
    try:
        return datetime.strptime(_txt(v), "%d/%m/%Y").date()
    except ValueError:
        return None


def _ler(caminho):
    with open(caminho, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))


def _importar(linha):
    return _txt(linha.get("importar", "sim")).lower() not in NAO


class Command(BaseCommand):
    help = "Importa os alunos e turmas antigos a partir das planilhas de revisão. Simulação por padrão; --gravar grava."

    def add_arguments(self, parser):
        parser.add_argument("--pasta", default="importacao_local", help="Pasta com revisao_turmas.csv e revisao_alunos.csv.")
        parser.add_argument("--gravar", action="store_true", help="Grava de verdade (sem isto é só simulação).")
        parser.add_argument("--banco-nao-local", action="store_true",
                            help="Permite gravar em banco que não é o SQLite local (produção). Só use num passo separado e aprovado.")

    def handle(self, *args, pasta, gravar, banco_nao_local, **opcoes):
        turmas_csv, alunos_csv = os.path.join(pasta, "revisao_turmas.csv"), os.path.join(pasta, "revisao_alunos.csv")
        if not (os.path.isfile(turmas_csv) and os.path.isfile(alunos_csv)):
            raise CommandError("Planilhas não encontradas. Rode antes: extrair_alunos_antigos.")
        if connection.vendor != "sqlite" and not banco_nao_local:
            raise CommandError("Este não é o banco SQLite local (parece produção). Importação em produção é um passo separado: "
                               "use --banco-nao-local só depois de aprovado e com backup do banco.")
        if gravar and connection.vendor == "sqlite":
            self._backup()
        hoje = date.today()
        turmas = [t for t in _ler(turmas_csv) if _importar(t)]
        alunos = [a for a in _ler(alunos_csv)]
        stats = Counter()
        pendencias = []
        por_turma = defaultdict(list)
        for a in alunos:
            if not _importar(a):
                stats["alunos fora (coluna importar)"] += 1
                continue
            por_turma[_txt(a["turma_sugerida"])].append(a)
        inicio_turma = {_txt(t["turma_sugerida"]): _data(t["data_inicio"]) for t in turmas}
        principal = self._principais(por_turma, inicio_turma)
        for t in sorted(turmas, key=lambda x: (_data(x["data_inicio"]) or date.max, x["turma_sugerida"])):
            nome = _txt(t["turma_sugerida"])
            if _data(t["data_inicio"]) is None:
                stats["turmas sem data (não importadas)"] += 1
                stats["alunos de turmas sem data (não importados)"] += len(por_turma.get(nome, []))
                pendencias.append(f"turma sem data de início, linha da planilha de turmas: {t.get('turma_chave', '?')}")
                continue
            with transaction.atomic():
                self._turma(t, por_turma.get(nome, []), principal, stats, pendencias, hoje)
                if not gravar:
                    transaction.set_rollback(True)             # simulação: faz tudo e desfaz, para o resultado ser fiel
        self._relatorio(pasta, stats, pendencias, gravar)

    # ---------------------------------------------------------------------------------------------------------
    @staticmethod
    def _principais(por_turma, inicio_turma):
        """Para cada CPF repetido, a linha (número) da turma mais recente: só ela vira cadastro; as outras viram observação."""
        por_cpf = defaultdict(list)
        for nome, ls in por_turma.items():
            for a in ls:
                cpf = cpf_valido(_txt(a["cpf"]))
                if cpf:
                    por_cpf[cpf].append((inicio_turma.get(nome) or date.min, int(a["linha"]), nome, _txt(a["modalidade"])))
        saida = {}
        for cpf, ls in por_cpf.items():
            ls.sort()
            saida[cpf] = {"linha": ls[-1][1], "anteriores": [f"{n}" for _, _, n, _ in ls[:-1]]}
        return saida

    def _turma(self, t, linhas, principal, stats, pendencias, hoje):
        nome = _txt(t["turma_sugerida"])
        inicio, fim = _data(t["data_inicio"]), _data(t["data_termino"])
        status = self._status(inicio, fim, hoje)
        aproximada = "conferir" in _txt(t.get("origem_das_datas", "")).lower()
        modalidade = _txt(t["modalidade"])
        carga = _txt(t.get("carga_horaria", ""))
        carga = int(carga) if carga.isdigit() else None
        # o curso é do aluno; sem modalidade clara, fica "sem curso" para ser completado
        nome_curso = {"Formação": catalogo.FORMACAO, "Reciclagem": catalogo.RECICLAGEM}.get(modalidade)
        curso = catalogo.obter_curso(nome_curso) if nome_curso else None
        turma = Turma.objects.filter(nome=nome).first()
        if turma:
            stats["turmas já existentes"] += 1
        else:
            turma = Turma.objects.create(
                nome=nome, data_inicio=inicio, data_termino=fim, datas_aproximadas=aproximada,
                status=status, origem=Origem.IMPORTADO, importado_em=hoje,
                observacoes="Turma antiga importada da pasta de arquivos (" + _txt(t.get("pasta_turma", "")) + ").")
            stats["turmas criadas"] += 1
        for a in linhas:
            self._aluno(a, turma, principal, stats, pendencias, hoje, curso, carga)

    @staticmethod
    def _status(inicio, fim, hoje):
        if fim and fim < hoje or (not fim and inicio < hoje):
            return Turma.Status.CONCLUIDA
        if inicio <= hoje:
            return Turma.Status.EM_ANDAMENTO
        return Turma.Status.PLANEJADA

    def _aluno(self, a, turma, principal, stats, pendencias, hoje, curso=None, carga=None):
        linha = int(a["linha"])
        cpf = cpf_valido(_txt(a["cpf"]))
        if cpf and principal[cpf]["linha"] != linha:
            stats["duplicados evitados (mesma pessoa em turma mais recente)"] += 1
            return
        nome = _txt(a["nome"])
        if not nome:
            stats["alunos sem nome (pendência)"] += 1
            pendencias.append(f"aluno sem nome, linha {linha}")
            return
        existente = Aluno.objects.filter(cpf=cpf).first() if cpf else Aluno.objects.filter(nome__iexact=nome, turma=turma).first()
        if existente:
            stats["alunos já existentes (ignorados)" if existente.origem == Origem.IMPORTADO else "alunos já existentes de cadastro manual (ignorados)"] += 1
            if existente.origem != Origem.IMPORTADO:
                pendencias.append(f"CPF já cadastrado manualmente, não alterado, linha {linha}")
            return
        observacoes = ""
        if cpf and principal[cpf]["anteriores"]:
            observacoes = "Também cursou: " + "; ".join(principal[cpf]["anteriores"]) + "."
            stats["alunos com turmas anteriores anotadas"] += 1
        aluno = Aluno(
            nome=nome, cpf=cpf or None, data_nascimento=_data(a["data_nascimento"]), celular=_txt(a["celular"]), email=_txt(a["email"]),
            endereco=_txt(a["rua"]), numero=_txt(a["numero"]), bairro=_txt(a["bairro"]), cidade=_txt(a["cidade"]), cep=_txt(a["cep"]),
            turma=turma, curso=curso, carga_horaria=carga or (curso.carga_horaria if curso else None), observacoes=observacoes, origem=Origem.IMPORTADO, importado_em=hoje,
            cobranca_ativa=False)      # curso antigo: já pago e controlado fora do sistema (não vira devedor nem recebimento)
        aluno.clean()                  # só padroniza (CPF, CEP, cidade, bairro); campos em branco continuam em branco
        aluno.save()
        stats["alunos criados"] += 1
        if not cpf:
            stats["alunos criados sem CPF (revisar)"] += 1
        vazios = [c for c, v in (("nascimento", aluno.data_nascimento), ("celular", aluno.celular), ("cidade", aluno.cidade)) if not v]
        if vazios:
            stats["alunos criados com dados em branco"] += 1

    def _backup(self):
        origem = settings.DATABASES["default"]["NAME"]
        os.makedirs("backups", exist_ok=True)
        destino = os.path.join("backups", f"db_antes_da_importacao_{datetime.now():%Y%m%d_%H%M%S}.sqlite3")
        shutil.copy2(origem, destino)
        self.stdout.write(f"Backup do banco copiado para {destino}")

    def _relatorio(self, pasta, stats, pendencias, gravar):
        linhas = ["RELATÓRIO DA IMPORTAÇÃO (somente contagens e números de linha; sem dados pessoais)",
                  "MODO: GRAVOU NO BANCO" if gravar else "MODO: SIMULAÇÃO (nada foi gravado). Para gravar: --gravar"]
        linhas += [f"{k}: {v}" for k, v in sorted(stats.items())]
        linhas += ["Pendências para revisão manual: %d" % len(pendencias)] + [f"  - {p}" for p in pendencias[:200]]
        linhas.append("Para desfazer: restaure a cópia do banco em backups/ (feita automaticamente antes de gravar).")
        texto = "\n".join(linhas)
        if gravar:
            with open(os.path.join(pasta, "relatorio_importacao.txt"), "w", encoding="utf-8") as f:
                f.write(texto + "\n")
        self.stdout.write(texto)
