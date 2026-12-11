/* Novo pedido de OPME: escolher a solicitação, montar os itens e enviar. */
(function () {
    "use strict";
    var $ = function (id) { return document.getElementById(id); };
    function esc(v) {
        return String(v == null ? "" : v).replace(/[&<>"']/g, function (c) {
            return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
        });
    }
    function atraso(fn, ms) {
        var t; return function () { var a = arguments, s = this; clearTimeout(t); t = setTimeout(function () { fn.apply(s, a); }, ms); };
    }

    /* ---------- Solicitação ---------- */
    var buscaSol = $("opBuscaSol");
    if (buscaSol) {
        buscaSol.focus();
        buscaSol.addEventListener("input", atraso(function () {
            var q = buscaSol.value.trim(), lista = $("opSolLista");
            if (q.length < 2) { lista.innerHTML = ""; return; }
            fetch("/opme/buscar/solicitacoes?q=" + encodeURIComponent(q)).then(function (r) { return r.json(); })
                .then(function (j) {
                    lista.innerHTML = (j.itens || []).map(function (s) {
                        var url = "/opme/novo?solicitacao=" + encodeURIComponent(s.SolicitacaoID) +
                            (window.OPME_VOLTAR ? "&voltar=" + encodeURIComponent(window.OPME_VOLTAR) : "");
                        return "<li><a href='" + url + "'><strong>" + esc(s.Paciente) + "</strong> · pront. " + esc(s.Pront) +
                            "<small>Guia " + esc(s.SolicitacaoID) + " · " + esc(s.Proc || "") + " · " + esc(s.Medico || "") +
                            (s.Etapa ? " · " + esc(s.Etapa) : "") + (s.DataCirurgia ? " · cirurgia " + esc(s.DataCirurgia) : "") +
                            (s.Aviso ? " · aviso " + esc(s.Aviso) : "") + "</small></a></li>";
                    }).join("") || "<li class='op-mudo'>Nada encontrado.</li>";
                });
        }, 300));
    }

    /* ---------- Itens ---------- */
    var corpo = document.querySelector("#opItens tbody");
    if (!corpo) { return; }

    function atualizarVazio() { $("opSemItens").hidden = corpo.children.length > 0; $("opItens").hidden = !corpo.children.length; }

    function addItem(prod) {
        var tr = document.createElement("tr");
        tr.dataset.cod = prod && prod.cod ? prod.cod : "";
        var saldo = prod && prod.cod ? (prod.saldo > 0
            ? "<span class='op-chip op-chip--ok'>" + prod.saldo + " em consignado</span>"
            : "<span class='op-chip op-chip--mudo'>sem saldo consignado</span>") : "<span class='op-chip op-chip--mudo'>sem cadastro</span>";
        tr.innerHTML =
            "<td>" + (prod && prod.cod
                ? "<input type='hidden' class='op-desc' value='" + esc(prod.nome) + "'><strong>" + esc(prod.nome) + "</strong><small>cód. " + esc(prod.cod) + " · " + saldo + "</small>"
                : "<input class='op-desc' placeholder='Descreva o item (material, medida, marca)' aria-label='Descrição do item'>" + "<small>" + saldo + "</small>") +
            "</td><td><input class='op-qt' type='number' min='1' step='1' value='1' aria-label='Quantidade'></td>" +
            "<td><input class='op-forn' placeholder='Opcional' aria-label='Fornecedor preferido'></td>" +
            "<td><input class='op-obs' placeholder='Opcional' aria-label='Observação do item'></td>" +
            "<td><button type='button' class='btn btn-sm op-remover' aria-label='Remover item'><i class='fa-solid fa-trash' aria-hidden='true'></i></button></td>";
        corpo.appendChild(tr);
        atualizarVazio();
        var foco = tr.querySelector(prod && prod.cod ? ".op-qt" : ".op-desc"); if (foco) { foco.focus(); }
    }

    corpo.addEventListener("click", function (ev) {
        var b = ev.target.closest(".op-remover");
        if (b) { b.closest("tr").remove(); atualizarVazio(); }
    });
    $("opItemLivre").addEventListener("click", function () { addItem(null); });

    var buscaProd = $("opBuscaProd"), listaProd = $("opProdLista"), achados = [];
    buscaProd.addEventListener("input", atraso(function () {
        var q = buscaProd.value.trim();
        if (q.length < 2) { listaProd.innerHTML = ""; return; }
        listaProd.innerHTML = "<li class='op-mudo'>Buscando no MV…</li>";
        fetch("/opme/buscar/produtos?q=" + encodeURIComponent(q)).then(function (r) { return r.json(); })
            .then(function (j) {
                achados = j.itens || [];
                listaProd.innerHTML = j.erro ? "<li class='op-erro'>" + esc(j.erro) + "</li>" : (achados.map(function (p, i) {
                    return "<li><button type='button' data-i='" + i + "'><strong>" + esc(p.nome) + "</strong><small>cód. " + esc(p.cod) +
                        (p.consignado ? " · consignado" : "") + " · " + (p.saldo > 0 ? p.saldo + " em saldo consignado" : "sem saldo consignado") +
                        "</small></button></li>";
                }).join("") || "<li class='op-mudo'>Nenhuma OPME com esse nome no MV. Use “Item sem cadastro”.</li>");
            });
    }, 350));
    listaProd.addEventListener("click", function (ev) {
        var b = ev.target.closest("button[data-i]");
        if (!b) { return; }
        addItem(achados[+b.dataset.i]);
        listaProd.innerHTML = ""; buscaProd.value = "";
    });
    atualizarVazio();

    /* ---------- Enviar ---------- */
    var soMarcar = $("opSoMarcar");
    if (soMarcar) {
        soMarcar.addEventListener("click", function () {
            var btn = this, erro = $("opErro");
            erro.textContent = "";
            btn.disabled = true;
            fetch("/opme/novo?solicitacao=" + encodeURIComponent($("opSalvar").dataset.sol), {
                method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ itens: [], so_marcar: true, observacao: $("opObs").value, urgente: $("opUrgente").checked })
            }).then(function (r) { return r.json(); }).then(function (j) {
                if (!j.ok) { throw new Error(j.erro || "Não foi possível salvar."); }
                location.href = j.url;
            }).catch(function (e) { erro.textContent = e.message; btn.disabled = false; });
        });
    }

    $("opSalvar").addEventListener("click", function () {
        var btn = this, erro = $("opErro");
        erro.textContent = "";
        var itens = Array.prototype.map.call(corpo.children, function (tr) {
            return { cd_produto: tr.dataset.cod, descricao: tr.querySelector(".op-desc").value.trim(),
                quantidade: tr.querySelector(".op-qt").value, fornecedor: tr.querySelector(".op-forn").value.trim(),
                observacao: tr.querySelector(".op-obs").value.trim() };
        });
        if (!itens.length) { erro.textContent = "Inclua pelo menos um item."; return; }
        if (itens.some(function (i) { return !i.descricao; })) { erro.textContent = "Descreva todos os itens sem cadastro."; return; }
        btn.disabled = true;
        fetch("/opme/novo?solicitacao=" + encodeURIComponent(btn.dataset.sol), {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ itens: itens, observacao: $("opObs").value, urgente: $("opUrgente").checked })
        }).then(function (r) { return r.json(); }).then(function (j) {
            if (!j.ok) { throw new Error(j.erro || "Não foi possível salvar."); }
            location.href = j.url;
        }).catch(function (e) { erro.textContent = e.message; btn.disabled = false; });
    });
})();
