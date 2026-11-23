/* Painéis de filtros recolhíveis: no celular começam fechados (a menos que haja filtro ativo); no computador, abertos. */
(function () {
  var telaGrande = window.matchMedia("(min-width: 768px)");
  document.querySelectorAll("details[data-filtros]").forEach(function (painel) {
    if (telaGrande.matches) painel.open = true;
  });
})();
