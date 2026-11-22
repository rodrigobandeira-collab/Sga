/* =============================================================================
   SGC — Envio único
   -----------------------------------------------------------------------------
   Com o MV lento, o clique demora a responder e a pessoa clica de novo: cada
   clique virava um orçamento, um crédito, um agendamento no MV. Aqui o
   navegador segura a repetição, em TODA tela (entra pelo app/__init__.py):

     - formulário POST: depois do primeiro envio, os botões ficam travados e
       novos envios do mesmo formulário são ignorados até a página trocar;
     - fetch / XMLHttpRequest que gravam (POST, PUT, PATCH, DELETE): uma
       chamada idêntica (mesma URL e mesmo corpo) a outra ainda em andamento
       não sai — o primeiro envio é quem responde à tela.

   A garantia de verdade está no servidor (app/utils/envio_unico.py); isto é
   o que evita a pessoa ficar clicando num botão que parece não ter feito nada.
============================================================================= */
(function () {
    "use strict";
    if (window.__envioUnico) { return; }
    window.__envioUnico = true;

    var GRAVA = /^(POST|PUT|PATCH|DELETE)$/i;
    var LIBERA_MS = 60000;       // rede caiu: devolve o botão depois de 1 min

    /* ------------------------------------------------------------ formulários */
    function botoes(form) {
        var lista = Array.prototype.slice.call(
            form.querySelectorAll('button:not([type]), button[type="submit"], input[type="submit"]'));
        if (form.id) {
            lista = lista.concat(Array.prototype.slice.call(document.querySelectorAll(
                'button[form="' + form.id + '"], input[type="submit"][form="' + form.id + '"]')));
        }
        return lista;
    }

    function liberar(form) {
        delete form.dataset.enviando;
        form.removeAttribute("aria-busy");
        botoes(form).forEach(function (b) {
            if (b.dataset.envioTravado) { b.disabled = false; delete b.dataset.envioTravado; }
        });
    }

    // Em window, na fase de bolha: roda DEPOIS dos outros ouvintes de submit
    // (confirmação, validação). Se algum deles barrou o envio, não trava nada.
    window.addEventListener("submit", function (ev) {
        var form = ev.target;
        if (!form || form.tagName !== "FORM") { return; }
        if (ev.defaultPrevented) { return; }
        var metodo = (ev.submitter && ev.submitter.getAttribute("formmethod")) || form.method || "get";
        if (!GRAVA.test(metodo)) { return; }
        if (form.hasAttribute("data-envio-livre")) { return; }

        if (form.dataset.enviando === "1") {        // segundo clique
            ev.preventDefault();
            return;
        }
        form.dataset.enviando = "1";
        form.setAttribute("aria-busy", "true");
        // Depois do envio montar os dados: travar o botão agora tiraria do
        // envio o name/value dele (ex.: acao=pdf).
        setTimeout(function () {
            botoes(form).forEach(function (b) {
                if (!b.disabled) { b.disabled = true; b.dataset.envioTravado = "1"; }
            });
        }, 0);
        // Abre em outra aba: esta página não troca, então devolve logo.
        var alvo = (ev.submitter && ev.submitter.getAttribute("formtarget")) || form.target;
        setTimeout(function () { liberar(form); },
                   alvo && alvo !== "_self" ? 3000 : LIBERA_MS);
    });

    // Voltar pelo histórico (bfcache) traz a página com os botões travados.
    window.addEventListener("pageshow", function () {
        Array.prototype.forEach.call(document.querySelectorAll('form[data-enviando="1"]'), liberar);
    });

    /* --------------------------------------------------------- chamadas AJAX */
    var emAndamento = {};

    function assinaturaCorpo(corpo) {
        if (corpo == null) { return ""; }
        if (typeof corpo === "string") { return corpo; }
        if (typeof URLSearchParams !== "undefined" && corpo instanceof URLSearchParams) {
            return corpo.toString();
        }
        if (typeof FormData !== "undefined" && corpo instanceof FormData) {
            var partes = [];
            corpo.forEach(function (v, k) {
                partes.push(k + "=" + (typeof v === "string" ? v
                    : "[arquivo " + (v.name || "") + " " + (v.size || 0) + "]"));
            });
            return partes.join("&");
        }
        if (typeof Blob !== "undefined" && corpo instanceof Blob) { return "[blob " + corpo.size + "]"; }
        return null;                       // corpo que não dá para comparar
    }

    function chave(metodo, url, corpo) {
        var assinatura = assinaturaCorpo(corpo);
        if (assinatura === null) { return null; }
        var absoluta;
        try { absoluta = new URL(url, location.href).href; } catch (e) { absoluta = String(url); }
        return metodo.toUpperCase() + " " + absoluta + "\n" + assinatura;
    }

    if (window.fetch) {
        var fetchOriginal = window.fetch.bind(window);
        window.fetch = function (entrada, init) {
            var metodo = (init && init.method) || (entrada && entrada.method) || "GET";
            if (!GRAVA.test(metodo)) { return fetchOriginal(entrada, init); }
            var url = typeof entrada === "string" ? entrada : (entrada && entrada.url) || String(entrada);
            var k = chave(metodo, url, init && init.body);
            if (k === null) { return fetchOriginal(entrada, init); }
            if (emAndamento[k]) {
                // Repetição de uma chamada que ainda não voltou: não envia. A
                // promessa fica pendente — quem atualiza a tela é o primeiro
                // envio; responder aqui também duplicaria o efeito na tela.
                console.warn("[envio-unico] chamada repetida ignorada:", metodo, url);
                return new Promise(function () {});
            }
            emAndamento[k] = true;
            var p = fetchOriginal(entrada, init);
            p.then(function () { delete emAndamento[k]; },
                   function () { delete emAndamento[k]; });
            return p;
        };
    }

    if (window.XMLHttpRequest) {
        var abrir = XMLHttpRequest.prototype.open;
        var enviar = XMLHttpRequest.prototype.send;
        XMLHttpRequest.prototype.open = function (metodo, url) {
            this.__envio = { metodo: String(metodo || "GET"), url: url };
            return abrir.apply(this, arguments);
        };
        XMLHttpRequest.prototype.send = function (corpo) {
            var info = this.__envio;
            if (info && GRAVA.test(info.metodo)) {
                var k = chave(info.metodo, info.url, corpo);
                if (k !== null) {
                    if (emAndamento[k]) {
                        console.warn("[envio-unico] chamada repetida ignorada:", info.metodo, info.url);
                        return;
                    }
                    emAndamento[k] = true;
                    this.addEventListener("loadend", function () { delete emAndamento[k]; });
                }
            }
            return enviar.apply(this, arguments);
        };
    }
})();
