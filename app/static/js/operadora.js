/* Nº do pedido / da autorização: só números (pedido do hospital, 22/11/2026). Mesma regra de
   app/utils/operadora.py:somente_numero — texto colado do portal vira o número; sem letras, ficam os dígitos. */
if (!window.soNumeroOperadora) {
  window.soNumeroOperadora = function (valor, autorizacao) {
    var s = String(valor || "").trim();
    if (!s) { return ""; }
    if (!/[A-Za-zÀ-ÿ]/.test(s)) { return s.replace(/\D/g, "").slice(0, 60); }
    if (autorizacao) { var m = /senha\D{0,40}?(\d{4,})/i.exec(s); if (m) { return m[1]; } }
    var n = /\d{5,}/.exec(s);
    return n ? n[0] : "";
  };
  document.addEventListener("input", function (ev) {
    var el = ev.target;
    if (!el || !el.classList || !el.classList.contains("js-so-numero")) { return; }
    var limpo = window.soNumeroOperadora(el.value, el.dataset.campo === "autorizacao");
    if (limpo !== el.value) { el.value = limpo; }
  });
}

/* Nº do pedido e nº da autorização na operadora — botão "#" do card.
   Janela criada na primeira vez que alguém a abre; grava em
   POST /solicitacao/<id>/operadora e recarrega a tela para o card mostrar. */
(function () {
  "use strict";
  if (window.__operadoraCarregado) { return; }
  window.__operadoraCarregado = true;

  var caixa = null, atual = null;

  function montar() {
    caixa = document.createElement("div");
    caixa.className = "op-modal";
    caixa.hidden = true;
    caixa.innerHTML =
      '<form class="op-caixa" novalidate>' +
      '  <header class="op-topo"><div><h3>Nº da operadora</h3><p class="op-sub"></p></div>' +
      '    <button type="button" class="op-x" aria-label="Fechar">&times;</button></header>' +
      '  <label class="op-campo">Nº do pedido na operadora' +
      '    <input type="text" name="pedido" maxlength="60" autocomplete="off" inputmode="numeric" class="js-so-numero" data-campo="pedido" placeholder="Só o número do protocolo"></label>' +
      '  <label class="op-campo">Nº da autorização' +
      '    <input type="text" name="autorizacao" maxlength="60" autocomplete="off" inputmode="numeric" class="js-so-numero" data-campo="autorizacao" placeholder="Só o número da senha/autorização"></label>' +
      '  <p class="op-erro" hidden></p>' +
      '  <footer class="op-pe"><button type="button" class="btn op-cancelar">Cancelar</button>' +
      '    <button type="submit" class="btn btn--primary">Salvar</button></footer>' +
      '</form>';
    document.body.appendChild(caixa);
    var fechar = function () { caixa.hidden = true; };
    caixa.querySelector(".op-x").addEventListener("click", fechar);
    caixa.querySelector(".op-cancelar").addEventListener("click", fechar);
    caixa.addEventListener("click", function (ev) { if (ev.target === caixa) { fechar(); } });
    document.addEventListener("keydown", function (ev) { if (ev.key === "Escape" && !caixa.hidden) { fechar(); } });
    caixa.querySelector("form").addEventListener("submit", async function (ev) {
      ev.preventDefault();
      var f = ev.target, erro = caixa.querySelector(".op-erro"), bt = f.querySelector("[type=submit]");
      erro.hidden = true; bt.disabled = true;
      try {
        var r = await fetch("/solicitacao/" + encodeURIComponent(atual) + "/operadora", {
          method: "POST", headers: { "Content-Type": "application/json", "X-Requested-With": "fetch" },
          body: JSON.stringify({ pedido: window.soNumeroOperadora(f.pedido.value), autorizacao: window.soNumeroOperadora(f.autorizacao.value, true) })
        });
        var d = await r.json().catch(function () { return {}; });
        if (!r.ok || !d.ok) { throw new Error(d.erro || "Não foi possível salvar."); }
        fechar();
        window.location.reload();
      } catch (e) {
        erro.textContent = e.message; erro.hidden = false; bt.disabled = false;
      }
    });
  }

  document.addEventListener("click", function (ev) {
    var b = ev.target.closest && ev.target.closest(".js-operadora");
    if (!b) { return; }
    ev.preventDefault();
    if (!caixa) { montar(); }
    atual = b.dataset.solicitacao;
    caixa.querySelector(".op-sub").textContent = (b.dataset.paciente || "") + " · guia " + atual;
    var f = caixa.querySelector("form");
    f.pedido.value = b.dataset.pedido || "";
    f.autorizacao.value = b.dataset.autorizacao || "";
    caixa.querySelector(".op-erro").hidden = true;
    f.querySelector("[type=submit]").disabled = false;
    caixa.hidden = false;
    f.pedido.focus();
  });
})();
