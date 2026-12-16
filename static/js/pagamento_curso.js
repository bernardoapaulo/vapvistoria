/* Janelinha "Anexar comprovante" do curso do aluno (perfil do aluno, lista da turma, Devedores e página inicial).
   Cada botão [data-pagamento-curso] traz a ação (data-url), quem é (data-quem) e o valor (data-valor, só texto).
   Fechar fica com vip_comum.js. Melhoria apenas: o servidor valida tudo e nunca duplica o recebimento (duplo clique). */
(function () {
  document.addEventListener("click", function (evento) {
    var botao = evento.target.closest("[data-pagamento-curso]");
    if (!botao) return;
    var dialogo = document.getElementById("dialogo-pagamento-curso");
    if (!dialogo) return;
    dialogo.querySelector("[data-pc-form]").setAttribute("action", botao.getAttribute("data-url"));
    dialogo.querySelector("[data-pc-quem]").textContent = botao.getAttribute("data-quem") || "";
    dialogo.querySelector("[data-pc-valor]").textContent = botao.getAttribute("data-valor") || "";
    var enviar = dialogo.querySelector("[data-pc-enviar]");
    if (enviar) enviar.disabled = false;
    if (typeof dialogo.showModal === "function") dialogo.showModal();
  });
  document.addEventListener("submit", function (evento) {
    var form = evento.target.closest("[data-pc-form]");
    if (!form) return;
    var enviar = form.querySelector("[data-pc-enviar]");
    if (enviar) { enviar.disabled = true; setTimeout(function () { enviar.disabled = false; }, 4000); }
  });
})();
