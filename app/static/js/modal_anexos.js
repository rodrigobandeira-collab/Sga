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

    // exigeTipo: nome do convênio que exige o tipo em todo anexo (Saúde Recife), ou null.
    var estado = { solicitacaoID: "", pacienteID: "", anexos: [], abertoFile: "", obrig: [], exigeTipo: null };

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
        estado.obrig = []; estado.exigeTipo = null;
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

    // Documentos da guia: um "lugar" por tipo de documento (como no NEOH). Cada linha mostra se
    // já tem arquivo, recebe arquivo arrastado em cima dela e tem "Anexar", que já envia com o
    // tipo certo. Os obrigatórios (Geral: os do NEOH; Oftalmo: por convênio) vêm primeiro e
    // marcados; obrigatório pendente ainda tem "Já está anexado" (indicar um anexo sem tipo).
    async function carregarObrigatorios() {
        var box = $("anx-obrigatorios");
        if (!box || !estado.solicitacaoID) { return; }
        try {
            var res = await fetch("/anexos_obrigatorios/" + encodeURIComponent(estado.solicitacaoID) + "?completo=1");
            var dados = await res.json();
            var itens = (dados && dados.obrigatorios) || [];
            estado.obrig = itens;
            estado.exigeTipo = (dados && dados.exige_tipo) || null;
            var falta = {};
            itens.forEach(function (t) { falta[String(t.id)] = t.falta; });
            var tipos = (dados && dados.tipos) || itens.map(function (t) { return { id: t.id, nome: t.nome, qtd: t.falta ? 0 : 1, obrigatorio: true }; });
            // tipo exigido pela automação do convênio (ex.: PEDIDO MÉDICO no Saúde Recife) conta como obrigatório aqui
            tipos.forEach(function (t) { if (falta[String(t.id)] !== undefined) { t.obrigatorio = true; } });
            tipos.sort(function (a, b) { return (b.obrigatorio ? 1 : 0) - (a.obrigatorio ? 1 : 0); });
            var regra = estado.exigeTipo
                ? '<div class="anx-obrig-regra">' + escapar(estado.exigeTipo) +
                  ": informe o tipo de cada anexo (o pedido médico como PEDIDO MÉDICO).</div>"
                : "";
            if (!tipos.length && !regra) { box.hidden = true; box.innerHTML = ""; return; }
            var linhas = tipos.map(function (t) {
                var pend = t.obrigatorio && falta[String(t.id)];
                var estadoCls = t.qtd ? "is-ok" : (pend ? "is-falta" : "");
                var icone = t.qtd ? "&#10003;" : (pend ? "!" : "+");
                var info = t.qtd
                    ? '<button type="button" class="anx-doc-qtd" data-tipo="' + t.id + '" title="Ver o anexo deste documento">' +
                      t.qtd + " arquivo" + (t.qtd > 1 ? "s" : "") + "</button>"
                    : (pend
                        ? '<span class="anx-doc-sub"><span class="anx-doc-falta">pendente</span>' +
                          '<button type="button" class="anx-obrig-indicar" data-tipo="' + t.id + '" title="Escolher, entre os anexos da guia, qual é este documento">já está anexado?</button></span>'
                        : '<span class="anx-doc-vazio">sem arquivo</span>');
                var acoes = '<span class="anx-obrig-acoes">' +
                    '<button type="button" class="anx-obrig-anexar" data-tipo="' + t.id + '">' + (t.qtd ? "+ Mais" : "Anexar") + "</button></span>";
                return '<div class="anx-obrig-item anx-doc ' + estadoCls + '" data-tipo="' + t.id + '" title="Arraste o arquivo aqui para anexar como ' + escapar(t.nome) + '">' +
                       '<span class="anx-doc-ico" aria-hidden="true">' + icone + "</span>" +
                       '<span class="anx-doc-txt"><span class="anx-doc-nome">' + escapar(t.nome) +
                       (t.obrigatorio ? ' <span class="anx-doc-tag">obrigatório</span>' : "") + "</span>" + info + "</span>" +
                       acoes + "</div>";
            }).join("");
            var pendentes = itens.filter(function (t) { return t.falta; }).length;
            var selo = !itens.length
                ? ' <span class="anx-obrig-cont anx-obrig-cont--neutro">nenhum obrigatório</span>'
                : (pendentes
                    ? ' <span class="anx-obrig-cont">' + pendentes + " obrigatório" + (pendentes > 1 ? "s" : "") + " pendente" + (pendentes > 1 ? "s" : "") + "</span>"
                    : ' <span class="anx-obrig-cont anx-obrig-cont--ok">obrigatórios completos</span>');
            box.innerHTML = '<div class="anx-obrig-tit">Documentos da guia' + selo + "</div>" +
                            '<div class="anx-obrig-dica">Arraste o arquivo em cima do documento ou clique em Anexar.</div>' +
                            '<div class="anx-obrig-lista">' + linhas + "</div>" + regra;
            box.classList.toggle("anx-obrig--falta", pendentes > 0);
            box.hidden = false;
        } catch (e) { box.hidden = true; }
    }

    // Tipo sugerido pelo nome do arquivo (o usuário confere antes de anexar).
    var PISTAS = [
        [/PEDIDO|SOLICITA|\bSOL\b|SADT|REQUISI/, /PEDIDO/],
        [/CARTEIR|CARTAO|CARTÃO|\bCART\b/, /CARTEIR/],
        [/GUIA.*AUTORI|AUTORIZA|SENHA/, /GUIA AUTORIZADA/],
        [/OR[CÇ]AMENTO/, /OR[CÇ]AMENTO/],
        [/COTA[CÇ]/, /COTA[CÇ][AÃ]O OPME 1/],
        [/EXAME|LAUDO|RELAT|RESSON|TOMOG|RAIO|ULTRA|\bUSG\b|\bRX\b|\bRM\b|\bTC\b/, /RELAT|EXAME/]
    ];
    function sugerirTipo(nomeArquivo, tipos) {
        var n = String(nomeArquivo || "").toUpperCase().replace(/[_\-.]+/g, " ");
        for (var i = 0; i < PISTAS.length; i++) {
            if (!PISTAS[i][0].test(n)) { continue; }
            var t = tipos.find(function (x) { return PISTAS[i][1].test(String(x.nome).toUpperCase()); });
            if (t) {
                // cotação: a próxima ainda sem arquivo (1, 2, 3)
                if (/COTA/.test(t.nome.toUpperCase())) {
                    var cot = tipos.filter(function (x) { return /COTA[CÇ][AÃ]O OPME/.test(String(x.nome).toUpperCase()); });
                    var livre = cot.find(function (x) { return !estado.anexos.some(function (a) { return String(a.TipoAnexoID) === String(x.id); }); });
                    return String((livre || t).id);
                }
                return String(t.id);
            }
        }
        return "";
    }

    // Anexar direto com um tipo fixo (botão "Anexar" dos obrigatórios).
    function anexarComTipo(tipoId) {
        var input = $("anx-arquivo-tipo");
        if (!input) { return; }
        input.value = "";
        input.onchange = function () {
            if (input.files && input.files.length) {
                anexarNoTipo(Array.prototype.slice.call(input.files), tipoId);
            }
        };
        input.click();
    }

    // Arquivo escolhido (ou arrastado) direto num documento: imagem e PDF de uma página vão
    // na hora com o tipo. PDF com mais de uma página para no preparo, já com o tipo, para a
    // pessoa decidir: anexar inteiro como aquele documento ou separar e dizer o que é cada página.
    async function anexarNoTipo(arqs, tipoId) {
        var pdfs = arqs.filter(function (a) { return /\.pdf$/i.test(a.name); });
        var varias = false;
        if (pdfs.length) {
            var envio = $("anx-envio");
            envio.hidden = false; envio.className = "anx-envio"; envio.textContent = "Verificando páginas do PDF…";
            for (var i = 0; i < pdfs.length && !varias; i++) {
                varias = (await contarPaginasPdf(pdfs[i])) > 1;
            }
            limparEnvio();
        }
        if (varias) { preparar(arqs, tipoId); return; }
        enviar(arqs, arqs.map(function () { return String(tipoId); }));
    }

    async function contarPaginasPdf(arq) {
        try {
            var fd = new FormData(); fd.append("arquivo", arq);
            var ctrl = window.AbortController ? new AbortController() : null;
            var teto = ctrl ? setTimeout(function () { ctrl.abort(); }, 25000) : null;
            var r = await fetch("/pdf_info", { method: "POST", body: fd, signal: ctrl ? ctrl.signal : undefined });
            clearTimeout(teto);
            var info = await r.json();
            return info && info.ok ? info.paginas : 1;
        } catch (e) { return 1; }
    }

    // "Já está anexado": abre, na própria linha do documento pendente, a lista dos anexos da guia.
    function abrirIndicar(btn) {
        var item = btn.closest(".anx-obrig-item");
        var aberto = item.querySelector(".anx-indicar");
        if (aberto) { aberto.remove(); return; }
        var tipoId = btn.dataset.tipo;
        if (!estado.anexos.length) {
            item.insertAdjacentHTML("beforeend", '<div class="anx-indicar"><span class="anx-indicar-msg">A guia ainda não tem anexos: use "Anexar".</span></div>');
            return;
        }
        // Os sem tipo primeiro: em geral é um deles.
        var ordem = estado.anexos.filter(function (a) { return a.PodeAlterar !== false; }).sort(function (a, b) { return (a.TipoAnexoID ? 1 : 0) - (b.TipoAnexoID ? 1 : 0); });
        var opts = ordem.map(function (a) {
            var rot = (a.AnexoNome || "").trim() || a.Arquivo || a.AnexoSolicitacaoID;
            return '<option value="' + escapar(a.AnexoSolicitacaoID) + '">' + escapar(rot) +
                   " — " + escapar(a.TipoAnexoNome || "sem tipo") + "</option>";
        }).join("");
        item.insertAdjacentHTML("beforeend",
            '<div class="anx-indicar"><select class="anx-indicar-sel">' + opts + "</select>" +
            '<button type="button" class="anx-indicar-ok" data-tipo="' + tipoId + '">Confirmar</button>' +
            '<span class="anx-indicar-msg"></span></div>');
    }

    // Troca o tipo de um anexo que já está na guia (PUT /anexo_tipo/<id>) e recarrega lista e obrigatórios.
    async function definirTipo(anexoId, tipoId, msgEl) {
        try {
            var res = await fetch("/anexo_tipo/" + encodeURIComponent(anexoId), {
                method: "PUT", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ TipoAnexoID: tipoId })
            });
            var j = await res.json().catch(function () { return {}; });
            if (!res.ok || j.status !== "ok") { throw new Error(j.mensagem || "Não foi possível salvar o tipo."); }
            await listarAnexos();
            carregarObrigatorios();
        } catch (e) {
            if (msgEl) { msgEl.textContent = e.message; } else { alert(e.message); }
        }
    }

    // Lápis de cada anexo: escolher o tipo dele (anexado sem tipo ou com o tipo errado).
    async function abrirTipoDoItem(li) {
        var aberto = li.querySelector(".anx-indicar");
        if (aberto) { aberto.remove(); return; }
        var anexo = estado.anexos.find(function (a) { return a.AnexoSolicitacaoID === li.dataset.id; }) || {};
        var tipos = await carregarTipos();
        var obrig = {};
        (estado.obrig || []).forEach(function (o) { obrig[String(o.id)] = o; });
        function opt(t) {
            var o = obrig[String(t.id)];
            return '<option value="' + t.id + '"' + (String(t.id) === String(anexo.TipoAnexoID) ? " selected" : "") + ">" +
                   escapar(t.nome) + (o && o.falta ? " (falta)" : "") + "</option>";
        }
        var primeiros = tipos.filter(function (t) { return obrig[String(t.id)]; });
        var demais = tipos.filter(function (t) { return !obrig[String(t.id)]; });
        var opcoes = (anexo.TipoAnexoID ? "" : '<option value="">Escolha o tipo…</option>') +
            (primeiros.length ? '<optgroup label="Obrigatórios desta guia">' + primeiros.map(opt).join("") + "</optgroup>" +
                                '<optgroup label="Outros tipos">' + demais.map(opt).join("") + "</optgroup>"
                              : demais.map(opt).join(""));
        li.querySelector(".anx-item-txt").insertAdjacentHTML("beforeend",
            '<span class="anx-indicar"><select class="anx-tipo-item-sel">' + opcoes + "</select>" +
            '<button type="button" class="anx-tipo-item-ok">Salvar</button><span class="anx-indicar-msg"></span></span>');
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
                var meta = [a.TipoAnexoNome || "sem tipo", formatarTamanho(a.TamanhoBytes), a.DataFmt, a.AutorNome]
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
                (a.PodeAlterar === false ? "" :
                '    <button type="button" class="anx-acao" data-acao="tipo" title="Indicar o tipo do documento" aria-label="Indicar o tipo">&#9998;</button>') +
                '    <button type="button" class="anx-acao" data-acao="baixar" title="Baixar" aria-label="Baixar">&#8595;</button>' +
                (a.PodeAlterar === false ? "" :
                '    <button type="button" class="anx-acao anx-acao--remover" data-acao="remover" title="Remover" aria-label="Remover">&times;</button>') +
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
        var btnQtd = ev.target.closest(".anx-doc-qtd");
        if (btnQtd) {
            var doTipo = estado.anexos.find(function (a) { return String(a.TipoAnexoID) === String(btnQtd.dataset.tipo); });
            if (doTipo) { window.visualizarAnexoIDs(doTipo.Arquivo); }
            return;
        }
        var btnObrig = ev.target.closest(".anx-obrig-anexar");
        if (btnObrig) { anexarComTipo(btnObrig.dataset.tipo); return; }
        var btnIndicar = ev.target.closest(".anx-obrig-indicar");
        if (btnIndicar) { abrirIndicar(btnIndicar); return; }
        var btnOk = ev.target.closest(".anx-indicar-ok");
        if (btnOk) {
            var caixaInd = btnOk.closest(".anx-indicar");
            btnOk.disabled = true;
            definirTipo(caixaInd.querySelector(".anx-indicar-sel").value, btnOk.dataset.tipo, caixaInd.querySelector(".anx-indicar-msg"))
                .then(function () { btnOk.disabled = false; });
            return;
        }
        var btnTipoOk = ev.target.closest(".anx-tipo-item-ok");
        if (btnTipoOk) {
            ev.stopPropagation();
            var caixaT = btnTipoOk.closest(".anx-indicar");
            var val = caixaT.querySelector(".anx-tipo-item-sel").value;
            var msgT = caixaT.querySelector(".anx-indicar-msg");
            if (!val) { msgT.textContent = "Escolha o tipo."; return; }
            btnTipoOk.disabled = true;
            definirTipo(btnTipoOk.closest(".anx-item").dataset.id, val, msgT).then(function () { btnTipoOk.disabled = false; });
            return;
        }
        if (ev.target.closest(".anx-indicar")) { ev.stopPropagation(); return; }  // clicar no select não abre o arquivo
        var acao = ev.target.closest(".anx-acao");
        if (acao) {
            ev.stopPropagation();
            var li = acao.closest(".anx-item");
            if (acao.dataset.acao === "tipo") { abrirTipoDoItem(li); return; }
            if (acao.dataset.acao === "baixar") { window.baixarAnexo(li.dataset.id); }
            else { window.removerAnexo(li.dataset.id); }
            return;
        }
        var item = ev.target.closest("#lista-anexos .anx-item");
        if (item) { window.visualizarAnexoIDs(item.dataset.file); }
    });

    document.addEventListener("keydown", function (ev) {
        if (ev.key !== "Enter" && ev.key !== " ") { return; }
        if (ev.target.closest && ev.target.closest(".anx-indicar")) { return; }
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
    // Os obrigatórios do convênio da guia vêm primeiro, para quem anexa já
    // indicar qual arquivo é qual. Convênio que exige tipo não tem "Sem tipo".
    function opcoesTipo(tipos) {
        var obrig = {};
        (estado.obrig || []).forEach(function (o) { obrig[String(o.id)] = o; });
        function opt(t) {
            var o = obrig[String(t.id)];
            return '<option value="' + t.id + '">' + escapar(t.nome) +
                   (o ? (o.falta ? " (obrigatório · falta)" : " (obrigatório)") : "") + "</option>";
        }
        var primeiros = tipos.filter(function (t) { return obrig[String(t.id)]; });
        var demais = tipos.filter(function (t) { return !obrig[String(t.id)]; });
        var corpo = primeiros.length
            ? '<optgroup label="Obrigatórios deste convênio">' + primeiros.map(opt).join("") + "</optgroup>" +
              '<optgroup label="Outros tipos">' + demais.map(opt).join("") + "</optgroup>"
            : demais.map(opt).join("");
        // todo arquivo precisa dizer o que é (o nome do anexo sai do tipo): sem "Sem tipo"
        var vazio = '<option value="">Escolha o tipo…</option>';
        return vazio + corpo + '<option value="__outro__">Outro (digitar nome)…</option>';
    }

    // Prepara o envio: um tipo por arquivo e, para PDF com mais de uma página,
    // a opção de SEPARAR (um tipo por página) ANTES de anexar.
    async function preparar(arquivos, tipoFixo) {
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
        lista.forEach(function (arq, i) {
            var sug = tipoFixo ? String(tipoFixo) : sugerirTipo(arq.name, tipos);
            var sel = envio.querySelector('.anx-tipo[data-i="' + i + '"]');
            if (sug && sel && sel.querySelector('option[value="' + sug + '"]')) {
                sel.value = sug;
                sel.classList.add("is-sugerido");
                sel.title = "Tipo sugerido pelo nome do arquivo: confira antes de anexar";
            }
        });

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
                        if (tipoFixo) {
                            // veio do botão/arraste de um documento: pergunta se o PDF inteiro é aquele documento
                            var tipoNome = ((tipos.find(function (t) { return String(t.id) === String(tipoFixo); }) || {}).nome) || "este documento";
                            var item = envio.querySelector('.anx-stage-item[data-i="' + i + '"]');
                            if (item && !item.querySelector(".anx-stage-pergunta")) {
                                item.insertAdjacentHTML("afterbegin", '<p class="anx-stage-pergunta">Este PDF tem <b>' + info.paginas +
                                    " páginas</b>. Todas são <b>" + escapar(tipoNome) + "</b>? Se não, clique em <b>Separar páginas</b> e informe o documento de cada página.</p>");
                            }
                            btn.classList.add("is-destaque");
                        }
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
            envio.addEventListener("focusin", function (ev) {
                var sel = ev.target.closest(".anx-pg-tipo");
                if (!sel) { return; }
                var grid = sel.closest(".anx-sep-grid");
                if (grid && !sel.closest(".anx-pg").classList.contains("is-vendo")) { verPaginaStage(+grid.dataset.i, +sel.dataset.pg); }
            });
            envio.addEventListener("change", function (ev) {
                var todas = ev.target.closest(".anx-sep-todas-sel");
                if (todas) {
                    if (todas.value) {
                        todas.closest(".anx-sep-grid").querySelectorAll(".anx-pg-tipo").forEach(function (x) {
                            x.value = todas.value;
                            var c = x.parentNode.querySelector(".anx-pg-outro"); if (c) { c.hidden = true; }
                        });
                    }
                    return;
                }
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
                var verPg = ev.target.closest(".anx-pg-ver");
                if (verPg) { verPaginaStage(+verPg.dataset.i, +verPg.dataset.pg); return; }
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
            linhas += '<div class="anx-pg"><button type="button" class="anx-pg-ver" data-i="' + i + '" data-pg="' + (pg - 1) +
                      '" title="Ver a página ' + pg + ' ao lado">Pág. ' + pg + ' <span aria-hidden="true">&#128065;</span></button>' +
                      '<select class="anx-pg-tipo" data-pg="' + (pg - 1) + '">' + estado.stage.opcoes + "</select>" +
                      // "Outro (digitar nome)" precisa de onde digitar — antes
                      // a opção existia na página mas o campo, não.
                      '<input type="text" class="anx-tipo-outro anx-pg-outro" data-pg="' + (pg - 1) +
                      '" placeholder="Nome do documento" maxlength="150" hidden></div>';
        }
        grid.innerHTML = '<div class="anx-sep-dica">Informe o documento de cada página (clique em "Pág." para ver a página ao lado). ' +
                         "Páginas do mesmo tipo viram um anexo só.</div>" +
                         '<label class="anx-sep-todas">Todas as páginas: <select class="anx-sep-todas-sel" data-i="' + i + '">' +
                         estado.stage.opcoes.replace('value="__outro__"', 'value="__outro__" disabled') + "</select></label>" + linhas;
        // as páginas começam com o documento escolhido para o arquivo; troca-se só as que forem outro
        if (tipoSel.value && tipoSel.value !== "__outro__") {
            grid.querySelectorAll(".anx-pg-tipo").forEach(function (x) { x.value = tipoSel.value; });
        }
        grid.hidden = false; tipoSel.hidden = true;
        estado.stage.split[i] = { paginas: n }; btn.classList.add("is-ativo");
        verPaginaStage(i, 0);
    }

    // Mostra, no painel de visualização, a página de um PDF que ainda vai ser anexado
    // (o leitor de PDF do próprio navegador; nada vai ao servidor).
    function verPaginaStage(i, pg) {
        var arq = estado.stage && estado.stage.lista[i];
        if (!arq) { return; }
        estado.stage.urls = estado.stage.urls || {};
        if (!estado.stage.urls[i]) { estado.stage.urls[i] = URL.createObjectURL(arq); }
        document.querySelectorAll('#anx-envio .anx-sep-grid[data-i="' + i + '"] .anx-pg').forEach(function (x, k) {
            x.classList.toggle("is-vendo", k === pg);
        });
        estado.abertoFile = "";
        $("anx-visu-nome").textContent = arq.name + " — página " + (pg + 1) + " (ainda não anexado)";
        $("anx-visu-acoes").hidden = true;
        var area = $("anx-visu-area");
        area.innerHTML = "";
        var iframe = document.createElement("iframe");
        iframe.title = "Página " + (pg + 1) + " de " + arq.name;
        iframe.src = estado.stage.urls[i] + "#page=" + (pg + 1) + "&toolbar=0&navpanes=0&view=FitH";
        area.appendChild(iframe);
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
                nome = digitado;   // sem tipo; o nome é o digitado (enviar marca como "Outro")
            } else if (!val) {
                erroStage('Escolha o tipo do documento de "' + lista[k].name + '" (ou "Outro" com o nome do documento).');
                if (sel) { sel.focus(); }
                return;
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
            } else if (tiposEscolhidos && tiposEscolhidos[i] === "__outro__") {
                dados.append("anexo_outro_" + i, "1");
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

        // Arrastar o arquivo em cima de um documento da lista: anexa já com aquele tipo.
        var docs = $("anx-obrigatorios");
        if (docs) {
            ["dragenter", "dragover"].forEach(function (evento) {
                docs.addEventListener(evento, function (ev) {
                    var linha = ev.target.closest(".anx-doc");
                    if (!linha) { return; }
                    ev.preventDefault();
                    docs.querySelectorAll(".anx-doc.is-sobre").forEach(function (x) { if (x !== linha) { x.classList.remove("is-sobre"); } });
                    linha.classList.add("is-sobre");
                });
            });
            docs.addEventListener("dragleave", function (ev) {
                var linha = ev.target.closest(".anx-doc");
                if (linha && !linha.contains(ev.relatedTarget)) { linha.classList.remove("is-sobre"); }
            });
            docs.addEventListener("drop", function (ev) {
                var linha = ev.target.closest(".anx-doc");
                docs.querySelectorAll(".anx-doc.is-sobre").forEach(function (x) { x.classList.remove("is-sobre"); });
                if (!linha || !ev.dataTransfer || !ev.dataTransfer.files.length) { return; }
                ev.preventDefault();
                var arqs = Array.prototype.slice.call(ev.dataTransfer.files);
                anexarNoTipo(arqs, linha.dataset.tipo);
            });
        }

        // Ctrl+V com o modal aberto: arquivo copiado ou imagem (print da tela) vai para o preparo.
        document.addEventListener("paste", function (ev) {
            var modal = $("modal-anexos");
            if (!modal || modal.style.display === "none" || !estado.solicitacaoID) { return; }
            if (ev.target && ev.target.closest && ev.target.closest("input[type=text], textarea")) { return; }
            var fs = ev.clipboardData && ev.clipboardData.files;
            if (!fs || !fs.length) { return; }
            ev.preventDefault();
            var carimbo = new Date().toISOString().slice(0, 19).replace(/[-:T]/g, "");
            var lista = Array.prototype.map.call(fs, function (f, i) {
                if (f.name && f.name !== "image.png") { return f; }
                var ext = (f.type.split("/")[1] || "png").replace("jpeg", "jpg");
                return new File([f], "colado-" + carimbo + (i ? "-" + i : "") + "." + ext, { type: f.type });
            });
            preparar(lista);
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
                if (!ev.target.closest || !ev.target.closest("#anx-solta, .anx-doc")) { ev.preventDefault(); }
            });
        });
    });
})();
