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

    /* Anexos do OPME: cada grupo (documentos para o convênio / do setor) tem o seu botão. */
    raiz.addEventListener("change", function (ev) {
        var arq = ev.target.closest(".op-arquivos");
        if (!arq || !arq.files.length) { return; }
        var fd = new FormData();
        fd.append("categoria", arq.dataset.categoria || "setor");
        Array.prototype.forEach.call(arq.files, function (f) { fd.append("arquivos", f); });
        fetch("/opme/" + id + "/anexo", { method: "POST", body: fd })
            .then(function (r) { return r.json(); })
            .then(function (j) { if (!j.ok) { throw new Error(j.erro || "Falha ao anexar."); } recarregar(); })
            .catch(falhou);
    });

    /* Autorização do OPME no convênio. */
    raiz.addEventListener("click", function (ev) {
        var b = ev.target.closest(".op-aut-mover");
        if (!b) { return; }
        var val = function (i) { var e = document.getElementById(i); return e ? e.value.trim() : ""; };
        b.disabled = true;
        post("/opme/" + id + "/autorizacao", { etapa: b.dataset.etapa, guia: val("opAutGuia"), numero: val("opAutNumero"), motivo: val("opAutMotivo") })
            .then(recarregar).catch(function (e) { b.disabled = false; falhou(e); });
    });

    /* Incluir itens depois (pedido aberto só para marcar que tem OPME). */
    function incluir(item) {
        var qt = window.prompt("Quantidade de " + item.descricao + ":", "1");
        if (qt === null) { return; }
        item.quantidade = qt;
        post("/opme/" + id + "/itens", { itens: [item] }).then(recarregar).catch(falhou);
    }
    var busca = document.getElementById("opBuscaProd"), lista = document.getElementById("opProdLista"), achados = [], espera;
    function esc(t) { var d = document.createElement("div"); d.textContent = t == null ? "" : String(t); return d.innerHTML; }
    if (busca) {
        busca.addEventListener("input", function () {
            clearTimeout(espera);
            espera = setTimeout(function () {
                var q = busca.value.trim();
                if (q.length < 2) { lista.innerHTML = ""; return; }
                lista.innerHTML = "<li class='op-mudo'>Buscando no MV…</li>";
                fetch("/opme/buscar/produtos?q=" + encodeURIComponent(q)).then(function (r) { return r.json(); }).then(function (j) {
                    achados = j.itens || [];
                    lista.innerHTML = j.erro ? "<li class='op-erro'>" + esc(j.erro) + "</li>" : (achados.map(function (p, i) {
                        return "<li><button type='button' data-i='" + i + "'><strong>" + esc(p.nome) + "</strong><small>cód. " + esc(p.cod) +
                            " · " + (p.saldo > 0 ? p.saldo + " em saldo consignado" : "sem saldo consignado") + "</small></button></li>";
                    }).join("") || "<li class='op-mudo'>Nenhuma OPME com esse nome no MV. Use “Item sem cadastro”.</li>");
                });
            }, 350);
        });
        lista.addEventListener("click", function (ev) {
            var b = ev.target.closest("button[data-i]");
            if (!b) { return; }
            var p = achados[+b.dataset.i];
            lista.innerHTML = ""; busca.value = "";
            incluir({ cd_produto: p.cod, descricao: p.nome });
        });
    }
    var livre = document.getElementById("opItemLivre");
    if (livre) {
        livre.addEventListener("click", function () {
            var d = window.prompt("Descreva o item (sem cadastro no MV):");
            if (d && d.trim()) { incluir({ descricao: d.trim() }); }
        });
    }
})();
