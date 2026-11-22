/* =============================================================================
   SGA — "Todas as solicitações": ver todos os exames de um pedido
   -----------------------------------------------------------------------------
   A tabela densa corta a lista de exames de um pedido de cinco itens numa linha
   só — e é justamente aí, na linha estreita, que a pergunta "quais exames esse
   atendimento pediu?" aparece. O botão na coluna Atendimento abre este modal
   com o pedido inteiro: dados da solicitação e um exame por linha, com código,
   grupo, lateralidade, situação e senha.

   Os dados vêm prontos do servidor em data-detalhe (exames._detalhe_pedido),
   não de uma nova requisição: a linha já sabe tudo o que o modal mostra, e uma
   ida ao servidor por clique só atrasaria a abertura.

   Delegado no document porque o scroll infinito acrescenta linhas depois.
============================================================================= */
(function () {
    "use strict";

    function $(id) { return document.getElementById(id); }

    function texto(v) { return (v === null || v === undefined || v === "") ? "—" : String(v); }

    function campo(dl, rotulo, valor, mono) {
        var dt = document.createElement("dt");
        dt.textContent = rotulo;
        var dd = document.createElement("dd");
        dd.textContent = texto(valor);
        if (mono) { dd.className = "mono"; }
        dl.appendChild(dt);
        dl.appendChild(dd);
    }

    function fechar() {
        var modal = $("dtlModal");
        if (!modal) { return; }
        modal.hidden = true;
        document.body.classList.remove("modal-aberto");
    }

    function abrir(botao) {
        var modal = $("dtlModal");
        if (!modal) { return; }

        var d;
        try {
            d = JSON.parse(botao.dataset.detalhe || "{}");
        } catch (err) {
            console.error("Detalhe inválido na linha:", err);
            return;
        }

        $("dtl-titulo").textContent = texto(d.paciente);
        $("dtl-sub").textContent = "pedido " + texto(d.pedido) + " · pront. " + texto(d.pacienteId) +
                                   " · atendimento " + texto(d.atendimento);

        var sit = $("dtl-sit");
        sit.innerHTML = "";
        if (d.situacao) {
            var tag = document.createElement("span");
            tag.className = "sit sit--" + d.situacao.classe;
            tag.textContent = d.situacao.texto;
            var nota = document.createElement("span");
            nota.className = "dtl-sit__nota";
            nota.textContent = d.situacao.detalhe || "";
            sit.appendChild(tag);
            sit.appendChild(nota);
        }

        var dl = $("dtl-campos");
        dl.innerHTML = "";
        campo(dl, "Solicitado em", d.data);
        campo(dl, "Tipo", d.tipo);
        campo(dl, "Médico", d.medico ? (d.medico + (d.medicoCod ? " (" + d.medicoCod + ")" : "")) : null);
        campo(dl, "Convênio", d.convenio ? (d.convenio + (d.convenioCod ? " (" + d.convenioCod + ")" : "")) : null);
        campo(dl, "Atendimento", d.atendimento, true);
        campo(dl, "Telefone", d.telefone, true);
        if (d.etapa) { campo(dl, "Etapa no SGA", d.etapa); }

        var corpo = $("dtl-exames");
        corpo.innerHTML = "";
        (d.exames || []).forEach(function (ex) {
            var tr = document.createElement("tr");

            var tdCod = document.createElement("td");
            tdCod.className = "mono";
            tdCod.textContent = texto(ex.codigo);

            var tdNome = document.createElement("td");
            tdNome.textContent = texto(ex.nome) + (ex.lateralidade ? " (" + ex.lateralidade + ")" : "");
            var extras = [];
            if (ex.grupo) { extras.push(ex.grupo); }
            if (ex.senha) { extras.push("senha " + ex.senha); }
            if (ex.realizado) { extras.push("realizado"); }
            if (extras.length) {
                var sub = document.createElement("div");
                sub.className = "dtl-extras";
                sub.textContent = extras.join(" · ");
                tdNome.appendChild(sub);
            }

            var tdSit = document.createElement("td");
            var marca = document.createElement("span");
            marca.className = "sit sit--" + (ex.naFila ? "ok" : "fora");
            marca.textContent = ex.naFila ? (ex.etapa || "Na fila") : "Fora da fila";
            tdSit.appendChild(marca);

            tr.appendChild(tdCod);
            tr.appendChild(tdNome);
            tr.appendChild(tdSit);
            corpo.appendChild(tr);
        });

        $("dtl-contagem").textContent = (d.exames || []).length === 1
            ? "1 exame" : (d.exames || []).length + " exames";

        modal.hidden = false;
        document.body.classList.add("modal-aberto");
        $("dtl-fechar").focus();
    }

    document.addEventListener("click", function (ev) {
        var botao = ev.target.closest(".js-detalhe");
        if (botao) { ev.preventDefault(); abrir(botao); return; }

        var modal = $("dtlModal");
        if (!modal || modal.hidden) { return; }
        // Fecha no ✕ e no fundo; um clique dentro da caixa não fecha.
        if (ev.target.closest("#dtl-fechar") || ev.target === modal) { fechar(); }
    });

    document.addEventListener("keydown", function (ev) {
        var modal = $("dtlModal");
        if (modal && !modal.hidden && ev.key === "Escape") { fechar(); }
    });
})();
