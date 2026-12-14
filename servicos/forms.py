from django import forms

from .models import TipoServico


class TipoServicoForm(forms.ModelForm):
    class Meta:
        model = TipoServico
        fields = ["nome", "categoria", "valor_padrao", "ativo", "carga_horaria", "sigla_curso", "conteudo_programatico"]
        widgets = {"conteudo_programatico": forms.Textarea(attrs={"rows": 10})}
        error_messages = {
            "nome": {"required": "Informe o nome do serviço."},
            "categoria": {"required": "Selecione a categoria."},
            "valor_padrao": {
                "required": "Informe o valor padrão.",
                "invalid": "Informe um valor válido, por exemplo 150.00.",
            },
        }

    CAMPOS_DE_CURSO = ("carga_horaria", "sigla_curso", "conteudo_programatico")

    def __init__(self, *args, usuario=None, **kwargs):
        super().__init__(*args, **kwargs)
        # Conteúdo dos cursos (certificado): só quem pode editar serviços (Administrador).
        if usuario is not None and not usuario.has_perm("servicos.change_tiposervico"):
            for nome in self.CAMPOS_DE_CURSO:
                del self.fields[nome]
        else:
            for nome in self.CAMPOS_DE_CURSO:
                self.fields[nome].help_text = "Só para cursos (categoria Capacitação). " + self.fields[nome].help_text
