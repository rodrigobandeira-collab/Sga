/* =============================================================================
   SGC — Modal de anexos
   -----------------------------------------------------------------------------
   Envio por arraste, lista com metadados e painel de visualização ao lado.

   Contrato preservado (as telas chamam estes nomes):
     abrirModalAnexos(solicitacaoID, pacienteID, [pacienteNome])
     fecharModalAnexos() · removerAnexo(id) · baixarAnexo(id)
     visualizarAnexoIDs(nomeArquivo) · abrirAnexoIDs(nomeArquivo)

   O terceiro argumento de abrirModalAnexos é opcional: as telas que ainda
   passam dois continuam funcionando, só sem o nome do paciente no subtítulo.
============================================================================= */
(function () {
    "use strict";

    var estado = { solicitacaoID: "", pacienteID: "", anexos: [], abertoFile: "" };

    function $(id) { return document.getElementById(id); }

    /* ---------------------------------------------------------------------
       Formatação
    --------------------------------------------------------------------- */
    function formatarTamanho(bytes) {
        if (bytes === null || bytes === undefined) { return "tamanho indisponível"; }
        if (bytes < 1024) { return bytes + " B"; }
        var kb = bytes / 1024;
        if (kb < 1024) { return Math.round(kb) + " KB"; }
        var mb = kb / 1024;
        // Vírgula decimal: o resto do sistema é pt-BR.
        return mb.toFixed(1).replace(".", ",") + " MB";
    }

    // Só as extensões com cor própria; o resto cai no cinza neutro.
    var CORES = { PDF: "pdf", JPG: "img", JPEG: "img", PNG: "png", GIF: "img",
                  BMP: "img", TIF: "img", TIFF: "img", DOC: "doc", DOCX: "doc",
                  XLS: "xls", XLSX: "xls", CSV: "xls", ZIP: "zip", TXT: "txt" };

    function classeExtensao(ext) {
        return "anx-ext anx-ext--" + (CORES[(ext || "").toUpperCase()] || "neutro");
    }

    /* ---------------------------------------------------------------------
       Abrir / fechar
    --------------------------------------------------------------------- */
    window.abrirModalAnexos = function (solicitacaoID, pacienteID, pacienteNome) {
        var modal = $("modal-anexos");
        if (!modal) { console.error("Modal de anexos não está na página."); return; }

        estado.solicitacaoID = solicitacaoID || "";
        estado.pacienteID = pacienteID || "";
        estado.abertoFile = "";
        $("solicitacao-id").value = estado.solicitacaoID;
        $("paciente-id").value = estado.pacienteID;

        var partes = [];
        if (pacienteNome) { partes.push('<span class="anx-sub-nome">' + escapar(pacienteNome) + "</span>"); }
        if (solicitacaoID) { partes.push('guia <span class="anx-sub-guia">' + escapar(solicitacaoID) + "</span>"); }
        $("anx-sub").innerHTML = partes.join(" · ");

        limparEnvio();
        repousoVisualizacao();
        modal.style.display = "flex";
        listarAnexos();
        carregarObrigatorios();
    };

    window.fecharModalAnexos = function () {
        var modal = $("modal-anexos");
        if (modal) { modal.style.display = "none"; }
        $("lista-anexos").innerHTML = "";
        estado.anexos = [];
        estado.abertoFile = "";
        limparEnvio();
        repousoVisualizacao();
    };

    /* ---------------------------------------------------------------------
       Lista
    --------------------------------------------------------------------- */
    function escapar(t) {
        return String(t === null || t === undefined ? "" : t)
            .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
    }

    function aviso(texto) {
        return '<li class="anx-aviso">' + escapar(texto) + "</li>";
    }

    // Documentos obrigatórios da solicitação (pelo convênio). Mostra o que
    // falta e um botão que já anexa com o tipo certo.
    async function carregarObrigatorios() {
        var box = $("anx-obrigatorios");
        if (!box || !estado.solicitacaoID) { return; }
        try {
            var res = await fetch("/anexos_obrigatorios/" + encodeURIComponent(estado.solicitacaoID));
            var itens = await res.json();
            if (!itens || !itens.length) { box.hidden = true; box.innerHTML = ""; return; }
            var linhas = itens.map(function (t) {
                var badge = t.falta
                    ? '<span class="anx-obrig-badge anx-obrig-badge--falta">Pendente</span>'
                    : '<span class="anx-obrig-badge anx-obrig-badge--ok">Anexado</span>';
                var acao = t.falta
                    ? '<button type="button" class="anx-obrig-anexar" data-tipo="' + t.id + '">Anexar</button>'
                    : "";
                return '<div class="anx-obrig-item"><span class="anx-obrig-nome">' + badge +
                       escapar(t.nome) + "</span>" + acao + "</div>";
            }).join("");
            var pendentes = itens.filter(function (t) { return t.falta; }).length;
            var selo = pendentes
                ? ' <span class="anx-obrig-cont">' + pendentes + " pendente" + (pendentes > 1 ? "s" : "") + "</span>"
                : ' <span class="anx-obrig-cont anx-obrig-cont--ok">completo</span>';
            box.innerHTML = '<div class="anx-obrig-tit">Documentos obrigatórios' + selo + "</div>" +
                            '<div class="anx-obrig-lista">' + linhas + "</div>";
            box.classList.toggle("anx-obrig--ok", pendentes === 0);
            box.hidden = false;
        } catch (e) { box.hidden = true; }
    }

    // Anexar direto com um tipo fixo (botão "Anexar" dos obrigatórios).
    function anexarComTipo(tipoId) {
        var input = $("anx-arquivo-tipo");
        if (!input) { return; }
        input.value = "";
        input.onchange = function () {
            if (input.files && input.files.length) {
                var arqs = Array.prototype.slice.call(input.files);
                enviar(arqs, arqs.map(function () { return String(tipoId); }));
            }
        };
        input.click();
    }

    async function listarAnexos() {
        var lista = $("lista-anexos");
        if (!lista || !estado.solicitacaoID) { return; }
        lista.innerHTML = aviso("Carregando…");

        try {
            var res = await fetch("/listar_anexos/" + encodeURIComponent(estado.solicitacaoID));
            var anexos = await res.json();
            estado.anexos = Array.isArray(anexos) ? anexos : [];

            atualizarContadores();

            if (!estado.anexos.length) {
                lista.innerHTML = aviso("Nenhum anexo enviado");
                return;
            }

            lista.innerHTML = estado.anexos.map(function (a) {
                var arquivo = a.Arquivo || "";
                var rotulo = (a.AnexoNome || "").trim() || arquivo;
                // Meta em uma linha só: tamanho · data · quem enviou. As partes
                // que o banco não tem simplesmente não aparecem.
                var meta = [a.TipoAnexoNome, formatarTamanho(a.TamanhoBytes), a.DataFmt, a.AutorNome]
                    .filter(Boolean).join(" · ");
                return '' +
                '<li class="anx-item' + (a.Existe === false ? " anx-item--ausente" : "") + '"' +
                '    data-id="' + escapar(a.AnexoSolicitacaoID) + '"' +
                '    data-file="' + escapar(arquivo) + '"' +
                '    tabindex="0" role="button" aria-label="Abrir ' + escapar(rotulo) + '">' +
                '  <span class="' + classeExtensao(a.Extensao) + '">' + escapar(a.Extensao || "?") + "</span>" +
                '  <span class="anx-item-txt">' +
                '    <span class="anx-item-nome" title="' + escapar(rotulo) + '">' + escapar(rotulo) + "</span>" +
                '    <span class="anx-item-meta">' + escapar(meta) +
                       (a.Existe === false ? ' <em class="anx-ausente">arquivo não encontrado</em>' : "") +
                "    </span>" +
                "  </span>" +
                '  <span class="anx-item-acoes">' +
                '    <button type="button" class="anx-acao" data-acao="baixar" title="Baixar" aria-label="Baixar">&#8595;</button>' +
                '    <button type="button" class="anx-acao anx-acao--remover" data-acao="remover" title="Remover" aria-label="Remover">&times;</button>' +
                "  </span>" +
                "</li>";
            }).join("");
        } catch (err) {
            console.error("Erro ao listar anexos:", err);
            lista.innerHTML = aviso("Não foi possível carregar os anexos");
        }
    }

    function atualizarContadores() {
        var n = estado.anexos.length;
        var badge = $("anx-contador");
        badge.textContent = n;
        badge.hidden = n === 0;
        // Contador do botão no card que abriu o modal.
        var noCard = document.getElementById("contador-anexos-" + estado.solicitacaoID);
        if (noCard) { noCard.textContent = n; }
    }

    /* Um só listener para a lista inteira: os itens são recriados a cada
       atualização, e listener por botão vazaria a cada recarga. */
    document.addEventListener("click", function (ev) {
        var btnObrig = ev.target.closest(".anx-obrig-anexar");
        if (btnObrig) { anexarComTipo(btnObrig.dataset.tipo); return; }
        var acao = ev.target.closest(".anx-acao");
        if (acao) {
            ev.stopPropagation();
            var li = acao.closest(".anx-item");
            if (acao.dataset.acao === "baixar") { window.baixarAnexo(li.dataset.id); }
            else { window.removerAnexo(li.dataset.id); }
            return;
        }
        var item = ev.target.closest("#lista-anexos .anx-item");
        if (item) { window.visualizarAnexoIDs(item.dataset.file); }
    });

    document.addEventListener("keydown", function (ev) {
        if (ev.key !== "Enter" && ev.key !== " ") { return; }
        var item = ev.target.closest && ev.target.closest("#lista-anexos .anx-item");
        if (item) { ev.preventDefault(); window.visualizarAnexoIDs(item.dataset.file); }
    });

    /* ---------------------------------------------------------------------
       Visualização
    --------------------------------------------------------------------- */
    function urlDoArquivo(nomeArquivo) {
        return "/anexos/ver_anexo?" + new URLSearchParams({
            paciente_id: String(estado.pacienteID).trim(),
            solicitacao_id: String(estado.solicitacaoID).trim(),
            nome: String(nomeArquivo || "").trim()
        }).toString();
    }

    function repousoVisualizacao() {
        $("anx-visu-nome").textContent = "Visualização";
        $("anx-visu-acoes").hidden = true;
        $("anx-visu-area").innerHTML =
            '<p class="anx-visu-dica">Selecione um arquivo para visualizar</p>';
        document.querySelectorAll("#lista-anexos .anx-item")
            .forEach(function (li) { li.classList.remove("is-aberto"); });
    }

    var IMAGENS = ["jpg", "jpeg", "png", "gif", "bmp", "webp", "tif", "tiff"];

    window.visualizarAnexoIDs = function (nomeArquivo) {
        if (!nomeArquivo) { return; }
        estado.abertoFile = nomeArquivo;

        document.querySelectorAll("#lista-anexos .anx-item").forEach(function (li) {
            li.classList.toggle("is-aberto", li.dataset.file === nomeArquivo);
        });

        var anexo = estado.anexos.find(function (a) { return a.Arquivo === nomeArquivo; }) || {};
        $("anx-visu-nome").textContent = (anexo.AnexoNome || "").trim() || nomeArquivo;
        $("anx-visu-acoes").hidden = false;

        var area = $("anx-visu-area");
        if (anexo.Existe === false) {
            area.innerHTML = '<div class="anx-visu-msg">' +
                "<p>O arquivo não está no servidor de anexos.</p>" +
                "<p class=\"anx-visu-msg-dica\">O registro existe, mas o arquivo não foi encontrado.</p></div>";
            return;
        }

        var url = urlDoArquivo(nomeArquivo);
        var ext = (String(nomeArquivo).split(".").pop() || "").toLowerCase();
        area.innerHTML = '<p class="anx-visu-dica">Carregando…</p>';

        if (ext === "pdf") {
            var iframe = document.createElement("iframe");
            iframe.src = url + "#view=fitH";
            iframe.referrerPolicy = "no-referrer";
            iframe.title = "Pré-visualização de " + nomeArquivo;
            area.innerHTML = "";
            area.appendChild(iframe);
        } else if (IMAGENS.indexOf(ext) >= 0) {
            var img = document.createElement("img");
            img.src = url;
            img.alt = "Pré-visualização de " + nomeArquivo;
            img.referrerPolicy = "no-referrer";
            img.onerror = function () {
                area.innerHTML = '<div class="anx-visu-msg"><p>Não foi possível carregar a imagem.</p></div>';
            };
            area.innerHTML = "";
            area.appendChild(img);
        } else {
            // Word, Excel e afins não têm visualizador no navegador: em vez de
            // um quadro vazio, o painel diz o que dá para fazer com o arquivo.
            area.innerHTML = '<div class="anx-visu-msg">' +
                "<p>Este tipo de arquivo não pode ser exibido aqui.</p>" +
                '<p class="anx-visu-msg-dica">Use “Abrir em nova aba” ou “Baixar”.</p></div>';
        }
    };

    window.abrirAnexoIDs = function (nomeArquivo) {
        window.open(urlDoArquivo(nomeArquivo), "_blank", "noopener,noreferrer");
    };

    window.baixarAnexo = function (id) {
        var link = document.createElement("a");
        link.href = "/baixar_anexo/" + encodeURIComponent(id);
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        document.body.appendChild(link);
        link.click();
        link.remove();
    };

    window.removerAnexo = async function (id) {
        var anexo = estado.anexos.find(function (a) { return a.AnexoSolicitacaoID === id; }) || {};
        var nome = (anexo.AnexoNome || "").trim() || anexo.Arquivo || "";
        var ok = await window.confirmar({
            titulo: "Remover este anexo?",
            texto: "Ele sai da guia e vai para a lixeira do compartilhamento.",
            alvo: nome, perigo: true, ok: "Remover"
        });
        if (!ok) { return; }

        try {
            var res = await fetch("/remover_anexo/" + encodeURIComponent(id), { method: "DELETE" });
            var dados = await res.json().catch(function () { return {}; });
            if (!res.ok || dados.status === "erro") {
                window.avisar(dados.mensagem || "Não foi possível remover o anexo.");
                return;
            }
            if (anexo.Arquivo && anexo.Arquivo === estado.abertoFile) { repousoVisualizacao(); }
            await listarAnexos();
            carregarObrigatorios();
        } catch (err) {
            console.error("Erro ao remover anexo:", err);
            window.avisar("Erro de conexão ao remover o anexo.");
        }
    };

    /* ---------------------------------------------------------------------
       Envio
    --------------------------------------------------------------------- */
    function limparEnvio() {
        var envio = $("anx-envio");
        if (envio) { envio.hidden = true; envio.textContent = ""; envio.innerHTML = ""; }
        var input = $("anx-arquivos");
        if (input) { input.value = ""; }
    }

    // Tipos de anexo (carregados uma vez). Cada arquivo escolhe o seu antes de
    // enviar — é o "campo por anexo".
    async function carregarTipos() {
        if (estado.tipos) { return estado.tipos; }
        try {
            var res = await fetch("/tipos_anexo_ativos");
            estado.tipos = await res.json();
        } catch (e) { estado.tipos = []; }
        return estado.tipos;
    }

    // Monta a área de preparo: um <select> de tipo por arquivo + botão Enviar.
    function opcoesTipo(tipos) {
        return '<option value="">Sem tipo</option>' + tipos.map(function (t) {
            return '<option value="' + t.id + '">' + escapar(t.nome) +
                   (t.obrigatorio ? " (obrigatório)" : "") + "</option>";
        }).join("") + '<option value="__outro__">Outro (digitar nome)…</option>';
    }

    // Prepara o envio: um tipo por arquivo e, para PDF com mais de uma página,
    // a opção de SEPARAR (um tipo por página) ANTES de anexar.
    async function preparar(arquivos) {
        if (!arquivos || !arquivos.length) { return; }
        var lista = Array.prototype.slice.call(arquivos);
        var tipos = await carregarTipos();
        var opcoes = opcoesTipo(tipos);
        var envio = $("anx-envio");
        envio.hidden = false;
        envio.className = "anx-envio";

        estado.stage = { lista: lista, split: lista.map(function () { return null; }), opcoes: opcoes };

        var html = '<div class="anx-stage">';
        lista.forEach(function (arq, i) {
            var ehPdf = /\.pdf$/i.test(arq.name);
            html += '<div class="anx-stage-item" data-i="' + i + '">' +
                        '<div class="anx-stage-linha">' +
                          '<span class="anx-stage-nome" title="' + escapar(arq.name) + '">' + escapar(arq.name) + "</span>" +
                          '<select class="anx-tipo" data-i="' + i + '">' + opcoes + "</select>" +
                          '<input type="text" class="anx-tipo-outro" data-i="' + i + '" placeholder="Nome do documento" hidden>' +
                          (ehPdf ? '<button type="button" class="anx-sep-btn is-checando" data-i="' + i + '" disabled>Verificando páginas…</button>' : "") +
                        "</div>" +
                        '<div class="anx-sep-grid" data-i="' + i + '" hidden></div>' +
                    "</div>";
        });
        html += '<p class="anx-stage-erro" hidden></p>' +
                '<div class="anx-stage-acoes">' +
                    '<button type="button" class="anx-btn anx-stage-cancelar">Cancelar</button>' +
                    '<button type="button" class="anx-btn anx-btn--ok anx-stage-enviar">Anexar</button>' +
                "</div></div>";
        envio.innerHTML = html;

        /* Conta as páginas de cada PDF e libera "Separar" quando há mais de uma.

           O botão nasce VISÍVEL, como "Verificando páginas…" desabilitado, em
           vez de escondido. Escondido, um PDF grande levava alguns segundos
           para a contagem voltar e, nesse tempo, a tela não dava sinal de que
           separar era possível — quem estava anexando concluía que a opção não
           existia e seguia em frente. */
        lista.forEach(function (arq, i) {
            if (!/\.pdf$/i.test(arq.name)) { return; }
            var btn = envio.querySelector('.anx-sep-btn[data-i="' + i + '"]');
            var fd = new FormData(); fd.append("arquivo", arq);
            // Teto de 25 s: sem ele, um PDF que o servidor não consegue ler a
            // tempo deixava o botão em "Verificando páginas…" para sempre.
            var ctrl = window.AbortController ? new AbortController() : null;
            var teto = ctrl ? setTimeout(function () { ctrl.abort(); }, 25000) : null;
            fetch("/pdf_info", { method: "POST", body: fd, signal: ctrl ? ctrl.signal : undefined })
                .then(function (r) { clearTimeout(teto); return r.json(); })
                .then(function (info) {
                    if (!btn) { return; }
                    btn.classList.remove("is-checando");
                    if (info && info.ok && info.paginas > 1) {
                        btn.disabled = false;
                        btn.hidden = false;
                        btn.dataset.paginas = info.paginas;
                        btn.textContent = "Separar páginas (" + info.paginas + ")";
                    } else {
                        // Uma página só, ou PDF ilegível: não há o que separar.
                        btn.hidden = true;
                    }
                })
                .catch(function () { if (btn) { btn.hidden = true; } });
        });

        // Interações do preparo: ligadas UMA vez ao container (innerHTML troca,
        // mas o listener no container permanece).
        if (!envio._stageChange) {
            envio._stageChange = true;
            envio.addEventListener("change", function (ev) {
                var pgSel = ev.target.closest(".anx-pg-tipo");
                if (pgSel) {
                    var pgCampo = pgSel.parentNode.querySelector(".anx-pg-outro");
                    if (pgCampo) {
                        pgCampo.hidden = pgSel.value !== "__outro__";
                        if (!pgCampo.hidden) { pgCampo.focus(); }
                    }
                    return;
                }
                var sel = ev.target.closest(".anx-tipo");
                if (!sel) { return; }
                var campo = envio.querySelector('.anx-tipo-outro[data-i="' + sel.dataset.i + '"]');
                if (campo) {
                    campo.hidden = sel.value !== "__outro__";
                    if (!campo.hidden) { campo.focus(); }
                }
            });
        }
        if (!envio._stageBound) {
            envio._stageBound = true;
            envio.addEventListener("click", function (ev) {
                var sep = ev.target.closest(".anx-sep-btn");
                if (sep) { alternarSeparar(sep); return; }
                if (ev.target.closest(".anx-stage-cancelar")) { limparEnvio(); return; }
                if (ev.target.closest(".anx-stage-enviar")) { enviarStage(); return; }
            });
        }
    }

    function alternarSeparar(btn) {
        var envio = $("anx-envio");
        var i = btn.dataset.i;
        var grid = envio.querySelector('.anx-sep-grid[data-i="' + i + '"]');
        var tipoSel = envio.querySelector('.anx-tipo[data-i="' + i + '"]');
        if (!grid.hidden) {
            grid.hidden = true; grid.innerHTML = ""; tipoSel.hidden = false;
            estado.stage.split[i] = null; btn.classList.remove("is-ativo");
            return;
        }
        var n = parseInt(btn.dataset.paginas, 10) || 0;
        var linhas = "";
        for (var pg = 1; pg <= n; pg++) {
            linhas += '<div class="anx-pg"><span class="anx-pg-rot">Página ' + pg + "</span>" +
                      '<select class="anx-pg-tipo" data-pg="' + (pg - 1) + '">' + estado.stage.opcoes + "</select>" +
                      // "Outro (digitar nome)" precisa de onde digitar — antes
                      // a opção existia na página mas o campo, não.
                      '<input type="text" class="anx-tipo-outro anx-pg-outro" data-pg="' + (pg - 1) +
                      '" placeholder="Nome do documento" maxlength="150" hidden></div>';
        }
        grid.innerHTML = '<div class="anx-sep-dica">Informe o documento de cada página. ' +
                         "Páginas do mesmo tipo viram um anexo só.</div>" + linhas;
        grid.hidden = false; tipoSel.hidden = true;
        estado.stage.split[i] = { paginas: n }; btn.classList.add("is-ativo");
    }

    function erroStage(msg) {
        var el = $("anx-envio").querySelector(".anx-stage-erro");
        if (el) { el.textContent = msg; el.hidden = !msg; }
    }

    async function enviarStage() {
        var envio = $("anx-envio");
        var lista = estado.stage.lista, split = estado.stage.split;
        erroStage("");

        // valida: toda página de um PDF separado precisa de tipo
        for (var i = 0; i < lista.length; i++) {
            if (split[i]) {
                var sels = envio.querySelectorAll('.anx-sep-grid[data-i="' + i + '"] .anx-pg-tipo');
                var faltou = Array.prototype.some.call(sels, function (x) { return !x.value; });
                if (faltou) { erroStage('Informe o documento de cada página de "' + lista[i].name + '".'); return; }
                var semNome = Array.prototype.some.call(sels, function (x) {
                    var c = x.parentNode.querySelector(".anx-pg-outro");
                    return x.value === "__outro__" && !(c && c.value.trim());
                });
                if (semNome) { erroStage('Digite o nome do documento nas páginas marcadas como "Outro" de "' + lista[i].name + '".'); return; }
            }
        }

        var inteiros = [], tiposInteiros = [], nomesInteiros = [];
        for (var k = 0; k < lista.length; k++) {
            if (split[k]) { continue; }
            var sel = envio.querySelector('.anx-tipo[data-i="' + k + '"]');
            var val = (sel && sel.value) || "";
            var nome = lista[k].name;
            if (val === "__outro__") {
                var campo = envio.querySelector('.anx-tipo-outro[data-i="' + k + '"]');
                var digitado = (campo && campo.value.trim()) || "";
                if (!digitado) { erroStage('Digite o nome do documento de "' + lista[k].name + '".'); return; }
                nome = digitado; val = "";   // sem tipo; o nome é o digitado
            }
            inteiros.push(lista[k]); tiposInteiros.push(val); nomesInteiros.push(nome);
        }

        var btn2 = envio.querySelector(".anx-stage-enviar");
        if (btn2) { btn2.disabled = true; btn2.textContent = "Enviando…"; }

        try {
            // primeiro os PDFs separados
            for (var i = 0; i < lista.length; i++) {
                if (!split[i]) { continue; }
                var sels = envio.querySelectorAll('.anx-sep-grid[data-i="' + i + '"] .anx-pg-tipo');
                var paginas = Array.prototype.map.call(sels, function (x) {
                    if (x.value !== "__outro__") { return x.value; }
                    var c = x.parentNode.querySelector(".anx-pg-outro");
                    return { nome: (c && c.value.trim()) || "" };
                });
                var fd = new FormData();
                fd.append("solicitacao_id", estado.solicitacaoID);
                fd.append("paciente_id", estado.pacienteID);
                fd.append("arquivo", lista[i]);
                fd.append("paginas", JSON.stringify(paginas));
                var r = await fetch("/dividir_anexo_pdf", { method: "POST", body: fd });
                var j = await r.json().catch(function () { return {}; });
                if (!r.ok || j.status === "erro") { throw new Error(j.mensagem || "Falha ao dividir o PDF."); }
            }
            // depois os arquivos inteiros (reusa enviar, que já atualiza a tela)
            if (inteiros.length) {
                await enviar(inteiros, tiposInteiros, nomesInteiros);
            } else {
                envio.className = "anx-envio anx-envio--ok";
                envio.innerHTML = "Anexos enviados.";
                await listarAnexos();
                carregarObrigatorios();
                setTimeout(function () { limparEnvio(); }, 2500);
            }
        } catch (e) {
            erroStage(e.message || "Erro ao enviar.");
            if (btn2) { btn2.disabled = false; btn2.textContent = "Anexar"; }
        }
    }

    async function enviar(arquivos, tiposEscolhidos, nomesEscolhidos) {
        if (!arquivos || !arquivos.length) { return; }
        var envio = $("anx-envio");
        envio.hidden = false;
        envio.className = "anx-envio";
        envio.innerHTML = "";
        envio.textContent = arquivos.length === 1
            ? "Enviando " + arquivos[0].name + "…"
            : "Enviando " + arquivos.length + " arquivos…";

        var dados = new FormData();
        dados.append("solicitacao_id", estado.solicitacaoID);
        dados.append("paciente_id", estado.pacienteID);
        Array.prototype.forEach.call(arquivos, function (arq, i) {
            var nome = (nomesEscolhidos && nomesEscolhidos[i]) || arq.name;
            dados.append("anexo_nome_" + i, nome);
            dados.append("arquivo_" + i, arq);
            if (tiposEscolhidos && tiposEscolhidos[i] && tiposEscolhidos[i] !== "__outro__") {
                dados.append("anexo_tipo_" + i, tiposEscolhidos[i]);
            }
        });

        try {
            var res = await fetch("/salvar_anexos", { method: "POST", body: dados });
            var resp = await res.json().catch(function () { return {}; });
            if (!res.ok) {
                envio.className = "anx-envio anx-envio--erro";
                envio.textContent = resp.mensagem || "Falha ao enviar os arquivos.";
                return;
            }
            envio.className = "anx-envio anx-envio--ok";
            envio.textContent = arquivos.length === 1
                ? "1 arquivo enviado." : arquivos.length + " arquivos enviados.";
            await listarAnexos();
            carregarObrigatorios();
            setTimeout(function () { limparEnvio(); }, 2500);
        } catch (err) {
            console.error("Erro ao enviar anexos:", err);
            envio.className = "anx-envio anx-envio--erro";
            envio.textContent = "Erro de conexão ao enviar os arquivos.";
        } finally {
            $("anx-arquivos").value = "";
        }
    }

    document.addEventListener("DOMContentLoaded", function () {
        var solta = $("anx-solta");
        var input = $("anx-arquivos");
        if (!solta || !input) { return; }

        input.addEventListener("change", function () { preparar(this.files); });

        ["dragenter", "dragover"].forEach(function (evento) {
            solta.addEventListener(evento, function (ev) {
                ev.preventDefault(); solta.classList.add("is-sobre");
            });
        });
        ["dragleave", "drop"].forEach(function (evento) {
            solta.addEventListener(evento, function (ev) {
                ev.preventDefault(); solta.classList.remove("is-sobre");
            });
        });
        solta.addEventListener("drop", function (ev) {
            if (ev.dataTransfer && ev.dataTransfer.files.length) { preparar(ev.dataTransfer.files); }
        });

        $("anx-nova-aba").addEventListener("click", function () {
            if (estado.abertoFile) { window.abrirAnexoIDs(estado.abertoFile); }
        });
        $("anx-baixar").addEventListener("click", function () {
            var a = estado.anexos.find(function (x) { return x.Arquivo === estado.abertoFile; });
            if (a) { window.baixarAnexo(a.AnexoSolicitacaoID); }
        });

        // Arrastar para qualquer outro ponto da página não deve fazer o
        // navegador abrir o arquivo por cima do sistema.
        ["dragover", "drop"].forEach(function (evento) {
            window.addEventListener(evento, function (ev) {
                if (!ev.target.closest || !ev.target.closest("#anx-solta")) { ev.preventDefault(); }
            });
        });
    });
})();
