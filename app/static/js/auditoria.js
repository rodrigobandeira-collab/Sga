/* =============================================================================
   SGC — Histórico de auditoria
   -----------------------------------------------------------------------------
   O modal inteiro é montado no servidor (autorizacao/_modal_auditoria.html) e
   inserido em #modal-auditoria. Os filtros repostam a mesma rota e trocam só
   esse fragmento — a busca e as etiquetas de tipo não precisam de estado no
   navegador, e a linha do tempo continua sendo o que o servidor diz que é.

   Este arquivo estava VAZIO: a implementação anterior era um <script> dentro de
   templates/modal_auditoria.html, que ficava duplicado em toda tela que
   incluísse o modal.
============================================================================= */
(function () {
    "use strict";

    var URL_BASE = "/auditoria/";
    var atual = "";        // solicitação aberta no momento

    function caixa() { return document.getElementById("modal-auditoria"); }

    /* Estado de erro dentro da mesma moldura, com o botão de fechar — senão o
       usuário fica com um fundo escuro do qual não sai. */
    function mensagem(titulo, texto) {
        return '<div class="modal-content modal-content--audit">' +
               '<header class="aud__head"><div class="aud__head-main">' +
               '<h2 class="aud__title">Histórico de auditoria</h2></div>' +
               '<button type="button" class="aud__fechar" data-aud-fechar ' +
               'title="Fechar" aria-label="Fechar">&times;</button></header>' +
               '<div class="aud__list"><div class="aud__empty">' +
               '<div class="aud__empty-titulo">' + titulo + '</div>' +
               '<p class="aud__empty-texto">' + texto + '</p></div></div>' +
               '<footer class="aud__foot"><span class="aud__nota"></span>' +
               '<button type="button" class="aud__btn" data-aud-fechar>Fechar</button>' +
               '</footer></div>';
    }

    function fechar() {
        var m = caixa();
        if (!m) { return; }
        m.style.display = "none";
        m.innerHTML = "";
        atual = "";
    }
    window.fecharModalAuditoria = fechar;

    async function carregar(url) {
        var m = caixa();
        if (!m) { return; }
        try {
            var res = await fetch(url, { headers: { "X-Requested-With": "XMLHttpRequest" } });
            var html = await res.text();

            // Sessão expirada devolve a PÁGINA DE LOGIN com status 200, depois
            // do redirect que o fetch segue sozinho. Sem esta checagem o modal
            // recebia a tela de login inteira e não mostrava nada de auditoria
            // — e nenhum erro aparecia no servidor.
            if (!res.ok || /\/login/.test(res.url) || html.indexOf('aud__') === -1) {
                m.innerHTML = mensagem(
                    /\/login/.test(res.url) ? "Sua sessão expirou"
                                           : "Não foi possível carregar o histórico",
                    /\/login/.test(res.url) ? "Entre novamente para ver o histórico da guia."
                                           : "Tente de novo em instantes.");
                return;
            }

            // A resposta é o fragmento inteiro do modal, moldura inclusive.
            m.innerHTML = html;
            var busca = m.querySelector(".aud__busca");
            if (busca) {
                // Devolve o cursor ao fim do texto: sem isto, cada tecla
                // digitada recarregava e jogava o cursor para o começo.
                busca.focus();
                busca.setSelectionRange(busca.value.length, busca.value.length);
            }
        } catch (err) {
            console.error("Erro ao carregar auditoria:", err);
            m.innerHTML = mensagem("Não foi possível carregar o histórico",
                                   "Verifique a conexão e tente de novo.");
        }
    }

    window.abrirModalAuditoria = function (solicitacaoId) {
        var m = caixa();
        if (!m) {
            console.error("Modal '#modal-auditoria' não está na página.");
            return;
        }
        atual = solicitacaoId || "";
        m.style.display = "flex";
        m.innerHTML = mensagem("Carregando…", "");
        carregar(URL_BASE + encodeURIComponent(atual) + "/modal");
    };

    /* Delegação: o conteúdo é substituído a cada filtro, e listeners presos aos
       elementos morreriam junto. */
    document.addEventListener("click", function (ev) {
        var m = caixa();
        if (!m || m.style.display === "none") { return; }

        if (ev.target.closest("[data-aud-fechar]")) { fechar(); return; }
        if (ev.target === m) { fechar(); return; }          // clique no fundo

        var chip = ev.target.closest(".aud__chip");
        if (chip && m.contains(chip)) {
            ev.preventDefault();
            var form = chip.closest("[data-aud-filtros]");
            var q = form.querySelector(".aud__busca").value.trim();
            carregar(form.getAttribute("action") +
                     "?tipo=" + encodeURIComponent(chip.value) +
                     (q ? "&q=" + encodeURIComponent(q) : ""));
        }
    });

    document.addEventListener("keydown", function (ev) {
        var m = caixa();
        if (!m || m.style.display === "none") { return; }
        if (ev.key === "Escape") { fechar(); }
    });

    /* Busca: espera a digitação parar. Sem o atraso, cada letra seria uma ida
       ao servidor e um redesenho da lista inteira. */
    var timer;
    document.addEventListener("input", function (ev) {
        var m = caixa();
        if (!m || !ev.target.classList.contains("aud__busca") || !m.contains(ev.target)) { return; }
        var form = ev.target.closest("[data-aud-filtros]");
        var ativo = form.querySelector(".aud__chip.is-active");
        var tipo = ativo ? ativo.value : "todos";
        var q = ev.target.value.trim();
        clearTimeout(timer);
        timer = setTimeout(function () {
            carregar(form.getAttribute("action") +
                     "?tipo=" + encodeURIComponent(tipo) +
                     (q ? "&q=" + encodeURIComponent(q) : ""));
        }, 300);
    });

    /* Enter no campo de busca não deve recarregar a página. */
    document.addEventListener("submit", function (ev) {
        if (ev.target.matches("[data-aud-filtros]")) { ev.preventDefault(); }
    });
})();
