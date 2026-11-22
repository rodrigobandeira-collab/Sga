/* Quimio ocular — tela do tratamento (templates/quimio/tratamento.html).
   - "Ajustar sessões" mostra o total (#qmPrevistas; quem salva é o quimio.js)
     e a baixa das sessões feitas antes do sistema (#qtBaixar);
   - clicar numa aplicação da régua destaca a guia e filtra o histórico;
   - "Pedir ao convênio": POST /quimio/<codigo>/pedir {quantidade}. */
(function () {
  "use strict";
  function $(id) { return document.getElementById(id); }
  function avisar(tom, titulo, texto) {
    if (window.notificar) { window.notificar({ tom: tom, titulo: titulo, texto: texto || "" }); return; }
    alert(titulo + (texto ? "\n\n" + texto : ""));
  }

  // ------------------------------------------------------------ ajustar sessões
  // "Ajustar sessões" abre o painel com o total (#qmPrevistas, salvo pelo
  // quimio.js) e a baixa das sessões feitas antes do sistema (#qtBaixar).
  var painel = $("qtAjuste"), alt = $("qtAlterarPrev");
  function mostrarAjuste() {
    if (!painel) { return; }
    painel.hidden = false;
    if (alt) { alt.setAttribute("aria-expanded", "true"); }
    var q = $("qmQtd"); if (q) { q.focus(); q.select(); }
  }
  if (alt && painel) { alt.addEventListener("click", function () {
    if (painel.hidden) { mostrarAjuste(); } else { painel.hidden = true; alt.setAttribute("aria-expanded", "false"); }
  }); }
  document.addEventListener("click", function (ev) { if (ev.target.closest(".js-qt-previstas")) { mostrarAjuste(); } });

  function postar(url, corpo) {
    return fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Requested-With": "fetch" },
      body: JSON.stringify(corpo || {})
    }).then(function (r) { return r.json(); });
  }

  // Uma data (opcional) por sessão baixada, na ordem: 1ª, 2ª...
  var baixar = $("qtBaixar"), baixarQtd = $("qtBaixarQtd"), baixarDatas = $("qtBaixarDatas");
  var hoje = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  function montarDatas() {
    var max = parseInt(baixarQtd.max, 10) || 1;
    var n = Math.max(1, Math.min(max, parseInt(baixarQtd.value, 10) || 1));
    var antes = Array.prototype.map.call(baixarDatas.querySelectorAll("input"), function (i) { return i.value; });
    baixarDatas.innerHTML = "";
    for (var k = 0; k < n; k++) {
      var l = document.createElement("label");
      l.textContent = "Data da " + (k + 1) + "ª";
      var i = document.createElement("input");
      i.type = "date"; i.max = hoje; i.value = antes[k] || "";
      l.appendChild(i);
      baixarDatas.appendChild(l);
    }
  }
  if (baixar) {
    baixarQtd.addEventListener("input", montarDatas);
    montarDatas();
    baixar.addEventListener("submit", function (ev) {
      ev.preventDefault();
      var n = parseInt(baixarQtd.value, 10);
      var datas = Array.prototype.map.call(baixarDatas.querySelectorAll("input"), function (i) { return i.value; });
      var bt = baixar.querySelector("button"); bt.disabled = true;
      postar("/quimio/" + encodeURIComponent(baixar.dataset.codigo) + "/baixar", { quantidade: n, datas: datas })
        .then(function (res) {
          if (res && res.ok) { window.location.reload(); return; }
          throw new Error((res && res.error) || "Não foi possível dar baixa.");
        })
        .catch(function (e) { avisar("erro", "Não foi possível dar baixa", e.message); bt.disabled = false; });
    });
  }

  // Guia que já existe, mas a sessão foi feita antes do sistema.
  document.addEventListener("click", async function (ev) {
    var b = ev.target.closest(".js-qt-feita-antes");
    if (!b) { return; }
    ev.preventDefault();
    var pergunta = { titulo: "A " + b.dataset.ordem + "ª sessão já foi feita antes do sistema?",
                     texto: "Ela passa a contar como realizada e a guia sai do fluxo de autorização "
                          + "(vai para \"Não Realizará\", com o motivo no histórico). "
                          + "Informe a data em que foi feita, se souber (dd/mm/aaaa).",
                     placeholder: "dd/mm/aaaa (opcional)", ok: "Marcar como feita" };
    var data = window.perguntar ? await window.perguntar(pergunta)
                                : window.prompt(pergunta.titulo + "\n\n" + pergunta.texto);
    if (data === null) { return; }
    postar("/quimio/aplicacao/" + b.dataset.id + "/feita-antes", { data: data })
      .then(function (res) {
        if (res && res.ok) { window.location.reload(); return; }
        avisar("erro", "Não foi possível marcar", (res && res.error) || "");
      })
      .catch(function () { avisar("erro", "Falha de comunicação", "Tente novamente."); });
  });

  document.addEventListener("click", async function (ev) {
    var b = ev.target.closest(".js-qt-remover-baixa");
    if (!b) { return; }
    ev.preventDefault();
    var pergunta = "Desfazer a baixa desta sessão? Se ela tinha guia, a guia volta à etapa em que estava.";
    var ok = window.confirmar ? await window.confirmar({ titulo: "Desfazer baixa", texto: pergunta, ok: "Desfazer", perigo: true })
                              : window.confirm(pergunta);
    if (!ok) { return; }
    postar("/quimio/aplicacao/" + b.dataset.id + "/remover-baixa")
      .then(function (res) {
        if (res && res.ok) { window.location.reload(); return; }
        avisar("erro", "Não foi possível desfazer", (res && res.error) || "");
      })
      .catch(function () { avisar("erro", "Falha de comunicação", "Tente novamente."); });
  });

  // ------------------------------------------------------------ régua ⇄ guia ⇄ histórico
  var atual = null;
  function destacar(guia) {
    atual = (atual === guia) ? null : guia;
    document.querySelectorAll(".qt-guia").forEach(function (g) {
      g.classList.toggle("is-foco", atual !== null && g.dataset.guia === atual);
    });
    document.querySelectorAll(".qt-passo__btn").forEach(function (b) {
      b.classList.toggle("is-foco", atual !== null && b.dataset.guia === atual);
      b.setAttribute("aria-pressed", atual !== null && b.dataset.guia === atual ? "true" : "false");
    });
    document.querySelectorAll(".qt-ev").forEach(function (e) {
      e.classList.toggle("is-apagado", !!atual && e.dataset.guia !== atual);
    });
    var f = $("qtHistFiltro"); if (f) { f.textContent = atual ? "guia " + atual : "todas as guias"; }
    if (atual !== null) {
      var alvo = document.querySelector('.qt-guia[data-guia="' + CSS.escape(atual) + '"]');
      if (alvo) { alvo.scrollIntoView({ block: "nearest", behavior: "smooth" }); }
    }
  }
  document.querySelectorAll(".qt-passo__btn").forEach(function (b) {
    b.setAttribute("aria-pressed", "false");
    b.addEventListener("click", function () { destacar(b.dataset.guia); });
  });

  // ------------------------------------------------------------ pedir
  document.querySelectorAll(".js-qt-pedir").forEach(function (f) {
    f.addEventListener("submit", function (ev) {
      ev.preventDefault();
      var n = parseInt(f.querySelector("select").value, 10);
      var bt = f.querySelector("button");
      // O pedido leva alguns segundos (trava as aplicações antes de criar a
      // guia). Os dois formulários ficam travados para ninguém pedir duas vezes.
      var todos = document.querySelectorAll(".js-qt-pedir button, .js-qt-pedir select");
      todos.forEach(function (x) { x.disabled = true; });
      var txt = bt.textContent; bt.textContent = "Pedindo… (alguns segundos)";
      fetch("/quimio/" + encodeURIComponent(f.dataset.codigo) + "/pedir", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Requested-With": "fetch" },
        body: JSON.stringify({ quantidade: n })
      })
        .then(function (r) {
          if (r.status === 404) { throw new Error("O pedido pelo SGA ainda não está disponível neste servidor."); }
          return r.json();
        })
        .then(function (res) {
          if (res && res.ok) {
            // Pedir N cria N guias, uma por aplicação — cada uma com o seu card.
            var guias = (res.criadas || []).map(function (x) { return x.solicitacao_id; });
            var c = guias.length || n;
            avisar("ok", c + " aplicaç" + (c === 1 ? "ão pedida" : "ões pedidas"),
                   (c === 1 ? "Guia " : "Guias ") + guias.join(", ") + " em Solicitação Recebida.");
            setTimeout(function () { window.location.reload(); }, 500);
            return;
          }
          throw new Error((res && (res.erro || res.error)) || "Não foi possível pedir.");
        })
        .catch(function (e) {
          avisar("erro", "Não foi possível pedir", e.message);
          todos.forEach(function (x) { x.disabled = false; });
          bt.textContent = txt;
        });
    });
  });
})();
