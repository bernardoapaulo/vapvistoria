/* PDFs do Financeiro: abre as janelas, mostra o campo do tipo de período e conta a seleção.
   O servidor valida tudo de novo (só Administrador, só IDs da lista filtrada). */
(function () {
  var reais = function (centavos) { return (centavos / 100).toLocaleString("pt-BR", { style: "currency", currency: "BRL" }); };
  var ultimoBotao = null;

  function periodo(bloco) {
    var tipo = bloco.querySelector("[data-pdf-tipo]").value;
    bloco.querySelectorAll("[data-pdf-campo]").forEach(function (c) { c.hidden = c.getAttribute("data-pdf-campo") !== tipo; });
  }

  function caixas(form) { return document.querySelectorAll('[data-pdf-sel][form="' + form.id + '"]'); }

  function contar(form) {
    var info = form.querySelector("[data-pdf-info]");
    if (!info) return;
    var todas = form.querySelector("[data-pdf-todas]");
    if (todas && todas.checked) {
      var total = info.getAttribute("data-total-filtro");
      info.textContent = "Todas do filtro atual selecionadas (todas as páginas)" + (total ? " · total " + total : "") + ".";
      return;
    }
    var n = 0, soma = 0;
    caixas(form).forEach(function (c) {
      if (c.checked) { n += 1; soma += Math.round(parseFloat(c.getAttribute("data-valor") || "0") * 100); }
    });
    info.textContent = n ? n + " item(ns) selecionado(s) nesta página · total " + reais(soma) + "." : "Nenhum item selecionado.";
  }

  document.addEventListener("click", function (e) {
    var abrir = e.target.closest("[data-pdf-abrir]");
    if (abrir) {
      var d = document.getElementById(abrir.getAttribute("data-pdf-abrir"));
      if (d && d.showModal) { ultimoBotao = abrir; d.querySelectorAll("[data-pdf-periodo]").forEach(periodo); d.showModal(); }
      return;
    }
    var fechar = e.target.closest("[data-pdf-fechar]");
    if (fechar) { fechar.closest("dialog").close(); if (ultimoBotao) ultimoBotao.focus(); }
  });

  document.addEventListener("change", function (e) {
    var alvo = e.target;
    if (alvo.matches("[data-pdf-tipo]")) { periodo(alvo.closest("[data-pdf-periodo]")); return; }
    var form = alvo.matches("[data-pdf-sel]") ? alvo.form : alvo.closest("[data-pdf-form]");
    if (!form) return;
    if (alvo.matches("[data-pdf-pagina], [data-pdf-todas]")) {
      caixas(form).forEach(function (c) { c.checked = alvo.checked; });
      if (alvo.matches("[data-pdf-todas]")) form.querySelector("[data-pdf-pagina]").checked = alvo.checked;
      else form.querySelector("[data-pdf-todas]").checked = false;
    } else if (alvo.matches("[data-pdf-sel]")) {
      form.querySelector("[data-pdf-todas]").checked = false;
      if (!alvo.checked) form.querySelector("[data-pdf-pagina]").checked = false;
    }
    contar(form);
  });

  // "Todas do filtro": o botão de selecionados passa a pedir o filtro inteiro ao servidor
  document.addEventListener("submit", function (e) {
    var form = e.target.closest("[data-pdf-form]");
    if (!form) return;
    var todas = form.querySelector("[data-pdf-todas]");
    var botao = e.submitter;
    if (todas && todas.checked && botao && botao.value === "selecionados") {
      botao.value = "filtro";
      setTimeout(function () { botao.value = "selecionados"; }, 0);
    }
  });
})();
