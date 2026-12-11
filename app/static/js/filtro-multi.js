/* Filtro de múltipla escolha (médico, convênio, orientador...).

   Transforma <select multiple class="js-multi"> num botão com lista de
   caixinhas, busca e "Aplicar". O select continua no formulário (escondido) e
   é ele que vai no GET — medico=A&medico=B —, então o servidor recebe o mesmo
   que receberia de um select comum, só que com vários valores.

   data-todos="Todos os médicos"   texto quando nada está marcado
   data-rotulo="Médicos"            "Médicos: 3" quando há vários
   Ao aplicar, dispara `change` no select (os listeners que já enviam o
   formulário continuam valendo); com data-enviar, envia o formulário. */
(function () {
  "use strict";
  function el(tag, cls, txt) {
    var e = document.createElement(tag);
    if (cls) { e.className = cls; }
    if (txt != null) { e.textContent = txt; }
    return e;
  }
  function normal(t) { return (t || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, ""); }
  var aberto = null;

  function montar(sel) {
    if (sel.dataset.fmPronto) { return; }
    sel.dataset.fmPronto = "1";
    var opcoes = Array.prototype.filter.call(sel.options, function (o) { return o.value !== ""; });
    var todos = sel.dataset.todos || "Todos";
    var rotulo = sel.dataset.rotulo || "";

    var caixa = el("div", "fm");
    var botao = el("button", "field fm__btn");
    botao.type = "button";
    botao.setAttribute("aria-haspopup", "true");
    botao.setAttribute("aria-expanded", "false");
    if (sel.getAttribute("aria-label")) { botao.setAttribute("aria-label", sel.getAttribute("aria-label")); }
    var painel = el("div", "fm__painel");
    painel.hidden = true;

    var busca = null;
    if (opcoes.length > 8) {
      busca = el("input", "field fm__busca");
      busca.type = "search";
      busca.placeholder = "Procurar…";
      painel.appendChild(busca);
    }
    var lista = el("div", "fm__lista");
    var caixas = opcoes.map(function (o) {
      var lab = el("label", "fm__item");
      var cb = el("input");
      cb.type = "checkbox";
      cb.value = o.value;
      cb.checked = o.selected;
      lab.appendChild(cb);
      lab.appendChild(el("span", null, o.textContent.trim()));
      lab.dataset.busca = normal(o.textContent);
      lista.appendChild(lab);
      return cb;
    });
    if (!opcoes.length) { lista.appendChild(el("p", "fm__vazio", "Nenhuma opção.")); }
    painel.appendChild(lista);
    var pe = el("div", "fm__pe");
    var limpar = el("button", "link-btn fm__limpar", "Limpar");
    limpar.type = "button";
    var aplicar = el("button", "btn btn--primary fm__aplicar", "Aplicar");
    aplicar.type = "button";
    pe.appendChild(limpar);
    pe.appendChild(aplicar);
    painel.appendChild(pe);

    function marcados() { return opcoes.filter(function (o) { return o.selected; }); }
    function texto() {
      var m = marcados();
      botao.classList.toggle("is-on", m.length > 0);
      if (!m.length) { botao.textContent = todos; botao.title = todos; return; }
      // data-curto: texto do botão sem o que só serve na lista (ex.: a contagem "(12)").
      var nome = function (o) { return (o.dataset.curto || o.textContent).trim(); };
      botao.title = m.map(nome).join("\n");
      botao.textContent = m.length === 1 ? nome(m[0])
                                         : (rotulo ? rotulo + ": " + m.length : m.length + " selecionados");
    }
    function fechar(aplicarMudanca) {
      if (painel.hidden) { return; }
      painel.hidden = true;
      botao.setAttribute("aria-expanded", "false");
      if (aberto === fechar) { aberto = null; }
      var mudou = false;
      caixas.forEach(function (cb, i) {
        if (aplicarMudanca) {
          if (opcoes[i].selected !== cb.checked) { mudou = true; opcoes[i].selected = cb.checked; }
        } else {
          cb.checked = opcoes[i].selected;
        }
      });
      texto();
      if (mudou) {
        sel.dispatchEvent(new Event("change", { bubbles: true }));
        if (sel.dataset.enviar !== undefined && sel.form) { sel.form.submit(); }
      }
    }
    botao.addEventListener("click", function () {
      if (!painel.hidden) { fechar(true); return; }
      if (aberto) { aberto(true); }
      painel.hidden = false;
      botao.setAttribute("aria-expanded", "true");
      aberto = fechar;
      if (busca) { busca.value = ""; filtrar(); busca.focus(); }
    });
    function filtrar() {
      var t = normal(busca.value.trim());
      lista.querySelectorAll(".fm__item").forEach(function (l) { l.hidden = t && l.dataset.busca.indexOf(t) < 0; });
    }
    if (busca) {
      busca.addEventListener("input", filtrar);
      busca.addEventListener("keydown", function (ev) { if (ev.key === "Enter") { ev.preventDefault(); fechar(true); } });
    }
    limpar.addEventListener("click", function () { caixas.forEach(function (cb) { cb.checked = false; }); });
    aplicar.addEventListener("click", function () { fechar(true); });
    painel.addEventListener("keydown", function (ev) { if (ev.key === "Escape") { fechar(false); botao.focus(); } });

    sel.hidden = true;
    sel.classList.add("fm__select");
    sel.parentNode.insertBefore(caixa, sel);
    caixa.appendChild(botao);
    caixa.appendChild(painel);
    caixa.appendChild(sel);
    texto();
  }

  // Clique fora aplica o que foi marcado (é o que se espera de um filtro).
  document.addEventListener("click", function (ev) {
    if (aberto && !ev.target.closest(".fm")) { aberto(true); }
  });
  function iniciar() { document.querySelectorAll("select.js-multi").forEach(montar); }
  if (document.readyState === "loading") { document.addEventListener("DOMContentLoaded", iniciar); } else { iniciar(); }
  window.filtroMulti = { iniciar: iniciar };
})();
