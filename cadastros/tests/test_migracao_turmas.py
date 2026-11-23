"""
Migração dos alunos que já existiam: vão para a turma provisória "Sem turma (migração)", o vínculo com cliente é
informado e removido, e nenhum dado do aluno se perde. Usa o estado REAL do banco antes da migração.
"""
from datetime import date
from io import StringIO
from contextlib import redirect_stdout

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

ANTES = [("cadastros", "0004_turmas_certificados_e_enderecos"), ("atendimentos", "0005_pagamento_calculado")]
DEPOIS = [("cadastros", "0006_remover_cliente_e_exigir_turma"), ("atendimentos", "0006_cliente_opcional_em_capacitacao")]


class AlunosAntigosParaTurmaProvisoriaTest(TransactionTestCase):
    serialized_rollback = True      # devolve os dados criados por migrações (ex.: categorias do financeiro) ao terminar

    def setUp(self):
        executor = MigrationExecutor(connection)
        executor.migrate(ANTES)
        self.apps = executor.loader.project_state(ANTES).apps
        self.addCleanup(self._voltar_ao_atual)

    @staticmethod
    def _voltar_ao_atual():
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_alunos_existentes_vao_para_a_turma_provisoria_sem_perder_dados(self):
        Cliente, Aluno = self.apps.get_model("cadastros", "Cliente"), self.apps.get_model("cadastros", "Aluno")
        cliente = Cliente.objects.create(nome="Cliente Antigo", telefone="1")
        Aluno.objects.create(nome="Aluno Com Cliente", celular="11", cliente=cliente, cpf="529.982.247-25",
                             endereco="Rua A, 1", cep="01001-000", email="a@exemplo.com")
        Aluno.objects.create(nome="Aluno Sem Cliente", celular="22")

        saida = StringIO()
        with redirect_stdout(saida):
            executor = MigrationExecutor(connection)
            executor.migrate(DEPOIS)
        self.assertIn("1 aluno(s) tinham 'cliente vinculado'", saida.getvalue())     # informa quantos vínculos existiam
        self.assertIn("2 aluno(s) colocados na turma provisória", saida.getvalue())

        apps = MigrationExecutor(connection).loader.project_state(DEPOIS).apps
        Aluno, Turma = apps.get_model("cadastros", "Aluno"), apps.get_model("cadastros", "Turma")
        provisoria = Turma.objects.get()
        self.assertEqual((provisoria.nome, provisoria.provisoria), ("Sem turma (migração)", True))
        alunos = list(Aluno.objects.order_by("nome"))
        self.assertEqual([a.turma_id for a in alunos], [provisoria.pk, provisoria.pk])
        antigo = alunos[0]
        self.assertEqual((antigo.nome, antigo.cpf, antigo.endereco, antigo.cep, antigo.email, antigo.celular),
                         ("Aluno Com Cliente", "529.982.247-25", "Rua A, 1", "01001-000", "a@exemplo.com", "11"))
        self.assertFalse(any(f.name == "cliente" for f in Aluno._meta.get_fields()))     # o vínculo foi removido

    def test_sem_alunos_nao_cria_turma_provisoria(self):
        executor = MigrationExecutor(connection)
        executor.migrate(DEPOIS)
        apps = MigrationExecutor(connection).loader.project_state(DEPOIS).apps
        self.assertEqual(apps.get_model("cadastros", "Turma").objects.count(), 0)
