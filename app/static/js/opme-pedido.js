/* Pedido de OPME: mudar etapa, situação dos itens, comentar, anexar, enviar ao MV. */
(function () {
    "use strict";
    var raiz = document.querySelector(".op-detalhe");
    if (!raiz) { return; }
    var id = raiz.dataset.pedido, erro = document.getElementById("opErro");

    function post(url, dados) {
        erro.textContent = "";
        return fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(dados || {}) })
            .then(function (r) { return r.json().catch(function () { return { ok: false, erro: "Resposta inválida do servidor." }; }); })
            .then(function (j) { if (!j.ok) { throw new Error(j.erro || "Não foi possível salvar."); } return j; });
    }
    function falhou(e) { erro.textContent = e.message; window.scrollTo({ top: document.body.scrollHeight, behavior: "smooth" }); }
    function recarregar() { location.reload(); }

    raiz.addEventListener("click", function (ev) {
        var b = ev.target.closest(".op-mover");
        if (b) {
            b.disabled = true;
            var t = document.getElementById("opTextoEtapa");
            post("/opme/" + id + "/etapa", { etapa: b.dataset.etapa, texto: t ? t.value : "" })
                .then(recarregar).catch(function (e) { b.disabled = false; falhou(e); });
        }
    });

    raiz.addEventListener("change", function (ev) {
        var s = ev.target.closest(".op-sit");
        if (s) { post("/opme/" + id + "/item/" + s.dataset.item, { situacao: s.value }).then(recarregar).catch(falhou); }
    });

    var com = document.getElementById("opComentar");
    if (com) {
        com.addEventListener("click", function () {
            var t = document.getElementById("opComentario").value.trim();
            if (!t) { return; }
            com.disabled = true;
            post("/opme/" + id + "/comentario", { texto: t }).then(recarregar).catch(function (e) { com.disabled = false; falhou(e); });
        });
    }

    var env = document.getElementById("opEnviarMv");
    if (env) {
        env.addEventListener("click", function () {
            env.disabled = true;
            post("/opme/" + id + "/enviar_mv").then(recarregar).catch(function (e) { env.disabled = false; falhou(e); });
        });
    }

    var compra = document.getElementById("opGerarCompra");
    if (compra) {
        compra.addEventListener("click", function () {
            var ids = Array.prototype.map.call(document.querySelectorAll(".op-compra-item:checked"), function (c) { return c.value; });
            if (!ids.length) { falhou(new Error("Marque os itens que vão para compra.")); return; }
            if (!window.confirm("Criar no MV a solicitação de compra de OPME com " + ids.length + " item(ns)?")) { return; }
            compra.disabled = true;
            post("/opme/" + id + "/compra", { itens: ids }).then(recarregar).catch(function (e) { compra.disabled = false; falhou(e); });
        });
    }

    var canc = document.getElementById("opCancelar");
    if (canc) {
        canc.addEventListener("click", function () {
            var motivo = window.prompt("Motivo do cancelamento do pedido:");
            if (!motivo || !motivo.trim()) { return; }
            post("/opme/" + id + "/etapa", { etapa: "cancelado", texto: motivo.trim() }).then(recarregar).catch(falhou);
        });
    }

    var arq = document.getElementById("opArquivos");
    if (arq) {
        arq.addEventListener("change", function () {
            if (!arq.files.length) { return; }
            var fd = new FormData();
            Array.prototype.forEach.call(arq.files, function (f) { fd.append("arquivos", f); });
            fetch("/opme/" + id + "/anexo", { method: "POST", body: fd })
                .then(function (r) { return r.json(); })
                .then(function (j) { if (!j.ok) { throw new Error(j.erro || "Falha ao anexar."); } recarregar(); })
                .catch(falhou);
        });
    }
})();
