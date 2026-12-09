/* "Nova categoria" dentro do formulário de despesa: cria a categoria sem recarregar a página (nada do que foi
   digitado se perde), acrescenta à lista e já a deixa selecionada. Sem JavaScript, o cadastro de categorias
   (Financeiro > Categorias) continua disponível; o servidor valida tudo de novo. */
(function () {
  var formulario = document.querySelector("[data-categoria-form]");
  if (!formulario) return;
  var select = document.querySelector("[data-despesa-form] select[name='categoria']");
  var entrada = formulario.querySelector("[name='nome']");
  var erro = formulario.querySelector("[data-categoria-erro]");
  var botao = formulario.querySelector("button[type='submit']");
  var dialogo = formulario.closest("dialog");

  function mostrarErro(texto) { erro.textContent = texto; erro.hidden = !texto; if (texto) entrada.focus(); }

  formulario.addEventListener("submit", function (evento) {
    evento.preventDefault();
    mostrarErro("");
    botao.disabled = true;                                   // evita criar duas vezes com duplo clique
    fetch(formulario.action, { method: "POST", body: new FormData(formulario), credentials: "same-origin",
                               headers: { "X-Requested-With": "XMLHttpRequest" } })
      .then(function (r) { return r.json().then(function (dados) { return { ok: r.ok, dados: dados }; }); })
      .then(function (r) {
        if (!r.ok) { mostrarErro(r.dados.erro || "Não foi possível criar a categoria."); return; }
        var op = document.createElement("option");
        op.value = r.dados.id;
        op.textContent = r.dados.nome;
        select.appendChild(op);
        select.value = String(r.dados.id);
        entrada.value = "";
        dialogo.close();
        select.focus();
      })
      .catch(function () { mostrarErro("Sem conexão. Tente de novo."); })
      .then(function () { botao.disabled = false; });
  });
  dialogo.addEventListener("close", function () { mostrarErro(""); entrada.value = ""; });
})();
