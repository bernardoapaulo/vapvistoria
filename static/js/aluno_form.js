/* Formulário do aluno: turma com busca, curso com busca (preenche a carga horária) e rascunho ao ir cadastrar uma turma. */
(function () {
  var formulario = document.querySelector("[data-aluno-form]");
  if (!formulario || !window.VapForm) return;
  VapForm.combo(formulario, { bloco: "[data-turma-campo]", campo: "turma", rotulo: "Turma",
                              placeholder: "Digite o nome da turma", vazio: "Nenhuma turma encontrada", idLista: "lista-turmas" });
  VapForm.combo(formulario, { bloco: "[data-curso-campo]", campo: "curso", rotulo: "Curso",
                              placeholder: "Digite o nome do curso", vazio: "Nenhum curso encontrado", idLista: "lista-cursos" });

  var curso = formulario.querySelector('[name="curso"]');
  var carga = formulario.querySelector('[name="carga_horaria"]');
  var dados = document.getElementById("cargas-dos-cursos");
  if (curso && carga && dados) {
    var cargas = JSON.parse(dados.textContent);
    // escolher outro curso traz a carga dele; depois o usuário ajusta à vontade
    curso.addEventListener("change", function () { if (cargas[curso.value]) carga.value = cargas[curso.value]; });
  }
  VapForm.rascunho(formulario, { chave: "aluno_rascunho", links: "[data-nova-turma]", parametros: /[?&]turma=/, ignorar: ["turma"], eventos: [] });
})();
