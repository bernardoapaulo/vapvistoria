// Repasses a pagar: "marcar todos desta página" (só os que ainda estão a repassar).
document.querySelectorAll("[data-marcar-todos]").forEach(function (caixa) {
  caixa.addEventListener("change", function () {
    document.querySelectorAll('input[name="ids"]').forEach(function (c) { c.checked = caixa.checked; });
  });
});
