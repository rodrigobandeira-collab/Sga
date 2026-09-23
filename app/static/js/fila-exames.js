/* =============================================================================
   SGA — Fila de exames: mover o pedido de etapa
   -----------------------------------------------------------------------------
   Mesmo padrão da tela de cirurgias: uma ação primária "Enviar para" que abre o
   modal de etapas (#modalStatus), em vez de um botão por destino. Com nove
   etapas configuradas, um botão por destino faria o card crescer sem limite e
   os rótulos quebrarem em duas linhas.

   Os destinos vêm do servidor em data-destinos (status_transicao), porque cada
   etapa permite um conjunto diferente. Delegado no document: o scroll infinito
   acrescenta cards depois do carregamento.
============================================================================= */
(function () {
    "use strict";

    var URL_STATUS = window.EXAMES_STATUS_URL || "/exames/status";
    var atual = null;      // { item, linha }

    function $(id) { return document.getElementById(id); }

    function fechar() {
        var modal = $("modalStatus");
        if (!modal) { return; }
        modal.style.display = "none";
        modal.classList.remove("show");     // o CSS antigo abria pela classe
        atual = null;
    }

    function abrir(botao) {
        var modal = $("modalStatus");
        var select = $("selectStatus");
        if (!modal || !select) {
            console.error("Modal '#modalStatus' não está na página.");
            return;
        }

        var destinos = [];
        try {
            destinos = JSON.parse(botao.dataset.destinos || "[]");
        } catch (err) {
            console.error("Destinos inválidos no card:", err);
        }
        if (!destinos.length) {
            window.avisar("Nenhuma etapa de destino configurada para esta etapa.");
            return;
        }

        atual = { item: botao.dataset.item, linha: botao.closest(".card, .dense__row") };

        select.innerHTML = "";
        destinos.forEach(function (d) {
            var op = document.createElement("option");
            op.value = d.StatusID;
            op.textContent = d.StatusNome;
            select.appendChild(op);
        });

        // Diz de qual pedido se trata: quem abre o modal a partir de vinte cards
        // não tem como conferir se clicou no certo.
        var sub = $("mst-sub");
        if (sub) {
            var partes = [];
            if (botao.dataset.paciente) { partes.push(botao.dataset.paciente); }
            if (botao.dataset.pedido) {
                partes.push('pedido <span class="mst-sub-guia">' + botao.dataset.pedido + "</span>");
            }
            sub.innerHTML = partes.join(" · ");
        }

        modal.style.display = "flex";
        select.focus();
    }

    async function confirmar() {
        var select = $("selectStatus");
        if (!atual || !select) { return; }

        var destino = select.options[select.selectedIndex];
        var botao = $("btnConfirmStatus");
        botao.disabled = true;
        try {
            var res = await fetch(URL_STATUS, {
                method: "POST",
                credentials: "same-origin",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ id: atual.item, status_id: select.value })
            });
            var dados = await res.json().catch(function () { return {}; });
            if (!res.ok) {
                window.avisar(dados.error || "Não foi possível mover o pedido.");
                return;
            }
            // Sai da aba atual: continuar na tela seria mostrar um pedido que já
            // não pertence a esta etapa.
            if (atual.linha) { atual.linha.remove(); }
            fechar();
            window.avisar("Pedido enviado para " + (destino ? destino.textContent : "a próxima etapa") + ".");
        } catch (err) {
            console.error("Erro ao mover pedido:", err);
            window.avisar("Erro de conexão ao mover o pedido.");
        } finally {
            botao.disabled = false;
        }
    }

    async function desfazer(botao) {
        var ok = await window.confirmar({
            titulo: "Desfazer a última movimentação?",
            texto: "O pedido volta para a etapa anterior.",
            alvo: botao.dataset.paciente || ("pedido " + botao.dataset.pedido),
            perigo: true, ok: "Desfazer"
        });
        if (!ok) { return; }

        botao.disabled = true;
        try {
            var res = await fetch(window.EXAMES_DESFAZER_URL || "/exames/desfazer", {
                method: "POST",
                credentials: "same-origin",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ id: botao.dataset.item })
            });
            var dados = await res.json().catch(function () { return {}; });
            if (!res.ok) {
                window.avisar(dados.error || "Não foi possível desfazer.");
                botao.disabled = false;
                return;
            }
            var linha = botao.closest(".card, .dense__row");
            if (linha) { linha.remove(); }
        } catch (err) {
            console.error("Erro ao desfazer:", err);
            window.avisar("Erro de conexão ao desfazer.");
            botao.disabled = false;
        }
    }

    document.addEventListener("click", function (ev) {
        var enviar = ev.target.closest(".js-enviar-para");
        if (enviar) { ev.preventDefault(); abrir(enviar); return; }

        var voltar = ev.target.closest(".js-desfazer");
        if (voltar) { ev.preventDefault(); desfazer(voltar); return; }

        var modal = $("modalStatus");
        if (!modal || modal.style.display === "none" || !modal.style.display) { return; }

        if (ev.target.closest("#btnConfirmStatus")) { ev.preventDefault(); confirmar(); return; }
        if (ev.target.closest("#btnCancelStatus") || ev.target.closest("#btnFecharStatus")) {
            fechar(); return;
        }
        if (ev.target === modal) { fechar(); }      // clique no fundo
    });

    document.addEventListener("keydown", function (ev) {
        var modal = $("modalStatus");
        if (!modal || modal.style.display !== "flex") { return; }
        if (ev.key === "Escape") { fechar(); }
    });
})();
