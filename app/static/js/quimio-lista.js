/* Quimio ocular — lista (templates/quimio/index.html).

   - modal do paciente: clique no nome (na tabela ou no card da etapa);
   - busca na aba Tratamentos, sem ida ao servidor;
   - setas e rolagem das abas de etapa, como na tela de Autorização;
   - nos cards das etapas, o chip "2ª de 6 · OD": o card é o da Autorização
     (autorizacao/_lista.html, compartilhado) e não sabe de tratamento; o chip
     entra por aqui, só nesta tela.
   Texto vindo do servidor entra sempre por textContent. */
(function () {
  "use strict";
  function $(id) { return document.getElementById(id); }
  function el(tag, cls, txt) {
    var e = document.createElement(tag);
    if (cls) { e.className = cls; }
    if (txt != null) { e.textContent = txt; }
    return e;
  }
  function ler(id) { try { return JSON.parse(($(id) || {}).textContent || "null"); } catch (e) { return null; } }

  var dados = {};
  (ler("qlDados") || []).forEach(function (d) { if (d) { dados[d.codigo] = d; } });
  var rotulos = ler("qlRotulos") || {};

  // ------------------------------------------------------------ modal do paciente
  var modal = $("qlModal"), anterior = null;
  function abrir(codigo) {
    var d = dados[codigo];
    if (!d || !modal) {
      // Paciente fora da lista atual (filtro): a tela do tratamento resolve.
      window.location.href = "/quimio/" + encodeURIComponent(codigo);
      return;
    }
    anterior = document.activeElement;
    var partes = (d.paciente || "?").trim().split(/\s+/);
    $("qlMIni").textContent = (partes[0][0] + (partes.length > 1 ? partes[partes.length - 1][0] : "")).toUpperCase();
    $("qlMNome").textContent = d.paciente;
    $("qlMSub").textContent = ["pront. " + d.pront, d.telefone].filter(Boolean).join(" · ");
    var dl = $("qlMDados"); dl.replaceChildren();
    [["Tratamento", d.codigo + " · ciclo " + (d.ciclo || 1)], ["Medicamento", d.medicamento || "—"], ["Olho", d.olho || "—"],
     ["Diagnóstico", d.diagnostico || "—"], ["Médico", d.medico || "—"], ["Convênio", d.convenio || "—"],
     ["Início", d.inicio || "—"], ["Sessões", d.previstas + " por bloco"]]
      .forEach(function (p) { var w = el("div"); w.appendChild(el("dt", null, p[0])); w.appendChild(el("dd", null, p[1])); dl.appendChild(w); });
    $("qlMProg").textContent = "Ciclo " + (d.ciclo || 1) + " · " + d.realizadas + " de " + d.previstas + " sessões realizadas";
    var f = $("qlMFaltam");
    f.textContent = d.faltam ? d.faltam + " ainda não pedida" + (d.faltam > 1 ? "s" : "") : "todas pedidas";
    f.className = d.faltam ? "ql-alerta" : "ql-ok";
    var ol = $("qlMAplic"); ol.replaceChildren();
    d.aplicacoes.forEach(function (a) {
      var li = el("li", "ql-ap is-" + a.situacao);
      // Cancelada não tem número: não ocupa lugar no bloco.
      var cancelada = a.situacao === "cancelada";
      li.appendChild(el("span", "ql-ap__n", cancelada ? "×" : String(a.ordem)));
      var meio = el("span", "ql-ap__meio");
      meio.appendChild(el("strong", null, cancelada ? "Aplicação cancelada" : a.ordem + "ª aplicação"));
      meio.appendChild(el("span", null, a.guia ? "guia " + a.guia + (a.etapa ? " · " + a.etapa : "")
                                                : (a.situacao === "nao_solicitada" ? "ainda não existe no convênio" : "")));
      li.appendChild(meio);
      li.appendChild(el("span", "ql-selo is-" + a.situacao, a.nome));
      li.appendChild(el("span", "ql-ap__quando", a.quando || (a.situacao === "nao_solicitada" ? "sem data" : "")));
      ol.appendChild(li);
    });
    $("qlMAbrir").href = "/quimio/" + encodeURIComponent(d.codigo);
    modal.hidden = false;
    document.body.style.overflow = "hidden";
    modal.querySelector(".ql-modal__x").focus();
  }
  function fechar() {
    if (!modal || modal.hidden) { return; }
    modal.hidden = true;
    document.body.style.overflow = "";
    if (anterior && anterior.focus) { anterior.focus(); }
  }
  document.addEventListener("click", function (ev) {
    var b = ev.target.closest(".js-ql-paciente");
    if (b) { ev.preventDefault(); abrir(b.dataset.codigo); return; }
    if (ev.target.closest("[data-ql-fechar]")) { fechar(); }
  });
  document.addEventListener("keydown", function (ev) { if (ev.key === "Escape") { fechar(); } });

  // ------------------------------------------------------------ busca (aba Tratamentos)
  var busca = $("qlBusca");
  function normal(t) { return (t || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, ""); }
  function filtrar() {
    var t = normal(busca.value.trim()), n = 0;
    document.querySelectorAll(".ql-linha-t").forEach(function (l) {
      var ok = !t || normal(l.dataset.busca).indexOf(t) >= 0;
      l.hidden = !ok; if (ok) { n++; }
    });
    // Na aba de etapa a busca vale para os cards (paciente, prontuário, guia).
    document.querySelectorAll("#lista .card").forEach(function (c) {
      var ok = !t || normal((c.dataset.paciente || "") + " " + (c.dataset.cod || "") + " " +
                           (c.dataset.solicitacao || "") + " " + (c.dataset.medico || "") + " " +
                           (c.dataset.convenio || "")).indexOf(t) >= 0;
      c.style.display = ok ? "" : "none";
    });
    var vazio = $("qlSemBusca"); if (vazio) { vazio.hidden = n > 0 || !document.querySelector(".ql-linha-t"); }
  }
  if (busca) { busca.addEventListener("input", filtrar); if (busca.value) { filtrar(); } }

  // ------------------------------------------------------------ cards das etapas
  document.querySelectorAll("#lista .card[data-solicitacao]").forEach(function (c) {
    var r = rotulos[c.dataset.solicitacao];
    if (!r) { return; }
    var chips = c.querySelector(".chips");
    // Guia dividida por olho traz um rótulo por tratamento: um chip cada.
    // Card de um olho só (guia separada): só o rótulo daquele olho.
    var lista = r.rotulos || [r.rotulo], olho = c.dataset.olho;
    if (olho) { lista = lista.filter(function (t) { return / · (OD|OE)$/.test(t) ? t.slice(-2) === olho : true; }); }
    if (chips) { lista.forEach(function (t) { chips.appendChild(el("span", "chip chip--info", t)); }); }
    // O nome do paciente abre o mesmo modal da aba Tratamentos.
    var nome = c.querySelector(".card__name");
    if (nome) {
      var b = el("button", "ql-pac__nome ql-pac__nome--card js-ql-paciente", nome.textContent);
      b.type = "button"; b.dataset.codigo = (olho && r.codigos && r.codigos[olho]) || r.codigo;
      nome.replaceChildren(b);
    }
  });

  // ------------------------------------------------------------ abas roláveis
  var wrap = document.querySelector(".tabs-wrap"), tabs = wrap && wrap.querySelector(".tabs");
  if (tabs) {
    var atualizar = function () {
      var max = tabs.scrollWidth - tabs.clientWidth;
      wrap.classList.toggle("has-left", tabs.scrollLeft > 1);
      wrap.classList.toggle("has-right", tabs.scrollLeft < max - 1);
    };
    var rolar = function (s) { tabs.scrollBy({ left: s * Math.max(tabs.clientWidth * 0.7, 160), behavior: "smooth" }); };
    var prev = wrap.querySelector(".tabs-nav--prev"), next = wrap.querySelector(".tabs-nav--next");
    if (prev) { prev.addEventListener("click", function () { rolar(-1); }); }
    if (next) { next.addEventListener("click", function () { rolar(1); }); }
    tabs.addEventListener("scroll", atualizar, { passive: true });
    window.addEventListener("resize", atualizar);
    var ativa = tabs.querySelector(".tab.is-active");
    if (ativa) { ativa.scrollIntoView({ block: "nearest", inline: "center" }); }
    atualizar();
  }
})();
