/* Pop-ups do ciclo do serviço (concluir, pagar, desfazer pagamento, reabrir), iguais nos 5 módulos.
   Cada botão [data-ciclo] traz a ação (data-url) e quem é (data-quem). Os pop-ups abrem com showModal (vip_comum.js
   cuida de fechar). Melhoria apenas: o servidor valida tudo e ignora o segundo envio (duplo clique). */
(function () {
  document.addEventListener("click", function (evento) {
    var botao = evento.target.closest("[data-ciclo]");
    if (!botao) return;
    var dialogo = document.getElementById("dialogo-ciclo-" + botao.getAttribute("data-ciclo"));
    if (!dialogo) return;
    dialogo.querySelector("[data-ciclo-form]").setAttribute("action", botao.getAttribute("data-url"));
    dialogo.querySelector("[data-ciclo-quem]").textContent = botao.getAttribute("data-quem") || "";
    var valor = dialogo.querySelector("[data-ciclo-valor]");
    if (valor) valor.value = botao.getAttribute("data-saldo") || "";
    var enviar = dialogo.querySelector("[data-ciclo-enviar]");
    if (enviar) enviar.disabled = false;
    if (typeof dialogo.showModal === "function") dialogo.showModal();
  });
  document.addEventListener("submit", function (evento) {
    var form = evento.target.closest("[data-ciclo-form]");
    if (!form) return;
    var enviar = form.querySelector("[data-ciclo-enviar]");
    if (enviar) { enviar.disabled = true; setTimeout(function () { enviar.disabled = false; }, 4000); }
  });
})();
