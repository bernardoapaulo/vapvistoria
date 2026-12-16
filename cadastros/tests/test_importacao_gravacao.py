"""Importação dos alunos antigos, fase 2 (gravação a partir das planilhas). Só dados FICTÍCIOS."""
import csv
import os
import shutil
import tempfile
from datetime import date
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from cadastros.models import Aluno, Origem, Turma
from contas.management.commands.extrair_alunos_antigos import COLUNAS_ALUNO, COLUNAS_TURMA

CPF_A, CPF_B = "529.982.247-25", "111.444.777-35"


class BaseImportacao(TestCase):
    def setUp(self):
        self.pasta = tempfile.mkdtemp(prefix="planilhas_")
        self.addCleanup(shutil.rmtree, self.pasta, ignore_errors=True)
        self.turmas = [
            self.t("Turma 01 e 02 (03/2025) - Formação", "01/03/2025", "02/03/2025", "Formação", carga="20"),
            self.t("Turma 05 e 06 (09/2025) - Formação", "05/09/2025", "06/09/2025", "Formação", carga="20"),
            self.t("Turma 05 e 06 (09/2025) - Reciclagem", "05/09/2025", "06/09/2025", "Reciclagem", carga="10"),
        ]
        self.alunos = [
            self.a(1, "Maria Exemplo", CPF_A, self.turmas[0], nasc="10/05/1990", cidade="Cidade Modelo", celular="(27) 99999-0000"),
            self.a(2, "Maria Exemplo", CPF_A, self.turmas[2]),                    # a mesma pessoa, turma mais recente
            self.a(3, "Jose Teste", CPF_B, self.turmas[1]),
            self.a(4, "Ana Sem Cpf", "", self.turmas[1]),
        ]
        self.gravar_csv()

    @staticmethod
    def t(nome, ini, fim, modalidade, carga="", origem="certificados dos alunos"):
        return {"importar": "sim", "turma_chave": nome, "pasta_turma": "TURMA X", "modalidade": modalidade, "turma_sugerida": nome,
                "data_inicio": ini, "data_termino": fim, "origem_das_datas": origem, "carga_horaria": carga}

    @staticmethod
    def a(linha, nome, cpf, turma, **extra):
        d = {"importar": "sim", "linha": linha, "turma_sugerida": turma["turma_sugerida"], "modalidade": turma["modalidade"], "nome": nome,
             "cpf": cpf, "data_nascimento": "", "celular": "", "email": "", "cidade": "", "bairro": "", "rua": "", "numero": "", "cep": ""}
        d.update(extra)
        return d

    def gravar_csv(self):
        for nome, cols, linhas in (("revisao_turmas.csv", COLUNAS_TURMA, self.turmas), ("revisao_alunos.csv", COLUNAS_ALUNO, self.alunos)):
            with open(os.path.join(self.pasta, nome), "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, cols, delimiter=";", extrasaction="ignore", restval="")
                w.writeheader()
                w.writerows(linhas)

    def rodar(self, *args):
        saida = StringIO()
        call_command("importar_alunos_antigos", f"--pasta={self.pasta}", *args, stdout=saida)
        return saida.getvalue()


class SimulacaoTest(BaseImportacao):
    def test_simulacao_e_o_padrao_e_nao_grava_nada(self):
        saida = self.rodar()
        self.assertIn("SIMULAÇÃO", saida)
        self.assertIn("alunos criados: 3", saida)                     # mostra o que seria feito
        self.assertEqual((Turma.objects.count(), Aluno.objects.count()), (0, 0))
        self.assertFalse(os.path.exists(os.path.join(self.pasta, "relatorio_importacao.txt")))

    def test_sem_planilhas_avisa(self):
        shutil.rmtree(self.pasta)
        os.makedirs(self.pasta)
        with self.assertRaises(CommandError):
            self.rodar()

    def test_recusa_banco_que_nao_e_sqlite_local(self):
        with mock.patch("django.db.backends.sqlite3.base.DatabaseWrapper.vendor", "postgresql"):
            with self.assertRaises(CommandError) as erro:
                self.rodar("--gravar")
        self.assertIn("banco-nao-local", str(erro.exception))
        self.assertEqual(Aluno.objects.count(), 0)


class GravacaoTest(BaseImportacao):
    def gravar(self):
        with mock.patch("contas.management.commands.importar_alunos_antigos.Command._backup"):
            return self.rodar("--gravar")

    def test_grava_turmas_e_alunos_marcados_como_importados(self):
        self.gravar()
        self.assertEqual((Turma.objects.count(), Aluno.objects.count()), (3, 3))
        turma = Turma.objects.get(nome="Turma 05 e 06 (09/2025) - Reciclagem")
        self.assertEqual((turma.data_inicio, turma.data_termino, turma.carga_horaria, turma.origem), (date(2025, 9, 5), date(2025, 9, 6), None, Origem.IMPORTADO))
        do_curso = turma.alunos.select_related("curso")          # curso e carga agora ficam no aluno
        self.assertEqual({(a.curso.nome, a.carga_horaria) for a in do_curso}, {("Reciclagem em Vistoria Veicular", 10)})
        self.assertEqual((turma.status, turma.datas_aproximadas, turma.provisoria), ("concluida", False, False))
        self.assertEqual(turma.importado_em, date.today())
        self.assertTrue(all(a.origem == Origem.IMPORTADO and a.importado_em for a in Aluno.objects.all()))
        self.assertFalse(any(a.cobranca_ativa for a in Aluno.objects.all()))      # alunos antigos: sem cobrança no sistema
        self.assertFalse(Aluno.objects.filter(turma__provisoria=True).exists())

    def test_idempotente_rodar_duas_vezes_nao_duplica(self):
        self.gravar()
        saida = self.gravar()
        self.assertEqual((Turma.objects.count(), Aluno.objects.count()), (3, 3))
        self.assertIn("turmas já existentes: 3", saida)
        self.assertIn("alunos já existentes (ignorados): 3", saida)
        self.assertNotIn("alunos criados:", saida)

    def test_campos_ausentes_ficam_em_branco_nunca_inventados(self):
        self.gravar()
        jose = Aluno.objects.get(cpf=CPF_B)
        self.assertEqual((jose.data_nascimento, jose.celular, jose.email, jose.cidade, jose.bairro, jose.endereco, jose.sexo), (None, "", "", "", "", "", ""))
        ana = Aluno.objects.get(nome="Ana Sem Cpf")
        self.assertIsNone(ana.cpf)

    def test_pessoa_repetida_entra_uma_vez_na_turma_mais_recente_com_nota(self):
        self.gravar()
        marias = Aluno.objects.filter(cpf=CPF_A)
        self.assertEqual(marias.count(), 1)
        maria = marias.get()
        self.assertEqual(maria.turma.nome, "Turma 05 e 06 (09/2025) - Reciclagem")
        self.assertIn("Turma 01 e 02 (03/2025) - Formação", maria.observacoes)

    def test_dados_do_aluno_e_padronizacao(self):
        self.alunos[2]["cidade"] = " cidade  MODELO "
        self.alunos[2]["cpf"] = "11144477735"
        self.alunos[2]["data_nascimento"] = "01/02/1999"
        self.gravar_csv()
        self.gravar()
        jose = Aluno.objects.get(nome="Jose Teste")
        self.assertEqual((jose.cpf, jose.cidade, jose.data_nascimento), (CPF_B, "Cidade Modelo", date(1999, 2, 1)))

    def test_turma_sem_data_nao_e_importada_e_vira_pendencia(self):
        self.turmas[1]["data_inicio"] = ""
        self.gravar_csv()
        saida = self.gravar()
        self.assertFalse(Turma.objects.filter(nome__contains="Formação", nome__startswith="Turma 05").exists())
        self.assertIn("turmas sem data (não importadas): 1", saida)
        self.assertIn("Pendências para revisão manual: 1", saida)
        self.assertEqual(Aluno.objects.filter(nome__in=["Jose Teste", "Ana Sem Cpf"]).count(), 0)

    def test_coluna_importar_nao_deixa_a_linha_de_fora(self):
        self.alunos[3]["importar"] = "não"
        self.turmas[0]["importar"] = "NÃO"
        self.gravar_csv()
        self.gravar()
        self.assertFalse(Aluno.objects.filter(nome="Ana Sem Cpf").exists())
        self.assertFalse(Turma.objects.filter(nome__contains="(03/2025)").exists())

    def test_cadastro_manual_com_o_mesmo_cpf_nao_e_alterado(self):
        turma = Turma.objects.create(nome="Turma Manual", data_inicio=date(2026, 1, 1), curso_outro="x")
        manual = Aluno.objects.create(nome="Maria Cadastrada Antes", cpf=CPF_A, celular="1", turma=turma)
        saida = self.gravar()
        manual.refresh_from_db()
        self.assertEqual((manual.nome, manual.turma, manual.origem), ("Maria Cadastrada Antes", turma, "manual"))
        self.assertEqual(Aluno.objects.filter(cpf=CPF_A).count(), 1)
        self.assertIn("cadastro manual", saida)

    def test_erro_numa_turma_nao_desfaz_as_outras(self):
        original = Aluno.save
        def falha(self, *a, **k):
            if self.nome == "Ana Sem Cpf":
                raise RuntimeError("falha simulada")
            return original(self, *a, **k)
        with mock.patch.object(Aluno, "save", falha):
            with self.assertRaises(RuntimeError):
                self.gravar()
        # a turma que falhou foi desfeita por inteiro; as turmas anteriores (em ordem de data) ficaram gravadas
        self.assertFalse(Turma.objects.filter(nome="Turma 05 e 06 (09/2025) - Formação").exists())
        self.assertTrue(Turma.objects.filter(nome="Turma 01 e 02 (03/2025) - Formação").exists())

    def test_saida_e_relatorio_nao_trazem_dados_pessoais(self):
        saida = self.gravar()
        relatorio = open(os.path.join(self.pasta, "relatorio_importacao.txt"), encoding="utf-8").read()
        for texto in (saida, relatorio):
            for proibido in (CPF_A, CPF_B, "52998224725", "Maria", "Jose", "Ana", "99999"):
                self.assertNotIn(proibido, texto)

    def test_com_gravar_faz_backup_do_sqlite(self):
        with mock.patch("contas.management.commands.importar_alunos_antigos.Command._backup") as backup:
            self.rodar("--gravar")
            backup.assert_called_once()
        with mock.patch("contas.management.commands.importar_alunos_antigos.Command._backup") as backup:
            self.rodar()
            backup.assert_not_called()
