/* Formulário do aluno: turma com busca digitando e rascunho ao ir cadastrar uma nova turma. */
(function () {
  var formulario = document.querySelector("[data-aluno-form]");
  if (!formulario || !window.VapForm) return;
  VapForm.combo(formulario, { bloco: "[data-turma-campo]", campo: "turma", rotulo: "Turma",
                              placeholder: "Digite o nome da turma", vazio: "Nenhuma turma encontrada", idLista: "lista-turmas" });
  VapForm.rascunho(formulario, { chave: "aluno_rascunho", links: "[data-nova-turma]", parametros: /[?&]turma=/, ignorar: ["turma"], eventos: [] });
})();
