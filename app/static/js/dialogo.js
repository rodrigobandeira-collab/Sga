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
        caixa.setAttribute("role", op.tipo === "confirmar" ? "alertdialog" : "dialog");
        caixa.setAttribute("aria-modal", "true");

        // Cabeçalho: ícone do tom + pergunta e consequência ao lado.
        var cab = document.createElement("div");
        cab.className = "dlg-cab";
        var icone = document.createElement("span");
        icone.className = "dlg-icone dlg-icone--" + (op.perigo ? "perigo" : "info");
        icone.setAttribute("aria-hidden", "true");
        icone.textContent = op.perigo ? "!" : "i";
        cab.appendChild(icone);
        var textos = document.createElement("div");
        textos.className = "dlg-textos";
        cab.appendChild(textos);
        caixa.appendChild(cab);

        var titulo = document.createElement("h2");
        titulo.className = "dlg-titulo";
        titulo.id = "dlg-titulo-" + Date.now();
        titulo.textContent = op.titulo;
        textos.appendChild(titulo);
        caixa.setAttribute("aria-labelledby", titulo.id);

        if (op.texto) {
            var texto = document.createElement("p");
            texto.className = "dlg-texto";
            texto.textContent = op.texto;
            textos.appendChild(texto);
        }

        if (op.alvo) {
            var alvo = document.createElement("div");
            alvo.className = "dlg-alvo";
            alvo.textContent = op.alvo;
            caixa.appendChild(alvo);
        }

        // perguntar(): a caixa de texto no lugar do window.prompt do navegador.
        var campo = null;
        if (op.tipo === "perguntar") {
            campo = document.createElement("textarea");
            campo.className = "dlg-campo";
            campo.rows = op.linhas || 3;
            campo.placeholder = op.placeholder || "";
            campo.value = op.valor || "";
            campo.setAttribute("aria-label", op.titulo || "Resposta");
            caixa.appendChild(campo);
        }

        var acoes = document.createElement("div");
        acoes.className = "dlg-acoes";

        var btnCancelar = null;
        if (op.tipo === "confirmar" || op.tipo === "perguntar") {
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
        return { fundo: fundo, caixa: caixa, btnOk: btnOk, btnCancelar: btnCancelar, campo: campo };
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
                // perguntar(): OK devolve o texto; qualquer saída sem OK, null.
                if (op.tipo === "perguntar") { resolve(valor ? el.campo.value : null); return; }
                resolve(valor);
            }

            function aoTeclar(ev) {
                if (ev.key === "Escape") {
                    ev.preventDefault();
                    fechar(op.tipo !== "confirmar" && op.tipo !== "perguntar");   // Esc num aviso é "ok"
                } else if (ev.key === "Enter" && document.activeElement === el.campo && !(ev.ctrlKey || ev.metaKey)) {
                    return;                         // Enter no texto é quebra de linha
                } else if (ev.key === "Enter" && document.activeElement !== el.btnCancelar) {
                    ev.preventDefault();
                    fechar(true);
                } else if (ev.key === "Tab") {
                    // Prende o foco: sem isto o Tab passeia pela tela atrás.
                    var focaveis = el.caixa.querySelectorAll("textarea, button");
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
                if (ev.target === el.fundo) { fechar(op.tipo !== "confirmar" && op.tipo !== "perguntar"); }
            });
            document.addEventListener("keydown", aoTeclar, true);

            document.body.appendChild(el.fundo);
            // O foco começa na saída segura: Cancelar quando há o que cancelar.
            (el.campo || el.btnCancelar || el.btnOk).focus();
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

    /* Formulário com data-confirmar="pergunta": pergunta na caixa do sistema
       antes de enviar (no lugar do onsubmit="return confirm(...)"). */
    document.addEventListener("submit", function (ev) {
        var f = ev.target;
        if (!f || !f.dataset || !f.dataset.confirmar || f.dataset.confirmado === "1") { return; }
        ev.preventDefault();
        window.confirmar({ titulo: f.dataset.confirmar, perigo: /cancelar|excluir|remover/i.test(f.dataset.confirmar),
                           ok: f.dataset.confirmarOk || "Confirmar" })
            .then(function (ok) {
                if (!ok) { return; }
                f.dataset.confirmado = "1";
                if (f.requestSubmit) { f.requestSubmit(); } else { f.submit(); }
                f.dataset.confirmado = "";
            });
    }, true);

    /* Pergunta com resposta em texto — no lugar do window.prompt.
       Devolve Promise<string|null>: o texto no OK, null ao cancelar. */
    window.perguntar = function (arg) {
        var op = normalizar(arg, "Informe");
        op.tipo = "perguntar";
        if (!op.ok) { op.ok = "Confirmar"; }
        if (!op.cancelar) { op.cancelar = "Voltar"; }
        return abrir(op);
    };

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
        if (!op.cancelar) { op.cancelar = "Voltar"; }
        return abrir(op);
    };

    /* ---------------------------------------------------------------------
       Avisos no canto (notificações)
       Não travam a tela: aparecem empilhados no canto superior direito e somem
       sozinhos — menos os de erro, que ficam até a pessoa fechar, para ninguém
       perder um erro. O tom sai do próprio texto, então as 218 chamadas de
       alert() espalhadas pelo sistema ganham a cor certa sem ser tocadas.
    --------------------------------------------------------------------- */
    var MAX_AVISOS = 4;
    var CHAVE_PENDENTES = "sgc_avisos_pendentes";
    var ICONES = { ok: "✓", info: "i", atencao: "!", erro: "×" };

    function tomDoTexto(t) {
        t = String(t || "");
        if (/^\s*(❌|⛔|🚫)/.test(t) || /\b(erro|falha|falhou|não foi possível|nao foi possivel|inválid|invalid|negad|sem permiss|expirou|não encontrad)/i.test(t)) { return "erro"; }
        if (/^\s*(⚠|❗)/.test(t) || /\b(selecione|informe|preencha|obrigat|escolha|digite|marque|atenção|atencao)/i.test(t)) { return "atencao"; }
        if (/^\s*(✅|✔|🎉)/.test(t) || /\b(sucesso|salv[oa]|registrad|atualizad|enviad|removid|exclu[ií]d|criad|gerad|cancelad|conclu[ií]d|cadastrad|vinculad|desativad|copiad|pag[oa]\b)/i.test(t)) { return "ok"; }
        return "info";
    }

    function semEmoji(t) {
        return String(t || "").replace(/^[\s\u2600-\u27BF\uD83C-\uDBFF\uDC00-\uDFFF\uFE0F]+/, "").trim();
    }

    function pilha() {
        var p = document.getElementById("ntf-pilha");
        if (!p) {
            p = document.createElement("div");
            p.id = "ntf-pilha";
            p.className = "ntf-pilha";
            p.setAttribute("aria-live", "polite");
            p.setAttribute("aria-relevant", "additions");
            document.body.appendChild(p);
        }
        return p;
    }

    // Aviso disparado logo antes de um location.reload() sumiria com a página:
    // fica guardado por alguns segundos e reaparece no carregamento seguinte.
    function guardarPendente(op) {
        try {
            var l = JSON.parse(sessionStorage.getItem(CHAVE_PENDENTES) || "[]");
            l.push({ tom: op.tom, titulo: op.titulo, texto: op.texto, em: Date.now(), id: op.id });
            sessionStorage.setItem(CHAVE_PENDENTES, JSON.stringify(l.slice(-MAX_AVISOS)));
        } catch (e) { /* sessionStorage bloqueado: só não sobrevive ao reload */ }
    }
    function esquecerPendente(id) {
        try {
            var l = JSON.parse(sessionStorage.getItem(CHAVE_PENDENTES) || "[]").filter(function (x) { return x.id !== id; });
            sessionStorage.setItem(CHAVE_PENDENTES, JSON.stringify(l));
        } catch (e) { /* idem */ }
    }

    window.notificar = function (arg) {
        var op = normalizar(arg, "Aviso");
        var bruto = (op.titulo || "") + " " + (op.texto || "");
        op.tom = op.tom || tomDoTexto(bruto);
        op.titulo = semEmoji(op.titulo);
        op.texto = semEmoji(op.texto);
        // "Erro: <detalhe técnico>" vira título humano + detalhe embaixo.
        var m = /^(erro|falha)[^:]*:\s*(.+)$/i.exec(op.titulo);
        if (m && !op.texto) { op.titulo = "Não foi possível concluir"; op.texto = m[2]; }
        if (!op.titulo) { op.titulo = op.tom === "erro" ? "Não foi possível concluir" : "Aviso"; }
        op.id = op.id || ("n" + Date.now() + Math.random().toString(16).slice(2, 6));
        var fica = op.tom === "erro" || op.fixo;
        var duracao = op.duracao || (6000 + Math.min(4000, (op.texto || "").length * 40));

        var caixa = document.createElement("div");
        caixa.className = "ntf ntf--" + op.tom;
        caixa.setAttribute("role", op.tom === "erro" ? "alert" : "status");

        var icone = document.createElement("span");
        icone.className = "ntf-icone";
        icone.setAttribute("aria-hidden", "true");
        icone.textContent = ICONES[op.tom];
        caixa.appendChild(icone);

        var corpo = document.createElement("div");
        corpo.className = "ntf-corpo";
        var t = document.createElement("strong");
        t.className = "ntf-titulo";
        t.textContent = op.titulo;
        corpo.appendChild(t);
        if (op.texto) {
            var x = document.createElement("span");
            x.className = "ntf-texto";
            x.textContent = op.texto;
            corpo.appendChild(x);
        }
        if (op.acao && op.acao.rotulo) {
            var b = document.createElement("button");
            b.type = "button";
            b.className = "ntf-acao";
            b.textContent = op.acao.rotulo;
            b.addEventListener("click", function () { try { op.acao.fn && op.acao.fn(); } finally { sair(); } });
            corpo.appendChild(b);
        }
        caixa.appendChild(corpo);

        var fechar = document.createElement("button");
        fechar.type = "button";
        fechar.className = "ntf-fechar";
        fechar.setAttribute("aria-label", "Fechar aviso");
        fechar.textContent = "×";
        caixa.appendChild(fechar);

        var barra = null;
        if (!fica) {
            barra = document.createElement("span");
            barra.className = "ntf-barra";
            barra.style.animationDuration = duracao + "ms";
            caixa.appendChild(barra);
        }

        var timer = null, restante = duracao, inicio = 0;
        function sair() {
            clearTimeout(timer);
            esquecerPendente(op.id);
            caixa.classList.add("is-saindo");
            setTimeout(function () { caixa.remove(); }, 180);
        }
        function contar() { if (fica) { return; } inicio = Date.now(); timer = setTimeout(sair, restante); }
        // Passar o mouse segura o aviso na tela.
        caixa.addEventListener("mouseenter", function () {
            if (fica) { return; }
            clearTimeout(timer); restante -= Date.now() - inicio;
            if (barra) { barra.style.animationPlayState = "paused"; }
        });
        caixa.addEventListener("mouseleave", function () {
            if (fica) { return; }
            if (barra) { barra.style.animationPlayState = "running"; }
            contar();
        });
        fechar.addEventListener("click", sair);

        var p = pilha();
        p.insertBefore(caixa, p.firstChild);
        while (p.children.length > MAX_AVISOS) { p.lastChild.remove(); }
        if (!op.restaurado) { guardarPendente(op); }
        // Sai da lista de pendentes depois de visto um tempo: um reload bem
        // depois não deve ressuscitar um aviso antigo.
        setTimeout(function () { esquecerPendente(op.id); }, 2500);
        contar();
        return { fechar: sair };
    };

    /* avisar() continua existindo (e alert() cai nele), agora como aviso no
       canto. Devolve uma promessa resolvida, como antes, para quem encadear. */
    window.avisar = function (arg) {
        window.notificar(arg);
        return Promise.resolve(true);
    };

    function mostrarPendentesEFlash() {
        try {
            var l = JSON.parse(sessionStorage.getItem(CHAVE_PENDENTES) || "[]");
            sessionStorage.removeItem(CHAVE_PENDENTES);
            l.filter(function (x) { return Date.now() - x.em < 10000; }).reverse().forEach(function (x) {
                window.notificar({ tom: x.tom, titulo: x.titulo, texto: x.texto, restaurado: true });
            });
        } catch (e) { /* sem sessionStorage */ }
        // Mensagens do servidor (flash) entregues pela casca da página.
        var el = document.getElementById("flash-msgs");
        if (!el) { return; }
        var TOM = { error: "erro", danger: "erro", erro: "erro", warning: "atencao", atencao: "atencao", success: "ok", ok: "ok", info: "info" };
        try {
            JSON.parse(el.textContent || "[]").forEach(function (f) {
                var op = normalizar(f[1], "Aviso");
                op.tom = TOM[f[0]] || undefined;
                op.restaurado = true;
                window.notificar(op);
            });
        } catch (e) { /* JSON inválido: ignora */ }
    }
    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", mostrarPendentesEFlash);
    } else {
        mostrarPendentesEFlash();
    }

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
