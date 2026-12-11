/* =============================================================================
   SGI — Catálogo de exames
   -----------------------------------------------------------------------------
   Regra do produto (handoff_exames/README.md):
     - ABRIR o painel nunca cria regra. Clicar na linha só mostra os convênios.
     - Marcar a caixa cria a regra com TODOS os convênios e abre o painel para
       reduzir a lista. Desmarcar apaga as regras do exame.
     - Se a seleção ficar vazia, o exame volta a não exigir autorização: a
       coluna mostra "Escolher convênios" e a caixa desmarca sozinha.

   O handoff resolvia a espera do fetch com um setInterval de 40ms que só saía
   quando a lista chegasse — e travava para sempre num exame sem convênios
   cadastrados. Aqui a mesma sequência é um await.
============================================================================= */
/* -----------------------------------------------------------------------------
   Modo POR CONVÊNIO
   Marca ou desmarca um convênio em todos os exames do filtro atual — o mesmo
   conjunto que está na tela. No modo por exame seria abrir os 376 exames, um a
   um, para dizer a mesma coisa.
----------------------------------------------------------------------------- */
(function () {
    "use strict";

    var barra = document.getElementById("conv-massa");
    if (!barra) { return; }

    var resumo = document.getElementById("conv-massa-resumo");

    function caixas() { return document.querySelectorAll(".conv-exame"); }

    function atualizarResumo() {
        var todas = caixas();
        var marcadas = [].filter.call(todas, function (c) { return c.checked; }).length;
        resumo.textContent = marcadas + " de " + todas.length +
            " exames desta lista exigem autorização neste convênio";
    }

    async function emMassa(acao, botao) {
        var total = caixas().length;
        if (!total) { return; }

        var ok = await window.confirmar({
            titulo: (acao === "marcar" ? "Marcar" : "Desmarcar") + " este convênio em " +
                    total + " exame" + (total > 1 ? "s" : "") + "?",
            texto: "Vale para os exames que estão nesta lista, com os filtros atuais.",
            perigo: acao === "limpar",
            ok: acao === "marcar" ? "Marcar todos" : "Desmarcar todos"
        });
        if (!ok) { return; }

        botao.disabled = true;
        try {
            var res = await fetch(barra.dataset.url, {
                method: "POST",
                credentials: "same-origin",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ acao: acao, q: barra.dataset.q,
                                       tipo: barra.dataset.tipo,
                                       grupo: barra.dataset.grupo,
                                       marcados: !!barra.dataset.marcados })
            });
            var dados = await res.json().catch(function () { return {}; });
            if (!res.ok) { window.avisar(dados.error || "Não foi possível aplicar."); return; }

            [].forEach.call(caixas(), function (c) { c.checked = (acao === "marcar"); });
            atualizarResumo();
            window.avisar(dados.afetados + " exame" + (dados.afetados > 1 ? "s" : "") +
                          (acao === "marcar" ? " marcados." : " desmarcados."));
        } catch (err) {
            console.error("Erro na marcação em massa:", err);
            window.avisar("Erro de conexão ao aplicar a marcação.");
        } finally {
            botao.disabled = false;
        }
    }

    document.getElementById("conv-massa-marcar")
            .addEventListener("click", function () { emMassa("marcar", this); });
    document.getElementById("conv-massa-limpar")
            .addEventListener("click", function () { emMassa("limpar", this); });

    // Caixa individual: ajuste fino depois da marcação em massa.
    document.addEventListener("change", async function (ev) {
        var caixa = ev.target.closest(".conv-exame");
        if (!caixa) { return; }
        var linha = caixa.closest("[data-exame]");
        var url = barra.dataset.exameUrl.replace("/0/convenio", "/" + linha.dataset.exame + "/convenio");
        try {
            var res = await fetch(url, {
                method: "POST", credentials: "same-origin",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ marcar: caixa.checked })
            });
            var dados = await res.json().catch(function () { return {}; });
            if (!res.ok) {
                caixa.checked = !caixa.checked;          // desfaz na tela
                window.avisar(dados.error || "Não foi possível salvar.");
                return;
            }
            var lista = linha.querySelector(".conv-lista");
            if (lista) {
                lista.textContent = dados.convenios
                    ? dados.convenios + " convênio" + (dados.convenios > 1 ? "s" : "")
                    : "nenhum";
            }
            atualizarResumo();
        } catch (err) {
            caixa.checked = !caixa.checked;
            console.error("Erro ao salvar convênio do exame:", err);
            window.avisar("Erro de conexão ao salvar.");
        }
    });

    // Trocar de convênio recarrega a tela naquele contexto.
    var seletor = document.getElementById("conv-escolhido");
    if (seletor) {
        seletor.addEventListener("change", function () { this.form.submit(); });
    }

    atualizarResumo();
})();

(function () {
    "use strict";

    var raiz = document.getElementById("catalogo");
    if (!raiz) { return; }

    var painel = document.getElementById("conv-panel");
    var lista = document.getElementById("conv-lista");
    var elNome = document.getElementById("conv-nome");
    var elMeta = document.getElementById("conv-meta");
    var elConta = document.getElementById("conv-count");

    var atual = null;        // { id, row }
    var convenios = [];      // [{id, nome, pedidos, marcado}]
    var totalConvenios = parseInt(raiz.dataset.totalConvenios, 10) || 0;

    // O handoff fazia replace(/0$/, id), mas a URL é /exames/0/convenios e
    // termina em "convenios" — a troca nunca acontecia e todo fetch ia para o
    // exame 0, que não existe. O alvo é o segmento do id, não o fim da string.
    function url(id) {
        return raiz.dataset.conveniosUrl.replace("/0/convenios", "/" + id + "/convenios");
    }

    /* ---------------------------------------------------------------------
       Linha da tabela
    --------------------------------------------------------------------- */
    function pintarLinha(row) {
        var marcados = convenios.filter(function (c) { return c.marcado; });
        var alvo = row.querySelector(".abrir-convenios");
        if (!marcados.length) {
            alvo.className = "link-muted abrir-convenios";
            alvo.textContent = "Escolher convênios";
        } else {
            alvo.className = "btn btn--sm abrir-convenios";
            alvo.textContent =
                (totalConvenios && marcados.length === totalConvenios) ? "Todos os convênios"
                : (marcados.length === 1 ? marcados[0].nome : marcados.length + " convênios");
        }
        // A caixa acompanha a seleção: zero convênios = não exige autorização.
        row.querySelector(".exame-check").checked = marcados.length > 0;
    }

    /* ---------------------------------------------------------------------
       Painel
    --------------------------------------------------------------------- */
    function desenhar() {
        lista.innerHTML = "";
        if (!convenios.length) {
            lista.innerHTML = '<p class="conv-panel__vazio">Nenhum convênio ativo cadastrado.</p>';
        }
        convenios.forEach(function (c) {
            var item = document.createElement("label");
            item.className = "conv-item" + (c.marcado ? " is-on" : "");
            item.innerHTML = '<input type="checkbox"' + (c.marcado ? " checked" : "") + ">" +
                '<span class="conv-item__name"></span><span class="conv-item__n"></span>';
            item.querySelector(".conv-item__name").textContent = c.nome;
            item.querySelector(".conv-item__n").textContent = c.pedidos + " pedidos";
            item.querySelector("input").addEventListener("change", function (ev) {
                c.marcado = ev.target.checked;
                salvar();
            });
            lista.appendChild(item);
        });
        elConta.textContent = convenios.filter(function (c) { return c.marcado; }).length +
            " de " + convenios.length + " marcados";
        if (atual) { pintarLinha(atual.row); }
    }

    async function salvar() {
        if (!atual) { return; }
        var ids = convenios.filter(function (c) { return c.marcado; })
                           .map(function (c) { return c.id; });
        painel.classList.add("is-salvando");
        try {
            var res = await fetch(url(atual.id), {
                method: "POST",
                credentials: "same-origin",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ convenios: ids })
            });
            var dados = await res.json().catch(function () { return {}; });
            if (!res.ok) {
                window.avisar(dados.error || "Não foi possível salvar os convênios.");
                return;
            }
            convenios = dados.convenios || convenios;
            desenhar();
        } catch (err) {
            console.error("Erro ao salvar convênios:", err);
            window.avisar("Erro de conexão ao salvar os convênios.");
        } finally {
            painel.classList.remove("is-salvando");
        }
    }

    async function abrir(row) {
        atual = { id: row.dataset.exame, row: row };
        elNome.textContent = row.dataset.nome;
        elMeta.textContent = "cód. " + row.dataset.codigo + " · fat. " + row.dataset.tuss;
        painel.hidden = false;
        raiz.querySelectorAll(".exame-row").forEach(function (r) { r.classList.remove("is-open"); });
        row.classList.add("is-open");

        lista.innerHTML = '<p class="conv-panel__vazio">Carregando…</p>';
        try {
            var res = await fetch(url(atual.id), { credentials: "same-origin" });
            var dados = await res.json();
            convenios = dados.convenios || [];
            desenhar();
            var selAg = document.getElementById("conv-agenda");
            if (selAg) selAg.value = dados.agenda ? (dados.agenda.setor + "|" + dados.agenda.recurso) : "";
        } catch (err) {
            console.error("Erro ao carregar convênios:", err);
            lista.innerHTML = '<p class="conv-panel__vazio">Não foi possível carregar os convênios.</p>';
        }
    }

    function fechar() {
        painel.hidden = true;
        if (atual) { atual.row.classList.remove("is-open"); }
        atual = null;
    }

    /* ---------------------------------------------------------------------
       Eventos
    --------------------------------------------------------------------- */
    raiz.querySelectorAll(".exame-row").forEach(function (row) {
        row.addEventListener("click", function (ev) {
            if (ev.target.closest(".exame-check, .flx-switch")) { return; }   // têm handler próprio
            abrir(row);
        });

        row.querySelector(".exame-check").addEventListener("change", async function (ev) {
            var marcar = ev.target.checked;
            await abrir(row);                 // espera a lista chegar
            convenios.forEach(function (c) { c.marcado = marcar; });
            await salvar();
        });
    });

    // Vínculo de agenda de exames: carrega as opções e salva na mudança.
    var selAgenda = document.getElementById("conv-agenda");
    if (selAgenda) {
        fetch("/exames/agendas_mv", { credentials: "same-origin" })
            .then(function (r) { return r.json(); })
            .then(function (list) {
                (list || []).forEach(function (a) {
                    var o = document.createElement("option");
                    o.value = a.setor + "|" + a.recurso;
                    o.textContent = a.nome; o.dataset.nome = a.nome;
                    selAgenda.appendChild(o);
                });
            })
            .catch(function () {});
        selAgenda.addEventListener("change", function () {
            if (!atual) return;
            var body = {};
            if (this.value) {
                var p = this.value.split("|");
                var opt = this.options[this.selectedIndex];
                body = { setor: +p[0], recurso: +p[1], nome: opt.dataset.nome || opt.textContent };
            }
            fetch("/exames/" + atual.id + "/agenda", {
                method: "POST", credentials: "same-origin",
                headers: { "Content-Type": "application/json", "X-Requested-With": "fetch" },
                body: JSON.stringify(body)
            }).catch(function () {});
        });
    }

    document.getElementById("conv-todos").addEventListener("click", function () {
        convenios.forEach(function (c) { c.marcado = true; });
        salvar();
    });
    document.getElementById("conv-limpar").addEventListener("click", function () {
        convenios.forEach(function (c) { c.marcado = false; });
        salvar();
    });
    document.getElementById("conv-fechar").addEventListener("click", fechar);
    document.getElementById("conv-concluir").addEventListener("click", fechar);
    document.addEventListener("keydown", function (ev) {
        if (ev.key === "Escape" && !painel.hidden) { fechar(); }
    });
})();

/* -----------------------------------------------------------------------------
   Fluxo: liga/desliga exame e grupo de procedimento
   Desligado não entra na fila (nem autorização, nem agendar direto). A chave do
   exame vale para todos os códigos do exame unificado; a do grupo, para o grupo
   inteiro, inclusive o que o MV trouxer depois — por isso recarrega a tela.
----------------------------------------------------------------------------- */
(function () {
    "use strict";

    async function postar(url, corpo) {
        var res = await fetch(url, {
            method: "POST", credentials: "same-origin",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(corpo)
        });
        var dados = await res.json().catch(function () { return {}; });
        if (!res.ok) { throw new Error(dados.error || "Não foi possível salvar."); }
        return dados;
    }

    document.addEventListener("change", async function (ev) {
        var chave = ev.target.closest(".fluxo-exame");
        if (!chave) { return; }
        var linha = chave.closest("[data-exame]");
        var ativo = chave.checked;
        chave.disabled = true;
        try {
            var dados = await postar("/exames/catalogo/" + linha.dataset.exame + "/fluxo", { ativo: ativo });
            (dados.exames || [linha.dataset.exame]).forEach(function (id) {
                document.querySelectorAll('.exame-row[data-exame="' + id + '"]').forEach(function (r) {
                    r.classList.toggle("is-fora", !ativo);
                    var c = r.querySelector(".fluxo-exame");
                    if (c) { c.checked = ativo; }
                });
            });
            var n = (dados.exames || []).length;
            window.avisar((ativo ? "Voltou para o fluxo" : "Saiu do fluxo") +
                          (n > 1 ? " (" + n + " códigos do MV)." : "."));
        } catch (err) {
            chave.checked = !ativo;
            window.avisar(err.message || "Erro de conexão.");
        } finally {
            chave.disabled = false;
        }
    });

    // Em massa: os exames da lista (filtros atuais) ou os de um grupo.
    async function examesEmMassa(corpo, ativo, rotulo, botao) {
        var ok = await window.confirmar({
            titulo: (ativo ? "Habilitar " : "Desabilitar ") + rotulo + "?",
            texto: ativo ? "Voltam para o fluxo com as regras de convênio que já tinham."
                         : "Saem da fila: nem autorização, nem agendar direto. As regras por convênio ficam guardadas.",
            perigo: !ativo, ok: ativo ? "Habilitar" : "Desabilitar"
        });
        if (!ok) { return; }
        botao.disabled = true;
        try {
            corpo.ativo = ativo;
            var massa = document.getElementById("flx-massa");
            await postar(massa ? massa.dataset.url : "/exames/catalogo/fluxo/massa", corpo);
            location.reload();
        } catch (err) {
            botao.disabled = false;
            window.avisar(err.message || "Erro de conexão.");
        }
    }

    var barra = document.getElementById("flx-massa");
    if (barra) {
        barra.addEventListener("click", function (ev) {
            var b = ev.target.closest(".flx-massa__btn");
            if (!b) { return; }
            var n = +barra.dataset.total;
            examesEmMassa({ q: barra.dataset.q, tipo: barra.dataset.tipo, grupo: barra.dataset.grupo,
                            fluxo: barra.dataset.fluxo, marcados: !!barra.dataset.marcados },
                          b.dataset.ativo === "1",
                          n + " exame" + (n !== 1 ? "s" : "") + " desta lista", b);
        });
    }

    var grupos = document.getElementById("grp-fluxo");
    if (!grupos) { return; }
    grupos.addEventListener("click", async function (ev) {
        var b = ev.target.closest(".grp-exames, .grp-todos");
        if (!b) { return; }
        var ativo = b.dataset.ativo === "1";
        if (b.classList.contains("grp-exames")) {
            var g = b.closest("[data-grupo]").dataset.grupo;
            examesEmMassa({ grupo: g }, ativo, "todos os exames do grupo " + g, b);
            return;
        }
        var ok = await window.confirmar({
            titulo: (ativo ? "Habilitar" : "Desabilitar") + " todos os grupos de procedimento?",
            texto: ativo ? "Todos os grupos voltam para o fluxo. Exames desligados um a um continuam desligados."
                         : "Nenhum pedido de exame entra mais na fila até um grupo ser religado.",
            perigo: !ativo, ok: ativo ? "Habilitar todos" : "Desabilitar todos"
        });
        if (!ok) { return; }
        b.disabled = true;
        try {
            await postar(grupos.dataset.url, { todos: true, ativo: ativo });
            location.reload();
        } catch (err) {
            b.disabled = false;
            window.avisar(err.message || "Erro de conexão.");
        }
    });
    grupos.addEventListener("change", async function (ev) {
        var chave = ev.target.closest(".fluxo-grupo");
        if (!chave) { return; }
        var item = chave.closest("[data-grupo]");
        var ativo = chave.checked;
        if (!ativo) {
            var ok = await window.confirmar({
                titulo: "Tirar o grupo " + item.dataset.grupo + " do fluxo?",
                texto: "Nenhum pedido de exame deste grupo entra mais na fila, nem para " +
                       "autorização nem para agendar. As regras por convênio ficam guardadas.",
                perigo: true, ok: "Tirar do fluxo"
            });
            if (!ok) { chave.checked = true; return; }
        }
        chave.disabled = true;
        try {
            await postar(grupos.dataset.url, { grupo: item.dataset.grupo, ativo: ativo });
            location.reload();
        } catch (err) {
            chave.checked = !ativo;
            chave.disabled = false;
            window.avisar(err.message || "Erro de conexão.");
        }
    });
})();
