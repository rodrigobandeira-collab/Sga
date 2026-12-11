/* =============================================================================
   SGI — Fila de exames: mover o pedido de etapa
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
    var atual = null;      // { item, linha, exames }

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

        var exames = [];
        try {
            exames = JSON.parse(botao.dataset.exames || "[]");
        } catch (err) {
            exames = [];
        }
        var outros = [];
        try {
            outros = JSON.parse(botao.dataset.outros || "[]");
        } catch (err) {
            outros = [];
        }
        atual = { item: botao.dataset.item, linha: botao.closest(".card, .dense__row"),
                  exames: exames, outros: outros };
        desenharExames(exames, outros);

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

    /* Pedido com mais de um exame: cada exame tem a sua caixa, todas marcadas.
       Desmarcar um deixa ele na etapa atual — um exame autorizado e outro
       negado, um agendado e outro não — e o card se divide. */
    function caixaExame(lista, ex, rotuloExtra) {
        var rotulo = document.createElement("label");
        rotulo.className = "mst-exame";
        var caixa = document.createElement("input");
        caixa.type = "checkbox";
        caixa.checked = true;
        caixa.value = ex.SolicitacaoExameID;
        var nome = document.createElement("span");
        nome.textContent = ex.NomeExame + (ex.Lateralidade ? " (" + ex.Lateralidade + ")" : "")
                           + (rotuloExtra ? " — " + rotuloExtra : "");
        rotulo.appendChild(caixa);
        rotulo.appendChild(nome);
        lista.appendChild(rotulo);
    }

    /* Além dos exames do pedido, os do MESMO paciente em outros pedidos nesta
       etapa (duas prescrições, avulsos): vêm marcados, para autorizar tudo do
       paciente de uma vez. */
    function desenharExames(exames, outros) {
        var bloco = $("mst-exames");
        var lista = $("mst-exames-lista");
        var notaEl = $("mst-nota");
        if (!bloco || !lista) { return; }
        outros = outros || [];
        var varios = exames.length + outros.length > 1;
        bloco.hidden = !varios;
        lista.innerHTML = "";
        if (outros.length) {
            var t = document.createElement("span");
            t.className = "mst-rotulo";
            t.textContent = "Deste pedido";
            lista.appendChild(t);
        }
        exames.forEach(function (ex) { caixaExame(lista, ex); });
        if (outros.length) {
            var t2 = document.createElement("span");
            t2.className = "mst-rotulo mst-rotulo--espaco";
            t2.textContent = "Outros pedidos do paciente nesta etapa";
            lista.appendChild(t2);
            outros.forEach(function (ex) { caixaExame(lista, ex, "pedido " + ex.PedidoID); });
        }
        if (notaEl) {
            notaEl.textContent = varios
                ? "Os exames desmarcados continuam nesta etapa, num card separado."
                : "O pedido inteiro muda de etapa, com todos os exames dele.";
        }
    }

    function examesMarcados() {
        var lista = $("mst-exames-lista");
        if (!lista) { return []; }
        return Array.prototype.map.call(
            lista.querySelectorAll("input[type=checkbox]:checked"),
            function (c) { return parseInt(c.value, 10); });
    }

    async function confirmar() {
        var select = $("selectStatus");
        if (!atual || !select) { return; }

        var destino = select.options[select.selectedIndex];
        var ids = examesMarcados();
        var total = (atual.exames || []).length + (atual.outros || []).length;
        var idsOutros = (atual.outros || []).map(function (o) { return o.SolicitacaoExameID; });
        var levouOutros = ids.some(function (i) { return idsOutros.indexOf(i) !== -1; });
        if (total > 1 && !ids.length) {
            window.avisar("Marque ao menos um exame para enviar.");
            return;
        }
        var parcial = total > 1 && ids.length < total;
        var botao = $("btnConfirmStatus");
        botao.disabled = true;
        try {
            var res = await fetch(URL_STATUS, {
                method: "POST",
                credentials: "same-origin",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ id: atual.item, status_id: select.value,
                                       ids: total > 1 ? ids : [] })
            });
            var dados = await res.json().catch(function () { return {}; });
            if (!res.ok) {
                window.avisar(dados.error || "Não foi possível mover o pedido.");
                return;
            }
            var nomeDestino = destino ? destino.textContent : "a próxima etapa";
            // Parte do pedido ficou: recarrega para o card mostrar só o que
            // continua nesta etapa.
            // Exames de outros pedidos também mudaram: os cards deles saem da aba.
            if (parcial || levouOutros) {
                fechar();
                window.avisar(ids.length + (ids.length === 1 ? " exame enviado" : " exames enviados")
                              + " para " + nomeDestino + ".");
                setTimeout(function () { window.location.reload(); }, 400);
                return;
            }
            // Sai da aba atual: continuar na tela seria mostrar um pedido que já
            // não pertence a esta etapa.
            if (atual.linha) { atual.linha.remove(); }
            fechar();
            window.avisar("Pedido enviado para " + nomeDestino + ".");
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
