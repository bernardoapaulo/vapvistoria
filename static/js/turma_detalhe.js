/* Detalhe da turma: o campo "Aluno" do formulário de adicionar vira uma lista com busca. */
(function () {
  var formulario = document.querySelector("[data-adicionar-aluno]");
  if (!formulario || !window.VapForm) return;
  VapForm.combo(formulario, { bloco: "[data-aluno-campo]", campo: "aluno", rotulo: "Aluno",
                              placeholder: "Digite o nome do aluno", vazio: "Nenhum aluno encontrado", idLista: "lista-alunos-add" });
})();

/* Seleção em lote da turma: "Selecionar todos", contador e o atalho que vem das Listas em PDF. */
(function () {
  var barra = document.getElementById("marcar-alunos");
  if (!barra) return;
  var todos = barra.querySelector("[data-selecionar-todos]");
  var contador = barra.querySelector("[data-contador]");
  var caixas = Array.prototype.slice.call(document.querySelectorAll("[data-selecionar]"));

  function contar() {
    var n = caixas.filter(function (c) { return c.checked; }).length;
    contador.textContent = n ? n + (n > 1 ? " alunos marcados" : " aluno marcado") : "";
    todos.checked = n > 0 && n === caixas.length;
    todos.indeterminate = n > 0 && n < caixas.length;
  }
  function marcar(valor) {
    caixas.forEach(function (c) { c.checked = valor; });
    contar();
  }
  todos.addEventListener("change", function () { marcar(todos.checked); });
  caixas.forEach(function (c) { c.addEventListener("change", contar); });
  var atalho = document.querySelector("[data-marcar-todos]");
  if (atalho) atalho.addEventListener("click", function () { marcar(true); });
  contar();
})();
