/* Consultas e Vistoria Cautelar. Tudo aqui é melhoria: sem JavaScript os campos comuns funcionam e o servidor valida
   tudo de novo.
   Formulário "Novo": busca de cliente, valor preenchido pelo serviço, Pago/A Receber mostram os campos certos,
   rascunho ao ir cadastrar um cliente e botão que não envia duas vezes.
   Lista: pop-ups "Registrar recebimento" e "Receber tudo deste cliente" (os pop-ups abrem via vip_comum.js). */
(function () {
  var formulario = document.querySelector("[data-rapido-form]");
  if (formulario) {
    function campo(nome) { return formulario.querySelector('[name="' + nome + '"]'); }

    VapForm.combo(formulario, { bloco: "[data-cliente-campo]", campo: "cliente", rotulo: "Cliente",
                                placeholder: "Digite o nome do cliente", vazio: "Nenhum cliente encontrado", idLista: "lista-clientes" });
    VapForm.rascunho(formulario, { chave: "rapido_rascunho_" + location.pathname, links: "[data-novo-cliente]",
                                   parametros: /[?&]cliente=/, ignorar: ["cliente", "token", "csrfmiddlewaretoken"], eventos: [] });

    // Placa já cadastrada: preenche marca e modelo (só se estiverem em branco; nada é sobrescrito)
    var placa = campo("placa"), marca = campo("marca"), modelo = campo("modelo");
    function buscarVeiculo() {
      var texto = (placa.value || "").replace(/[^A-Za-z0-9]/g, "");
      if (texto.length < 7 || !formulario.dataset.urlVeiculo) return;
      fetch(formulario.dataset.urlVeiculo + "?placa=" + encodeURIComponent(texto), { credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) {
          if (!d || !d.encontrado) return;
          if (!marca.value) marca.value = d.marca || "";
          if (!modelo.value) modelo.value = d.modelo || "";
        }).catch(function () {});
    }
    placa.addEventListener("change", buscarVeiculo);
    placa.addEventListener("blur", buscarVeiculo);

    var servico = campo("servico"), valor = campo("valor");
    function preencherValor() {
      var op = servico.options[servico.selectedIndex];
      var padrao = op && op.getAttribute("data-valor");
      if (padrao && !valor.disabled) valor.value = padrao;
    }
    servico.addEventListener("change", preencherValor);
    if (!valor.value) preencherValor();

    var pago = formulario.querySelector('[data-bloco="pago"]');
    var aReceber = formulario.querySelector('[data-bloco="a_receber"]');
    function alternar() {
      var escolhido = formulario.querySelector('[name="pagamento"]:checked');
      pago.hidden = !escolhido || escolhido.value !== "pago";
      aReceber.hidden = !escolhido || escolhido.value !== "a_receber";
    }
    formulario.querySelectorAll('[name="pagamento"]').forEach(function (r) { r.addEventListener("change", alternar); });
    alternar();

    var placa = campo("placa");
    placa.addEventListener("input", function () { placa.value = placa.value.toUpperCase(); });

    formulario.addEventListener("submit", function () {      // duplo clique: o segundo envio é ignorado
      var botao = formulario.querySelector("[data-enviar]");
      if (botao) { botao.disabled = true; setTimeout(function () { botao.disabled = false; }, 4000); }
    });
  }

  document.addEventListener("click", function (evento) {
    var botao = evento.target.closest("[data-receber], [data-receber-tudo]");
    if (!botao) return;
    var tudo = botao.hasAttribute("data-receber-tudo");
    var dialogo = document.getElementById(tudo ? "dialogo-receber-tudo" : "dialogo-receber");
    if (!dialogo) return;
    dialogo.querySelector("[data-receber-form]").setAttribute("action", botao.getAttribute("data-url"));
    dialogo.querySelector("[data-receber-quem]").textContent = botao.getAttribute("data-quem");
    if (!tudo) dialogo.querySelector("#receber-valor").value = botao.getAttribute("data-saldo");
    if (typeof dialogo.showModal === "function") dialogo.showModal();
  });
})();
