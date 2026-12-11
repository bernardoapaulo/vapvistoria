/* Repasse Serviços agrupado por placa. Tudo aqui é melhoria: sem JavaScript cada placa abre e fecha (<details>) e o
   PDF do filtro atual continua funcionando; o servidor valida tudo de novo (só Administrador, placas existentes). */
(function () {
  var grupos = document.querySelectorAll(".grupo-placa__corpo");
  var caixas = function () { return document.querySelectorAll("[data-grupo-selecao]"); };
  var info = document.querySelector("[data-selecao-info]");
  var porPagina = document.querySelector("[data-selecionar-pagina]");
  var porFiltro = document.querySelector("[data-selecionar-filtro]");

  function atualizar() {
    var marcadas = Array.prototype.filter.call(caixas(), function (c) { return c.checked; }).length;
    if (info) info.textContent = marcadas ? marcadas + " placa(s) selecionada(s) nesta página." : "Nenhuma placa selecionada.";
  }
  document.querySelectorAll("[data-grupos-expandir]").forEach(function (b) { b.addEventListener("click", function () { grupos.forEach(function (g) { g.open = true; }); }); });
  document.querySelectorAll("[data-grupos-recolher]").forEach(function (b) { b.addEventListener("click", function () { grupos.forEach(function (g) { g.open = false; }); }); });
  if (porPagina) porPagina.addEventListener("change", function () { caixas().forEach(function (c) { c.checked = porPagina.checked; }); atualizar(); });
  if (porFiltro) porFiltro.addEventListener("change", function () {
    // "do filtro": o PDF do filtro atual cobre todas as páginas; aqui só marcamos a página e avisamos
    caixas().forEach(function (c) { c.checked = porFiltro.checked; });
    if (porPagina) porPagina.checked = porFiltro.checked;
    atualizar();
    if (porFiltro.checked && info) info.textContent += " Para incluir as outras páginas use \u201CGerar PDF do filtro atual\u201D.";
  });
  document.addEventListener("change", function (e) { if (e.target.matches("[data-grupo-selecao]")) atualizar(); });

  // Pop-up de repasse: copia as placas marcadas para o formulário do pop-up
  var formRepassar = document.querySelector("[data-repassar-form]");
  if (formRepassar) formRepassar.addEventListener("submit", function () {
    var alvo = formRepassar.querySelector("[data-repassar-placas]");
    alvo.innerHTML = "";
    caixas().forEach(function (c) {
      if (!c.checked) return;
      var i = document.createElement("input");
      i.type = "hidden"; i.name = "placas"; i.value = c.value;
      alvo.appendChild(i);
    });
  });
})();
