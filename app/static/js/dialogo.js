/* =============================================================================
   SGC — Diálogo do sistema
   -----------------------------------------------------------------------------
   Uma caixa de confirmação e aviso com a cara do sistema, no lugar das nativas
   do navegador ("192.168.1.90:5051 diz…").

     await confirmar("Remover este anexo?")                       -> true/false
     await confirmar({ titulo, texto, alvo, ok, cancelar, perigo })
     avisar("Anexos salvos com sucesso.")

   window.alert é substituído aqui. São 218 chamadas espalhadas pelo sistema e
   nenhuma precisou ser tocada: alert() não devolve valor, então trocar a
   implementação é suficiente.

   window.confirm NÃO é substituído: ele devolve um booleano de forma síncrona,
   e nenhuma caixa desenhada em HTML consegue fazer isso. Os pontos que
   confirmam algo passaram a usar `await confirmar(...)`.
============================================================================= */
(function () {
    "use strict";

    var nativoAlert = window.alert.bind(window);
    var aberto = null;          // { fechar: fn } do diálogo em exibição

    function montar(op) {
        var fundo = document.createElement("div");
        fundo.className = "dlg-fundo";

        var caixa = document.createElement("div");
        caixa.className = "dlg";
        caixa.setAttribute("role", "dialog");
        caixa.setAttribute("aria-modal", "true");

        var titulo = document.createElement("h2");
        titulo.className = "dlg-titulo";
        titulo.textContent = op.titulo;
        caixa.appendChild(titulo);

        if (op.texto) {
            var texto = document.createElement("p");
            texto.className = "dlg-texto";
            texto.textContent = op.texto;
            caixa.appendChild(texto);
        }

        if (op.alvo) {
            var alvo = document.createElement("div");
            alvo.className = "dlg-alvo";
            alvo.textContent = op.alvo;
            caixa.appendChild(alvo);
        }

        var acoes = document.createElement("div");
        acoes.className = "dlg-acoes";

        var btnCancelar = null;
        if (op.tipo === "confirmar") {
            btnCancelar = document.createElement("button");
            btnCancelar.type = "button";
            btnCancelar.className = "dlg-btn";
            btnCancelar.textContent = op.cancelar || "Cancelar";
            acoes.appendChild(btnCancelar);
        }

        var btnOk = document.createElement("button");
        btnOk.type = "button";
        btnOk.className = "dlg-btn " + (op.perigo ? "dlg-btn--perigo" : "dlg-btn--ok");
        btnOk.textContent = op.ok || (op.tipo === "confirmar" ? "Confirmar" : "Entendi");
        acoes.appendChild(btnOk);

        caixa.appendChild(acoes);
        fundo.appendChild(caixa);
        return { fundo: fundo, caixa: caixa, btnOk: btnOk, btnCancelar: btnCancelar };
    }

    function abrir(op) {
        return new Promise(function (resolve) {
            // Um de cada vez. Se algo dispara dois avisos seguidos, o anterior
            // sai resolvido como cancelado em vez de ficar preso atrás.
            if (aberto) { aberto.fechar(false); }

            var el = montar(op);
            var focoAnterior = document.activeElement;

            function fechar(valor) {
                if (aberto !== api) { return; }
                aberto = null;
                document.removeEventListener("keydown", aoTeclar, true);
                el.fundo.remove();
                if (focoAnterior && focoAnterior.focus) {
                    try { focoAnterior.focus(); } catch (e) { /* elemento já saiu do DOM */ }
                }
                resolve(valor);
            }

            function aoTeclar(ev) {
                if (ev.key === "Escape") {
                    ev.preventDefault();
                    fechar(op.tipo !== "confirmar");   // Esc num aviso é "ok"
                } else if (ev.key === "Enter" && document.activeElement !== el.btnCancelar) {
                    ev.preventDefault();
                    fechar(true);
                } else if (ev.key === "Tab") {
                    // Prende o foco: sem isto o Tab passeia pela tela atrás.
                    var focaveis = el.caixa.querySelectorAll("button");
                    var primeiro = focaveis[0];
                    var ultimo = focaveis[focaveis.length - 1];
                    if (ev.shiftKey && document.activeElement === primeiro) {
                        ev.preventDefault(); ultimo.focus();
                    } else if (!ev.shiftKey && document.activeElement === ultimo) {
                        ev.preventDefault(); primeiro.focus();
                    }
                }
            }

            var api = { fechar: fechar };
            aberto = api;

            el.btnOk.addEventListener("click", function () { fechar(true); });
            if (el.btnCancelar) {
                el.btnCancelar.addEventListener("click", function () { fechar(false); });
            }
            // Clique fora fecha, mas nunca confirma.
            el.fundo.addEventListener("click", function (ev) {
                if (ev.target === el.fundo) { fechar(op.tipo !== "confirmar"); }
            });
            document.addEventListener("keydown", aoTeclar, true);

            document.body.appendChild(el.fundo);
            // O foco começa na saída segura: Cancelar quando há o que cancelar.
            (el.btnCancelar || el.btnOk).focus();
        });
    }

    /* Aceita string ("Remover?") ou objeto com os campos separados. */
    function normalizar(arg, padraoTitulo) {
        if (arg && typeof arg === "object") {
            var op = Object.assign({}, arg);
            if (!op.titulo) { op.titulo = op.texto || padraoTitulo; op.texto = op.titulo === op.texto ? "" : op.texto; }
            return op;
        }
        var msg = arg === undefined || arg === null ? "" : String(arg);
        // Mensagens do sistema costumam ser "Título. Detalhe": a primeira frase
        // vira título e o resto explicação, para a caixa não virar um parágrafo.
        var corte = msg.search(/[.?!]\s+\S/);
        if (corte > 0 && corte < 90) {
            return { titulo: msg.slice(0, corte + 1).trim(), texto: msg.slice(corte + 1).trim() };
        }
        return { titulo: msg || padraoTitulo, texto: "" };
    }

    window.confirmar = function (arg) {
        var op = normalizar(arg, "Confirmar esta ação?");
        op.tipo = "confirmar";
        if (op.perigo === undefined) {
            // Sem precisar marcar caso a caso: o que remove, exclui, desativa
            // ou desfaz ganha o botão vermelho.
            op.perigo = /\b(remover|excluir|apagar|desativar|desvincular|desfazer|cancelar a)/i
                .test(op.titulo + " " + (op.texto || ""));
        }
        if (!op.ok) { op.ok = op.perigo ? "Remover" : "Confirmar"; }
        return abrir(op);
    };

    window.avisar = function (arg) {
        var op = normalizar(arg, "Aviso");
        op.tipo = "aviso";
        return abrir(op);
    };

    /* Troca global do alert(). Antes do DOM existir não há onde desenhar, então
       nesse intervalo o nativo continua valendo. */
    window.alert = function (msg) {
        if (!document.body) { return nativoAlert(msg); }
        window.avisar(msg);
    };

    window.dialogoNativoAlert = nativoAlert;

    /* -------------------------------------------------------------------------
       Formulários: <form data-confirmar="Remover o procedimento X?">
       Um submit não pode esperar por uma promessa, então o envio é barrado,
       a caixa é aberta e o form segue sozinho se a resposta for sim. Evita
       espalhar onsubmit="return confirm(...)" pelos templates.
    ------------------------------------------------------------------------- */
    document.addEventListener("submit", function (ev) {
        var form = ev.target;
        if (!form || !form.dataset || !form.dataset.confirmar) { return; }
        if (form.dataset.confirmado === "1") {           // segunda passagem
            delete form.dataset.confirmado;
            return;
        }
        ev.preventDefault();
        window.confirmar({
            titulo: form.dataset.confirmar,
            texto: form.dataset.confirmarTexto || "",
            ok: form.dataset.confirmarOk || undefined
        }).then(function (sim) {
            if (!sim) { return; }
            form.dataset.confirmado = "1";
            if (typeof form.requestSubmit === "function") { form.requestSubmit(); }
            else { form.submit(); }
        });
    }, true);
})();
