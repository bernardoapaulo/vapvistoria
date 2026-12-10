"""Marca e modelo em Consultas e Vistoria Cautelar: gravados no veículo da placa, padronizados, na lista e na busca."""
from django.urls import reverse

from cadastros.models import Veiculo
from servicos_rapidos.tests.test_modulos import BaseModuloTest


class MarcaModeloNosModulos:
    def test_grava_no_veiculo_padronizado(self):
        self.registrar(marca="  fiat ", modelo="uno   mille")
        v = Veiculo.objects.get(placa="ABC1D23")
        self.assertEqual((v.marca, v.modelo), ("Fiat", "Uno Mille"))

    def test_nao_duplica_fiat_e_FIAT_e_numero_fica_em_maiusculas(self):
        self.registrar(marca="Fiat", modelo="Uno")
        self.registrar(placa="xyz-9k99", marca="FIAT", modelo="hb20")
        self.registrar(placa="qwe-1r23", marca="fiat", modelo="Argo")
        criados = Veiculo.objects.filter(placa__in=["ABC1D23", "XYZ9K99", "QWE1R23"])
        self.assertEqual(set(criados.values_list("marca", flat=True)), {"Fiat"})
        self.assertEqual(Veiculo.objects.get(placa="XYZ9K99").modelo, "HB20")

    def test_opcionais_e_nao_apagam_o_que_o_veiculo_ja_tem(self):
        self.registrar(marca="Fiat", modelo="Uno")
        resposta = self.registrar()                       # mesma placa, sem marca e modelo
        self.assertEqual(resposta.status_code, 302)
        v = Veiculo.objects.get(placa="ABC1D23")
        self.assertEqual((v.marca, v.modelo), ("Fiat", "Uno"))
        self.registrar(placa="nov-1a23")                  # veículo novo sem marca nem modelo também é aceito
        self.assertEqual(Veiculo.objects.get(placa="NOV1A23").marca, "")

    def test_digitar_corrige_o_cadastro_do_veiculo(self):
        self.registrar(marca="Fiat", modelo="Uno")
        self.registrar(marca="Fiat", modelo="Uno Mille")
        self.assertEqual(Veiculo.objects.get(placa="ABC1D23").modelo, "Uno Mille")

    def test_formulario_tem_os_campos_e_sugestoes_das_marcas_ja_cadastradas(self):
        Veiculo.objects.create(placa="SUG1A23", marca="Toyota", proprietario=self.cliente)
        pagina = self.client.get(self.url("novo"))
        self.assertContains(pagina, 'name="marca"')
        self.assertContains(pagina, 'name="modelo"')
        self.assertContains(pagina, '<option value="Toyota">')

    def test_lista_mostra_e_busca_por_marca_e_modelo(self):
        self.registrar(marca="Fiat", modelo="Uno Mille")
        self.registrar(placa="xyz-9k99", marca="Honda", modelo="Civic")
        lista = self.client.get(self.url("lista"))
        self.assertContains(lista, "Marca / Modelo")
        self.assertContains(lista, "Fiat Uno Mille")
        achados = lambda q: [a.veiculo.placa for a in self.client.get(self.url("lista"), {"q": q}).context["object_list"]]
        self.assertEqual(achados("civic"), ["XYZ9K99"])
        self.assertEqual(achados("fiat"), ["ABC1D23"])
        self.assertEqual(achados("abc1d23"), ["ABC1D23"])

    def test_preenchimento_automatico_pela_placa_ja_cadastrada(self):
        self.registrar(marca="Fiat", modelo="Uno")
        achou = self.client.get(self.url("veiculo"), {"placa": "abc-1d23"}).json()
        self.assertEqual(achou, {"encontrado": True, "marca": "Fiat", "modelo": "Uno"})
        self.assertEqual(self.client.get(self.url("veiculo"), {"placa": "zzz-0z00"}).json(), {"encontrado": False})
        self.assertEqual(self.client.get(self.url("veiculo")).json(), {"encontrado": False})

    def test_endpoint_so_para_quem_pode_registrar(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url("veiculo"), {"placa": "ABC1D23"}).status_code, 302)


class ConsultasMarcaModeloTest(MarcaModeloNosModulos, BaseModuloTest):
    slug = "consultas"


class VistoriaCautelarMarcaModeloTest(MarcaModeloNosModulos, BaseModuloTest):
    slug = "vistoria_cautelar"
