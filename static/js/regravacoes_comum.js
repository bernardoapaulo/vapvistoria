/* Regravações: pop-up "Marcar como concluído" (lista e detalhe). Cada botão [data-concluir-reg] informa a ação e os
   valores atuais; o pop-up é o mesmo. O pagamento é separado (pop-ups do ciclo, ciclo.js). Fechar com Esc ou clique fora
   vem de vip_comum.js (pop-ups nativos <dialog>). */
(function () {
  var dialogo = document.getElementById("dialogo-concluir-reg");
  if (!dialogo) return;
  var form = dialogo.querySelector("[data-reg-form]");

  function campo(nome) { return form.querySelector('[name="' + nome + '"]'); }

  document.addEventListener("click", function (evento) {
    var botao = evento.target.closest("[data-concluir-reg]");
    if (!botao || typeof dialogo.showModal !== "function") return;
    form.setAttribute("action", botao.getAttribute("data-url"));
    campo("voltar").value = botao.getAttribute("data-voltar") || "";
    dialogo.querySelector("[data-reg-placa]").textContent = botao.getAttribute("data-placa");
    campo("data_concluida").value = botao.getAttribute("data-concluida");
    campo("tecnico").value = botao.getAttribute("data-tecnico");
    dialogo.showModal();
  });
})();
