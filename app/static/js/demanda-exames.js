/* =============================================================================
   SGA — Todas as solicitações: convênios de cada exame
   -----------------------------------------------------------------------------
   Clicar na linha abre, logo abaixo dela, os convênios que pediram aquele exame
   no período — com quanto cada um pediu e se aquele par (exame, convênio) já é
   trazido. É a informação que decide o que marcar no catálogo.

   Carregado sob demanda: são até 500 linhas na tela, e buscar os convênios de
   todas no carregamento seriam 500 consultas para ler três.
============================================================================= */
(function () {
    "use strict";

    var raiz = document.getElementById("demanda");
    if (!raiz) { return; }

    function url(tipo, codigo) {
        return raiz.dataset.url
                   .replace("TIPO", encodeURIComponent(tipo))
                   .replace("CODIGO", encodeURIComponent(codigo)) +
               "?de=" + encodeURIComponent(raiz.dataset.de) +
               "&ate=" + encodeURIComponent(raiz.dataset.ate);
    }

    function escapar(t) {
        return String(t === null || t === undefined ? "" : t)
            .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    }

    async function alternar(linha) {
        var painel = linha.nextElementSibling;
        if (!painel || !painel.classList.contains("dem-convenios")) { return; }

        if (!painel.hidden) {                      // já aberto: fecha
            painel.hidden = true;
            linha.classList.remove("is-aberta");
            return;
        }

        linha.classList.add("is-aberta");
        painel.hidden = false;
        if (painel.dataset.carregado) { return; }  // já buscou uma vez

        painel.innerHTML = '<div class="dem-convenios__vazio">Carregando…</div>';
        try {
            var res = await fetch(url(linha.dataset.tipo, linha.dataset.codigo),
                                  { credentials: "same-origin" });
            var dados = await res.json();
            var lista = dados.convenios || [];
            if (!lista.length) {
                painel.innerHTML = '<div class="dem-convenios__vazio">Nenhum convênio no período.</div>';
                return;
            }
            var maior = lista[0].qtd || 1;
            painel.innerHTML =
                '<div class="dem-convenios__titulo">Convênios que pediram este exame no período</div>' +
                lista.map(function (c) {
                    var pct = Math.max(2, Math.round(c.qtd / maior * 100));
                    return '<div class="dem-conv">' +
                        '<span class="dem-conv__nome">' + escapar(c.nome) + "</span>" +
                        '<span class="dem-conv__barra"><span style="width:' + pct + '%"></span></span>' +
                        '<span class="dem-conv__qtd">' + c.qtd + "</span>" +
                        (c.trazido
                            ? '<span class="dem-conv__tag dem-conv__tag--ok">já trazido</span>'
                            : '<span class="dem-conv__tag">fora da fila</span>') +
                        "</div>";
                }).join("");
            painel.dataset.carregado = "1";
        } catch (err) {
            console.error("Erro ao carregar convênios:", err);
            painel.innerHTML = '<div class="dem-convenios__vazio">Não foi possível carregar os convênios.</div>';
        }
    }

    raiz.addEventListener("click", function (ev) {
        var linha = ev.target.closest(".dem-linha");
        if (linha) { alternar(linha); }
    });
    raiz.addEventListener("keydown", function (ev) {
        if (ev.key !== "Enter" && ev.key !== " ") { return; }
        var linha = ev.target.closest(".dem-linha");
        if (linha) { ev.preventDefault(); alternar(linha); }
    });
})();
