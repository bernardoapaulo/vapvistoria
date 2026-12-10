/* Agenda (FullCalendar): visões Mês/Semana/Dia/Lista, criar clicando, editar em janela, arrastar e esticar,
   filtro por tag (legenda clicável), busca e PDF do dia/semana. Cores e estilos vêm do CSS (agenda.css / modulos.css).
   Segurança: todo texto vindo do servidor entra por textContent (nunca innerHTML). As permissões são conferidas de novo no servidor. */
document.addEventListener("DOMContentLoaded", function () {
  var elemento = document.getElementById("calendario");
  if (!elemento || typeof FullCalendar === "undefined") return;

  var podeCriar = elemento.dataset.podeCriar === "1";
  var podeEditar = elemento.dataset.podeEditar === "1";
  var podeExcluir = elemento.dataset.podeExcluir === "1";
  var telaPequena = window.matchMedia("(max-width: 800px)");
  var tagsAtivas = null;               // null = todas
  var todasAsTags = Array.prototype.map.call(document.querySelectorAll("#legenda-tags [data-tag]"), function (b) { return b.dataset.tag; });
  var busca = "";
  var estado = document.getElementById("estado-agenda");

  var visaoInicial = function () { return telaPequena.matches ? "listWeek" : "dayGridMonth"; };
  var barra = function () {
    return telaPequena.matches
      ? { left: "prev,next today", center: "title", right: "listDay,listWeek,dayGridMonth" }
      : { left: "prev,next today", center: "title", right: "dayGridMonth,timeGridWeek,timeGridDay,listWeek" };
  };

  function dois(n) { return String(n).padStart(2, "0"); }
  function dataTexto(d) { return d.getFullYear() + "-" + dois(d.getMonth() + 1) + "-" + dois(d.getDate()); }
  function horaTexto(d) { return dois(d.getHours()) + ":" + dois(d.getMinutes()); }
  function csrf() { return document.querySelector("#form-evento [name=csrfmiddlewaretoken]").value; }
  function anunciar(texto) { if (estado) estado.textContent = texto; }

  // ---------- Eventos ----------
  function buscarEventos(info, ok, falhou) {
    var url = new URL(elemento.dataset.eventos, window.location.origin);
    url.searchParams.set("start", info.start.toISOString());
    url.searchParams.set("end", info.end.toISOString());
    if (tagsAtivas) url.searchParams.set("tags", Array.from(tagsAtivas).join(","));
    if (busca) url.searchParams.set("q", busca);
    fetch(url, { credentials: "same-origin", headers: { "Accept": "application/json" } })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(ok, falhou);
  }

  function conteudoDoEvento(info) {
    var p = info.event.extendedProps || {};
    var caixa = document.createElement("div");
    caixa.className = "evento";
    var titulo = document.createElement("div");
    titulo.className = "evento__titulo";
    titulo.textContent = (info.timeText ? info.timeText + " " : "") + info.event.title;
    caixa.appendChild(titulo);
    if (p.tags && p.tags.length) {
      var tags = document.createElement("div");
      tags.className = "evento__tags";
      tags.textContent = p.tags.map(function (t) { return t.nome; }).join(" · ");
      caixa.appendChild(tags);
    }
    if (p.situacao_texto && p.situacao !== "agendado") {
      var sit = document.createElement("div");
      sit.className = "evento__situacao";
      sit.textContent = p.situacao_texto;
      caixa.appendChild(sit);
    }
    return { domNodes: [caixa] };
  }

  // ---------- Janela do compromisso ----------
  var janela = document.getElementById("janela-evento");
  var form = document.getElementById("form-evento");
  var campo = function (id) { return document.getElementById(id); };
  var avisoEl, erroEl;
  if (janela) { avisoEl = campo("ev-aviso"); erroEl = campo("ev-erro"); }

  function alternarDiaInteiro() {
    var inteiro = campo("ev-dia-inteiro").checked;
    Array.prototype.forEach.call(form.querySelectorAll("[data-so-horario]"), function (el) { el.hidden = inteiro; });
  }
  function mostrarErro(texto) { erroEl.textContent = texto; erroEl.hidden = !texto; }
  function mostrarAviso(texto) { avisoEl.textContent = texto; avisoEl.hidden = !texto; }
  function confirmacao(mostrar) {
    if (!podeExcluir) return;
    campo("ev-confirma").hidden = !mostrar;
    campo("ev-excluir").hidden = mostrar || !campo("ev-pk").value;
  }

  function abrirJanela(d) {
    if (!janela) return;
    form.reset();
    mostrarErro(""); mostrarAviso("");
    var edicao = !!d.pk;
    var somenteLeitura = edicao && !podeEditar;
    campo("janela-titulo").textContent = somenteLeitura ? "Compromisso" : (edicao ? "Editar compromisso" : "Novo compromisso");
    campo("ev-pk").value = d.pk || "";
    campo("ev-titulo").value = d.titulo || "";
    campo("ev-dia-inteiro").checked = !!d.diaInteiro;
    campo("ev-data-inicio").value = d.dataInicio || "";
    campo("ev-hora-inicio").value = d.horaInicio || "";
    campo("ev-data-fim").value = d.dataFim || d.dataInicio || "";
    campo("ev-hora-fim").value = d.horaFim || "";
    campo("ev-situacao").value = d.situacao || "agendado";
    campo("ev-local").value = d.local || "";
    campo("ev-placa").value = d.placa || "";
    campo("ev-observacao").value = d.observacao || "";
    campo("ev-cliente").value = d.clienteId || "";
    campo("ev-cliente-texto").value = d.clienteNome || "";
    Array.prototype.forEach.call(form.querySelectorAll("#ev-tags input"), function (c) {
      c.checked = (d.tagIds || []).indexOf(Number(c.value)) !== -1;
    });
    campo("ev-campos").disabled = somenteLeitura;
    campo("ev-salvar").hidden = somenteLeitura;
    confirmacao(false);
    alternarDiaInteiro();
    janela.showModal();
    campo("ev-titulo").focus();
  }

  function dadosDoEvento(ev) {
    var p = ev.extendedProps, ini = ev.start, fim = ev.end || ev.start;
    var d = { pk: p.pk, titulo: ev.title, diaInteiro: ev.allDay, situacao: p.situacao, local: p.local, observacao: p.observacao,
              placa: p.placa, clienteId: p.cliente_id, clienteNome: p.cliente_nome, tagIds: p.tag_ids };
    d.dataInicio = dataTexto(ini);
    if (ev.allDay) {
      var ultimo = new Date(fim.getTime()); ultimo.setDate(ultimo.getDate() - 1);
      d.dataFim = dataTexto(ultimo < ini ? ini : ultimo);
    } else {
      d.horaInicio = horaTexto(ini); d.dataFim = dataTexto(fim); d.horaFim = horaTexto(fim);
    }
    return d;
  }

  function enviar(url, dados) {
    var corpo = new FormData();
    Object.keys(dados).forEach(function (k) {
      [].concat(dados[k]).forEach(function (v) { corpo.append(k, v); });
    });
    corpo.append("csrfmiddlewaretoken", csrf());
    return fetch(url, { method: "POST", body: corpo, credentials: "same-origin", headers: { "Accept": "application/json" } })
      .then(function (r) { return r.json().catch(function () { return { ok: false, erros: { "": ["Erro " + r.status] } }; }); });
  }

  function textoDeErros(resposta) {
    var erros = resposta.erros || {};
    return Object.keys(erros).map(function (k) { return erros[k].join(" "); }).join(" ") || "Não foi possível salvar.";
  }

  // ---------- Calendário ----------
  var calendario = new FullCalendar.Calendar(elemento, {
    locale: "pt-br",
    initialView: visaoInicial(),
    headerToolbar: barra(),
    buttonText: { today: "Hoje", month: "Mês", week: "Semana", day: "Dia", list: "Lista", listDay: "Dia (lista)", listWeek: "Semana (lista)" },
    height: "auto",
    nowIndicator: true,
    navLinks: true,
    dayMaxEvents: 3,
    moreLinkText: function (n) { return "+" + n + " mais"; },
    slotMinTime: "07:00:00",
    slotMaxTime: "21:00:00",
    eventTimeFormat: { hour: "2-digit", minute: "2-digit", hour12: false },
    noEventsText: "Nenhum evento neste período",
    eventInteractive: true,
    selectable: podeCriar,
    selectLongPressDelay: 400,
    editable: false,                       // cada compromisso livre traz editable=true quando o usuário pode alterar
    eventDurationEditable: true,
    events: buscarEventos,
    eventContent: conteudoDoEvento,
    select: function (info) {
      var fim = new Date(info.end.getTime());
      if (info.allDay) {
        fim.setDate(fim.getDate() - 1);
        var noMes = calendario.view.type === "dayGridMonth" || calendario.view.type.indexOf("list") === 0;
        abrirJanela({ dataInicio: dataTexto(info.start), dataFim: dataTexto(fim < info.start ? info.start : fim), diaInteiro: !noMes,
                      horaInicio: noMes ? "08:00" : "", horaFim: noMes ? "09:00" : "" });
      } else {
        abrirJanela({ dataInicio: dataTexto(info.start), horaInicio: horaTexto(info.start), dataFim: dataTexto(fim), horaFim: horaTexto(fim) });
      }
      calendario.unselect();
    },
    eventClick: function (info) {
      if (info.event.extendedProps.tipo === "livre") {
        info.jsEvent.preventDefault();
        abrirJanela(dadosDoEvento(info.event));
      }
    },
    eventDrop: mover,
    eventResize: mover,
    datesSet: function (info) { atualizarPdf(info); },
  });
  calendario.render();

  function mover(info) {
    var ev = info.event, fim = ev.end || ev.start;
    var dados = { pk: ev.extendedProps.pk, dia_inteiro: ev.allDay ? "true" : "false" };
    if (ev.allDay) { dados.inicio = dataTexto(ev.start); dados.fim = dataTexto(fim); }
    else { dados.inicio = dataTexto(ev.start) + "T" + horaTexto(ev.start); dados.fim = dataTexto(fim) + "T" + horaTexto(fim); }
    enviar(elemento.dataset.urlMover, dados).then(function (r) {
      if (!r.ok) { info.revert(); anunciar(textoDeErros(r)); return; }
      anunciar(r.aviso || "Compromisso atualizado.");
    });
  }

  // ---------- Filtros ----------
  document.querySelectorAll("#legenda-tags [data-tag]").forEach(function (botao) {
    botao.addEventListener("click", function () {
      var ativo = botao.getAttribute("aria-pressed") === "true";
      botao.setAttribute("aria-pressed", ativo ? "false" : "true");
      var marcadas = todasAsTags.filter(function (id) {
        return document.querySelector('#legenda-tags [data-tag="' + id + '"]').getAttribute("aria-pressed") === "true";
      });
      tagsAtivas = marcadas.length === todasAsTags.length ? null : new Set(marcadas);
      calendario.refetchEvents();
    });
  });
  var temporizador;
  var campoBusca = document.getElementById("busca-agenda");
  if (campoBusca) campoBusca.addEventListener("input", function () {
    window.clearTimeout(temporizador);
    temporizador = window.setTimeout(function () { busca = campoBusca.value.trim(); calendario.refetchEvents(); }, 300);
  });

  function atualizarPdf(info) {
    var dia = document.getElementById("pdf-dia"), semana = document.getElementById("pdf-semana");
    if (!dia || !semana) return;
    var ref = calendario.getDate();
    dia.href = elemento.dataset.urlPdf + "?dia=" + dataTexto(ref);
    semana.href = elemento.dataset.urlPdf + "?modo=semana&dia=" + dataTexto(ref);
  }

  // ---------- Janela: ações ----------
  if (janela) {
    campo("ev-dia-inteiro").addEventListener("change", alternarDiaInteiro);
    campo("ev-cancelar").addEventListener("click", function () { janela.close(); });
    var botaoNovo = document.getElementById("novo-compromisso");
    if (botaoNovo) botaoNovo.addEventListener("click", function () {
      var hoje = new Date();
      abrirJanela({ dataInicio: dataTexto(hoje), horaInicio: dois(hoje.getHours()) + ":00", dataFim: dataTexto(hoje), horaFim: dois(Math.min(hoje.getHours() + 1, 23)) + ":00" });
    });
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      mostrarErro(""); mostrarAviso("");
      var corpo = new FormData(form);
      if (!campo("ev-dia-inteiro").checked) corpo.delete("dia_inteiro");
      fetch(elemento.dataset.urlSalvar, { method: "POST", body: corpo, credentials: "same-origin", headers: { "Accept": "application/json" } })
        .then(function (r) { return r.json().catch(function () { return { ok: false, erros: { "": ["Erro " + r.status] } }; }); })
        .then(function (r) {
          if (!r.ok) { mostrarErro(textoDeErros(r)); return; }
          calendario.refetchEvents();
          if (r.aviso) { mostrarAviso(r.aviso); anunciar(r.aviso); }
          else janela.close();
        });
    });
    campo("ev-excluir") && campo("ev-excluir").addEventListener("click", function () { confirmacao(true); campo("ev-excluir-nao").focus(); });
    campo("ev-excluir-nao") && campo("ev-excluir-nao").addEventListener("click", function () { confirmacao(false); campo("ev-excluir").focus(); });
    campo("ev-excluir-sim") && campo("ev-excluir-sim").addEventListener("click", function () {
      enviar(elemento.dataset.urlExcluir, { pk: campo("ev-pk").value }).then(function (r) {
        if (!r.ok) { mostrarErro(textoDeErros(r)); return; }
        janela.close(); calendario.refetchEvents(); anunciar("Compromisso excluído.");
      });
    });

    // Autocompletar do cliente (só nome): o campo oculto guarda o id escolhido
    var textoCliente = campo("ev-cliente-texto"), lista = campo("ev-clientes"), mapa = {}, espera;
    textoCliente.addEventListener("input", function () {
      campo("ev-cliente").value = mapa[textoCliente.value] || "";
      window.clearTimeout(espera);
      if (textoCliente.value.length < 2) return;
      espera = window.setTimeout(function () {
        fetch(elemento.dataset.urlClientes + "?q=" + encodeURIComponent(textoCliente.value), { credentials: "same-origin" })
          .then(function (r) { return r.ok ? r.json() : []; })
          .then(function (achados) {
            lista.textContent = ""; mapa = {};
            achados.forEach(function (c) { var o = document.createElement("option"); o.value = c.nome; lista.appendChild(o); mapa[c.nome] = c.id; });
            campo("ev-cliente").value = mapa[textoCliente.value] || "";
          });
      }, 250);
    });
  }

  telaPequena.addEventListener("change", function () {
    calendario.setOption("headerToolbar", barra());
    calendario.changeView(visaoInicial());
  });
});
