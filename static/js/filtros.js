/* Painéis de filtros recolhíveis: no celular começam fechados (a menos que haja filtro ativo); no computador, abertos. */
(function () {
  var telaGrande = window.matchMedia("(min-width: 768px)");
  document.querySelectorAll("details[data-filtros]").forEach(function (painel) {
    if (telaGrande.matches) painel.open = true;
  });
})();

/* "Limpar data": esvazia o campo e refaz o filtro. */
document.addEventListener("click", function (e) {
  var botao = e.target.closest("[data-limpar-campo]");
  if (!botao) return;
  var campo = document.getElementById(botao.getAttribute("data-limpar-campo"));
  if (!campo) return;
  campo.value = "";
  campo.form.submit();
});
