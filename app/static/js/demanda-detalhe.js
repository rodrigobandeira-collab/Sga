/* =============================================================================
   SGA — Todas as solicitações: modal "Ver detalhes"
   -----------------------------------------------------------------------------
   O card mostra o pedido resumido; aqui abre a solicitação inteira — dados do
   paciente, do pedido e a tabela de exames com código, grupo, lateralidade,
   senha e situação de cada um.

   O conteúdo já vem no data-detalhe do botão (o pedido inteiro já foi lido para
   montar o card), então o modal abre sem ida ao servidor. O listener é delegado
   no documento porque o scroll infinito injeta cards novos o tempo todo.
============================================================================= */
(function () {
    "use strict";

    var modal = document.getElementById("modalDetalheExame");
    if (!modal) { return; }

    var corpo = modal.querySelector(".dtl-corpo");
    var sub = modal.querySelector(".dtl-sub");
    var titulo = modal.querySelector(".dtl-titulo");

    function esc(t) {
        return String(t === null || t === undefined ? "" : t)
            .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    function campo(rotulo, valor, mono) {
        return "<dt>" + esc(rotulo) + "</dt><dd" + (mono ? ' class="mono"' : "") + ">" +
               (valor ? esc(valor) : "—") + "</dd>";
    }

    function situacaoExame(ex) {
        return ex.naFila
            ? '<span class="sit sit--ok">' + esc(ex.etapa || "Na fila") + "</span>"
            : '<span class="sit sit--fora">Fora da fila</span>';
    }

    function linhaExame(ex) {
        var extras = [];
        if (ex.lateralidade) { extras.push(esc(ex.lateralidade)); }
        if (ex.realizado) { extras.push("realizado no MV"); }
        if (ex.senha) { extras.push("senha " + esc(ex.senha)); }
        return '<tr>' +
            '<td class="mono">' + esc(ex.codigo) + "</td>" +
            "<td><strong>" + esc(ex.nome) + "</strong>" +
            (extras.length ? '<div class="dtl-extras">' + extras.join(" · ") + "</div>" : "") +
            "</td>" +
            "<td>" + esc(ex.grupo || "—") + "</td>" +
            "<td>" + situacaoExame(ex) + "</td>" +
            "</tr>";
    }

    function abrir(dados) {
        titulo.textContent = dados.paciente || "Solicitação";
        sub.textContent = "Pedido " + (dados.pedido || "—") +
                          " · prontuário " + (dados.pacienteId || "—") +
                          " · " + (dados.tipo || "");

        var sit = dados.situacao || {};
        corpo.innerHTML =
            '<div class="dtl-sit"><span class="sit sit--' + esc(sit.classe || "fora") + '">' +
                esc(sit.texto || "") + "</span>" +
                (sit.detalhe ? '<span class="dtl-sit__nota">' + esc(sit.detalhe) + "</span>" : "") +
            "</div>" +
            '<dl class="dtl-campos">' +
                campo("Data do pedido", dados.data) +
                campo("Telefone", dados.telefone, true) +
                campo("Médico", dados.medico ?
                      dados.medico + (dados.medicoCod ? " (" + dados.medicoCod + ")" : "") : "") +
                campo("Convênio", dados.convenio ?
                      dados.convenio + (dados.convenioCod ? " (" + dados.convenioCod + ")" : "") : "") +
                campo("Atendimento", dados.atendimento, true) +
                campo("Etapa no SGC", dados.etapa) +
            "</dl>" +
            '<h4 class="dtl-rotulo">' + (dados.exames || []).length + " exame" +
                ((dados.exames || []).length === 1 ? "" : "s") + " no pedido</h4>" +
            '<table class="dtl-tabela"><thead><tr>' +
                "<th>Código</th><th>Exame</th><th>Grupo</th><th>Situação</th>" +
            "</tr></thead><tbody>" +
                (dados.exames || []).map(linhaExame).join("") +
            "</tbody></table>";

        modal.hidden = false;
        document.body.classList.add("modal-aberto");
        modal.querySelector(".dtl-fechar").focus();
    }

    function fechar() {
        modal.hidden = true;
        document.body.classList.remove("modal-aberto");
    }

    document.addEventListener("click", function (e) {
        var botao = e.target.closest(".js-detalhe");
        if (botao) {
            try {
                abrir(JSON.parse(botao.dataset.detalhe));
            } catch (err) {
                console.error("Detalhe do pedido inválido", err);
            }
            return;
        }
        // Clique no fundo escuro ou no X fecha; dentro da caixa, não.
        if (e.target === modal || e.target.closest(".dtl-fechar")) { fechar(); }
    });

    document.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && !modal.hidden) { fechar(); }
    });
}());
