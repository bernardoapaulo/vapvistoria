"""
Regressão do cadastro que não salvava em produção: o PostgreSQL recusa `FOR UPDATE` no lado opcional de um LEFT JOIN
("cannot be applied to the nullable side of an outer join"). O SQLite dos testes ignora a trava, então conferimos o SQL:
toda consulta com trava e junção opcional precisa dizer o que travar (`select_for_update(of=("self",))`).
"""
from contextlib import contextmanager
from unittest.mock import patch

from django.db.models.sql.compiler import SQLCompiler

from regravacoes import regras
from regravacoes.documentos import emissao
from regravacoes.models import DocumentoEmitido, RegistroRegravacao

from .base import BaseRegravacaoTest


@contextmanager
def travas_invalidas():
    achadas, original = [], SQLCompiler.as_sql

    def as_sql(compilador, *args, **kwargs):
        sql, params = original(compilador, *args, **kwargs)
        q = compilador.query
        if q.select_for_update and not q.select_for_update_of and "LEFT OUTER JOIN" in sql:
            achadas.append(q.model.__name__)
        return sql, params

    with patch.object(SQLCompiler, "as_sql", as_sql):
        yield achadas


class TravasNoPostgresTest(BaseRegravacaoTest):
    def test_cadastrar_concluir_e_emitir_so_travam_a_regravacao(self):
        with travas_invalidas() as achadas:
            self.criar_pelo_form()                                                        # salva (e tenta lançar)
            r = RegistroRegravacao.objects.get()
            regras.registrar_andamento(r, self.admin, data_concluida=self.dias(-1), tecnico=self.tecnico,
                                       situacao="pendente", forma="", data_recebimento=None)
            pronta = self.completa(placa="TRV1A23")
            emissao.emitir(pronta, DocumentoEmitido.Tipo.DECLARACAO, self.admin)
        self.assertEqual(achadas, [])
        self.assertEqual(RegistroRegravacao.objects.count(), 2)
