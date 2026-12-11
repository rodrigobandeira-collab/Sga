/* Busca que vai ao servidor sem recarregar a página.

   Recarregar a página a cada pausa na digitação tirava o campo de quem
   digitava: as letras seguintes se perdiam e o texto ficava selecionado.
   Aqui a página é pedida por fetch e só as regiões indicadas são trocadas;
   o campo de busca e o resto da tela ficam como estão.

   sgaBuscaSemRecarregar({
     form, campo,               // o formulário dos filtros e o input de busca
     trocar: ['#areaResultado', '.page-counters'],   // regiões trocadas
     pausa: 600, minimo: 3,     // espera ao digitar e tamanho mínimo do termo
     depois: function () {}     // roda depois da troca (rebind, decoração)
   });                                                                     */
(function () {
  "use strict";

  function rodarScripts(raiz) {
    // innerHTML não executa <script>: recria cada um. JSON (application/json)
    // continua inerte, porque o tipo é copiado.
    raiz.querySelectorAll("script").forEach(function (velho) {
      var novo = document.createElement("script");
      Array.prototype.forEach.call(velho.attributes, function (a) { novo.setAttribute(a.name, a.value); });
      novo.textContent = velho.textContent;
      velho.parentNode.replaceChild(novo, velho);
    });
  }

  window.sgaBuscaSemRecarregar = function (op) {
    var form = op.form, campo = op.campo;
    if (!form || !campo) { return; }
    var regioes = op.trocar || [];
    var pausa = op.pausa || 600, minimo = op.minimo == null ? 3 : op.minimo;
    var ultimo = campo.value.trim(), espera = null, pedido = 0;

    function buscar() {
      ultimo = campo.value.trim();
      var url = (form.getAttribute("action") || window.location.pathname);
      url += (url.indexOf("?") === -1 ? "?" : "&") + new URLSearchParams(new FormData(form)).toString();
      var meu = ++pedido;
      var principal = document.querySelector(regioes[0]);
      if (principal) { principal.style.opacity = ".55"; }
      fetch(url, { credentials: "same-origin" })
        .then(function (r) { if (!r.ok) { throw new Error(r.status); } return r.text(); })
        .then(function (html) {
          if (meu !== pedido) { return; }        // já saiu uma busca mais nova
          var doc = new DOMParser().parseFromString(html, "text/html");
          regioes.forEach(function (sel) {
            var novo = doc.querySelector(sel), velho = document.querySelector(sel);
            if (novo && velho) { velho.innerHTML = novo.innerHTML; rodarScripts(velho); }
          });
          if (principal) { principal.style.opacity = ""; }
          history.replaceState(null, "", url);
          if (typeof op.depois === "function") { op.depois(doc); }
        })
        .catch(function () { if (meu === pedido) { form.submit(); } });
    }

    campo.addEventListener("input", function () {
      clearTimeout(espera);
      var t = campo.value.trim();
      if (t === ultimo || (t.length > 0 && t.length < minimo)) { return; }
      espera = setTimeout(buscar, pausa);
    });
    // Enter no campo de busca: busca na hora, também sem recarregar.
    form.addEventListener("submit", function (ev) {
      if (document.activeElement !== campo) { return; }
      ev.preventDefault();
      clearTimeout(espera);
      buscar();
    });
  };
})();

/* Botões Excel/PDF (.js-exportar): baixam a lista com os filtros que estão na
   tela AGORA — a busca acima troca a URL sem recarregar, então o link é
   montado na hora do clique a partir do endereço atual. */
document.addEventListener("click", function (ev) {
  var a = ev.target.closest && ev.target.closest(".js-exportar");
  if (!a) { return; }
  var u = new URL(window.location.href);
  var form = document.querySelector("form.filters");
  if (form) {
    // O que está nos filtros (inclusive o que acabou de ser digitado).
    var fd = new FormData(form);
    Array.from(new Set(Array.from(fd.keys()))).forEach(function (k) {
      u.searchParams.delete(k);
      fd.getAll(k).forEach(function (v) { if (String(v).trim() !== "") { u.searchParams.append(k, v); } });
    });
  }
  u.searchParams.delete("page");
  u.searchParams.set("exportar", a.dataset.formato);
  a.href = u.pathname + u.search;
});
