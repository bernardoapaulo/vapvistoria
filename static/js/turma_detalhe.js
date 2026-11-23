/* Detalhe da turma: o campo "Aluno" do formulário de adicionar vira uma lista com busca. */
(function () {
  var formulario = document.querySelector("[data-adicionar-aluno]");
  if (!formulario || !window.VapForm) return;
  VapForm.combo(formulario, { bloco: "[data-aluno-campo]", campo: "aluno", rotulo: "Aluno",
                              placeholder: "Digite o nome do aluno", vazio: "Nenhum aluno encontrado", idLista: "lista-alunos-add" });
})();
