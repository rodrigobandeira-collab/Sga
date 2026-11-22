/* Quadro do setor de OPME: mover pedidos entre etapas (arrastar ou menu). */
(function () {
    "use strict";
    var quadro = document.querySelector(".op-quadro");
    if (!quadro || quadro.dataset.setor !== "1") { return; }
    var erro = document.getElementById("opErro");

    function mover(id, etapa, card) {
        var texto = "";
        if (etapa === "cancelado") {
            texto = window.prompt("Motivo do cancelamento do pedido #" + id + ":");
            if (!texto || !texto.trim()) { return Promise.resolve(false); }
        }
        if (card) { card.classList.add("op-kcard--movendo"); }
        erro.textContent = "";
        return fetch("/opme/" + id + "/etapa", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ etapa: etapa, texto: texto })
        }).then(function (r) { return r.json(); }).then(function (j) {
            if (!j.ok) { throw new Error(j.erro || "Não foi possível mover."); }
            location.reload();
        }).catch(function (e) {
            if (card) { card.classList.remove("op-kcard--movendo"); }
            erro.textContent = "#" + id + ": " + e.message;
        });
    }

    quadro.addEventListener("change", function (ev) {
        var s = ev.target.closest(".op-kmover");
        if (!s || !s.value) { return; }
        var card = s.closest(".op-kcard");
        mover(card.dataset.id, s.value, card).then(function () { s.value = ""; });
    });

    var arrastando = null;
    quadro.addEventListener("dragstart", function (ev) {
        var card = ev.target.closest(".op-kcard");
        if (!card) { return; }
        arrastando = card;
        ev.dataTransfer.effectAllowed = "move";
        ev.dataTransfer.setData("text/plain", card.dataset.id);
        card.classList.add("op-kcard--arrastando");
    });
    quadro.addEventListener("dragend", function () {
        if (arrastando) { arrastando.classList.remove("op-kcard--arrastando"); }
        arrastando = null;
        quadro.querySelectorAll(".op-coluna--alvo").forEach(function (c) { c.classList.remove("op-coluna--alvo"); });
    });
    quadro.addEventListener("dragover", function (ev) {
        var col = ev.target.closest(".op-coluna");
        if (!col || !arrastando) { return; }
        ev.preventDefault();
        quadro.querySelectorAll(".op-coluna--alvo").forEach(function (c) { if (c !== col) { c.classList.remove("op-coluna--alvo"); } });
        col.classList.add("op-coluna--alvo");
    });
    quadro.addEventListener("drop", function (ev) {
        var col = ev.target.closest(".op-coluna");
        if (!col || !arrastando) { return; }
        ev.preventDefault();
        var card = arrastando;
        if (card.closest(".op-coluna") === col) { return; }
        col.querySelector(".op-coluna__lista").prepend(card);
        mover(card.dataset.id, col.dataset.etapa, card);
    });
})();
