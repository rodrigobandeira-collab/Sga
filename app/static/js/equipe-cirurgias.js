/* Cirurgias do dia — equipe assistencial (enfermagem e anestesia).
   Lista do dia, filtro rápido, ficha do paciente em gaveta e visualizador de
   anexos. Só leitura: nada aqui grava. */
(function () {
    "use strict";
    var $ = function (id) { return document.getElementById(id); };
    var DADOS = window.EQ_CIRURGIAS || {};

    function esc(v) {
        return String(v == null ? "" : v).replace(/[&<>"']/g, function (c) {
            return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
        });
    }
    function quebra(v) { return esc(v).replace(/\n/g, "<br>"); }

    /* ---------------- Filtro rápido ---------------- */
    var busca = $("eqBusca");
    if (busca) {
        busca.addEventListener("input", function () {
            var t = busca.value.trim().toLowerCase(), vis = 0;
            document.querySelectorAll("#eqLista .eq-card").forEach(function (li) {
                var ok = !t || li.dataset.busca.indexOf(t) >= 0;
                li.hidden = !ok;
                if (ok) { vis++; }
            });
            $("eqSemResultado").hidden = vis > 0 || !t;
        });
    }

    /* ---------------- Gaveta ---------------- */
    var gaveta = $("eqGaveta"), corpo = $("eqGCorpo"), ultimoFoco = null;

    function abrirGaveta(li) {
        var c = DADOS[li.dataset.aviso] || {};
        ultimoFoco = document.activeElement;
        $("eqGTitulo").textContent = c.paciente || "Paciente";
        $("eqGSub").textContent = [
            c.idade != null ? c.idade + " anos" : "", c.nascimento ? "nasc. " + c.nascimento : "",
            c.pront ? "Prontuário " + c.pront : "", c.atend ? "Atendimento " + c.atend : ""
        ].filter(Boolean).join(" · ");
        corpo.innerHTML = secaoCirurgia(c) + '<div class="eq-carregando"><i class="fa-solid fa-spinner fa-spin" aria-hidden="true"></i> Carregando alergias, observações e anexos do SGI e do MV…</div>';
        gaveta.hidden = false;
        document.body.classList.add("eq-sem-rolagem");
        gaveta.querySelector(".eq-gaveta__fechar").focus();

        var url = "/equipe/cirurgias/aviso/" + encodeURIComponent(li.dataset.aviso) + "/detalhe?" +
            new URLSearchParams({ pac: li.dataset.pac || "", atend: li.dataset.atend || "" });
        fetch(url, { headers: { "Accept": "application/json" } })
            .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
            .then(function (res) {
                if (!res.ok) { throw new Error(res.j.erro || "Falha ao carregar."); }
                corpo.innerHTML = secaoAlergia(res.j.alergia) + secaoCirurgia(c) +
                    secaoObservacoes(c, res.j) + secaoAnexos(res.j) +
                    secaoComentarios(res.j.solicitacoes) + secaoPre(res.j.pre) + secaoOutras(res.j.outras);
            })
            .catch(function (e) {
                corpo.innerHTML = secaoCirurgia(c) + '<div class="eq-aviso eq-aviso--erro">' + esc(e.message) + "</div>";
            });
    }

    function fecharGaveta() {
        gaveta.hidden = true;
        document.body.classList.remove("eq-sem-rolagem");
        if (ultimoFoco) { ultimoFoco.focus(); }
    }

    function campo(rotulo, valor) {
        if (valor == null || valor === "") { return ""; }
        return "<div><dt>" + esc(rotulo) + "</dt><dd>" + esc(valor) + "</dd></div>";
    }
    function secao(titulo, icone, html, extra) {
        return '<section class="eq-sec' + (extra ? " " + extra : "") + '"><h3><i class="fa-solid ' + icone +
            '" aria-hidden="true"></i> ' + esc(titulo) + "</h3>" + html + "</section>";
    }

    function secaoAlergia(a) {
        if (a && a.itens && a.itens.length) {
            return secao("Alergias", "fa-triangle-exclamation", "<ul class='eq-alergias'>" + a.itens.map(function (i) {
                return "<li><strong>" + esc(i.nome) + "</strong>" + (i.tipo ? " <span>" + esc(i.tipo) + "</span>" : "") +
                    (i.obs ? "<br><small>" + esc(i.obs) + "</small>" : "") + "</li>";
            }).join("") + "</ul>", "eq-sec--alergia");
        }
        if (a && a.negada) { return secao("Alergias", "fa-shield-heart", "<p>Paciente nega alergias (PEP do MV).</p>", "eq-sec--ok"); }
        return secao("Alergias", "fa-circle-question", "<p>Nenhum registro de alergia no PEP do MV. Confirme com o paciente.</p>", "eq-sec--neutro");
    }

    function secaoCirurgia(c) {
        return secao("Cirurgia", "fa-hospital", "<dl class='eq-dl'>" +
            campo("Horário", c.sem_hora ? "Sem hora marcada" : (c.hora + " às " + c.fim + " (" + c.duracao + ")")) +
            campo("Sala", [c.sala, c.centro].filter(Boolean).join(" · ")) +
            campo("Situação", c.situacao) +
            campo("Procedimento", c.procedimentos) +
            campo("Cirurgião", [c.cirurgiao, c.crm ? "CRM " + c.crm : ""].filter(Boolean).join(" · ")) +
            campo("Anestesista", c.anestesista || "Não informado no aviso") +
            campo("Convênio", c.convenio) +
            campo("Caráter", c.natureza) +
            campo("Regime", c.regime) +
            campo("Aviso", c.aviso) +
            (c.alertas && c.alertas.length ? campo("Alertas", c.alertas.join(", ")) : "") +
            "</dl>");
    }

    function secaoObservacoes(c, d) {
        var itens = [];
        if (c.obs_mv) { itens.push(["Observação do aviso (MV)", c.obs_mv]); }
        (d.solicitacoes || []).forEach(function (s) {
            if (s.observacao) { itens.push(["Observação da solicitação " + s.id, s.observacao]); }
            if (s.indicacao) { itens.push(["Indicação clínica" + (s.cid ? " · CID " + s.cid : ""), s.indicacao]); }
            else if (s.cid) { itens.push(["CID", s.cid]); }
            if (s.lateralidade) { itens.push(["Lateralidade", s.lateralidade]); }
            (s.pendencias || []).forEach(function (p) {
                itens.push(["Pendência em aberto" + (p.quando ? " · " + p.quando : ""), p.texto]);
            });
        });
        if (d.pre && d.pre.Observacoes) { itens.push(["Pré-internação", d.pre.Observacoes]); }
        var html = itens.length ? "<ul class='eq-obs-lista'>" + itens.map(function (i) {
            return "<li><span>" + esc(i[0]) + "</span><p>" + quebra(i[1]) + "</p></li>";
        }).join("") + "</ul>" : "<p class='eq-mudo'>Nenhuma observação registrada.</p>";
        return secao("Observações", "fa-note-sticky", html);
    }

    var ICONE_EXT = { pdf: "fa-file-pdf", png: "fa-file-image", jpg: "fa-file-image", jpeg: "fa-file-image",
        gif: "fa-file-image", webp: "fa-file-image", doc: "fa-file-word", docx: "fa-file-word",
        xls: "fa-file-excel", xlsx: "fa-file-excel" };

    function botaoAnexo(a, url) {
        var ic = ICONE_EXT[a.ext] || "fa-file";
        return "<li><button type='button' class='eq-anexo' data-url='" + esc(url) + "'" +
            (a.existe ? "" : " disabled title='Arquivo não encontrado no servidor'") + ">" +
            "<i class='fa-regular " + ic + "' aria-hidden='true'></i><span><strong>" + esc(a.nome) + "</strong><small>" +
            esc([a.tipo && a.tipo !== a.nome ? a.tipo : "", a.data, a.autor, a.existe ? "" : "indisponível"].filter(Boolean).join(" · ")) +
            "</small></span><i class='fa-solid fa-arrow-up-right-from-square' aria-hidden='true'></i></button></li>";
    }

    function secaoAnexos(d) {
        var sols = d.solicitacoes || [], sga = [], mv = d.anexos_mv || [];
        sols.forEach(function (s) { (s.anexos || []).forEach(function (a) { sga.push(a); }); });
        var htmlSga = !sols.length
            ? "<p class='eq-mudo'>Esta cirurgia não tem solicitação no SGI.</p>"
            : (!sga.length ? "<p class='eq-mudo'>Nenhum anexo na solicitação do SGI.</p>"
                : "<ul class='eq-anexos'>" + sga.map(function (a) {
                    return botaoAnexo(a, "/equipe/anexo/" + encodeURIComponent(a.id));
                }).join("") + "</ul>");
        var htmlMv = !mv.length ? "<p class='eq-mudo'>Nenhum anexo do paciente no MV.</p>"
            : "<ul class='eq-anexos'>" + mv.map(function (a) {
                var p = String(a.id).split("-");
                return botaoAnexo(a, "/equipe/anexo-mv/" + encodeURIComponent(p[0]) + "/" + encodeURIComponent(p[1]));
            }).join("") + "</ul>" +
            (mv.length >= (d.anexos_mv_limite || 9999) ? "<p class='eq-mudo'>Mostrando os " + mv.length + " mais recentes.</p>" : "");
        return secao("Anexos do SGI (" + sga.length + ")", "fa-paperclip", htmlSga) +
            secao("Anexos do paciente no MV (" + mv.length + ")", "fa-folder-open", htmlMv);
    }

    function secaoComentarios(sols) {
        var com = [];
        (sols || []).forEach(function (s) { (s.comentarios || []).forEach(function (c) { com.push(c); }); });
        if (!com.length) { return ""; }
        return secao("Comentários das etapas (" + com.length + ")", "fa-comments", "<ul class='eq-coment'>" + com.map(function (c) {
            return "<li><div><strong>" + esc(c.autor) + "</strong><span>" + esc([c.etapa, c.quando].filter(Boolean).join(" · ")) +
                "</span></div><p>" + quebra(c.texto) + "</p></li>";
        }).join("") + "</ul>");
    }

    function secaoPre(p) {
        p = p || {};
        var html = campo("Anestesista", p.Anestesista) + campo("Instrumentador", p.Instrumentador) +
            campo("Circulante", p.Circulante) + campo("Fornecedor OPME", p.FornecedorOpme) +
            campo("Quarto", p.Quarto) + campo("Tipo de leito", p.TipoLeito);
        if (!html) { return ""; }
        return secao("Equipe de sala e leito", "fa-people-group", "<dl class='eq-dl'>" + html + "</dl>" +
            (p.AtualizadoEm ? "<p class='eq-mudo'>Atualizado por " + esc(p.AtualizadoPor || "—") + " em " + esc(p.AtualizadoEm) + "</p>" : ""));
    }

    function secaoOutras(o) {
        if (!o || !o.length) { return ""; }
        return secao("Outras cirurgias do paciente", "fa-clock-rotate-left", "<ul class='eq-outras'>" + o.map(function (x) {
            return "<li><strong>" + esc(x.data) + "</strong> · " + esc(x.situacao) + (x.sala ? " · " + esc(x.sala) : "") +
                "<br><small>" + esc(x.proc) + "</small></li>";
        }).join("") + "</ul>");
    }

    /* ---------------- Visualizador ---------------- */
    var IMG = ["png", "jpg", "jpeg", "gif", "webp", "bmp"];
    var EMBUTE = IMG.concat(["pdf", "txt"]);

    function abrirAnexo(btn) {
        var url = "/equipe/anexo/" + encodeURIComponent(btn.dataset.anexo), ext = btn.dataset.ext;
        $("eqVisuNome").textContent = btn.dataset.nome;
        $("eqVisuNova").href = url;
        var area = $("eqVisuArea");
        if (IMG.indexOf(ext) >= 0) {
            area.innerHTML = "<img src='" + url + "' alt='" + esc(btn.dataset.nome) + "'>";
        } else if (EMBUTE.indexOf(ext) >= 0) {
            area.innerHTML = "<iframe src='" + url + "' title='" + esc(btn.dataset.nome) + "'></iframe>";
        } else {
            area.innerHTML = "<div class='eq-visu__sem'><p>Este tipo de arquivo (" + esc(ext || "?") +
                ") não abre no navegador.</p><a class='btn btn-primary' href='" + url + "'>Baixar arquivo</a></div>";
        }
        $("eqVisu").hidden = false;
        $("eqVisuFechar").focus();
    }
    function fecharAnexo() {
        $("eqVisu").hidden = true;
        $("eqVisuArea").innerHTML = "";
    }

    /* ---------------- Eventos ---------------- */
    document.addEventListener("click", function (ev) {
        var card = ev.target.closest(".eq-card__abrir");
        if (card) { abrirGaveta(card.closest(".eq-card")); return; }
        var anexo = ev.target.closest(".eq-anexo");
        if (anexo && !anexo.disabled) {
            // Abre em outra aba: a ficha do paciente continua aberta nesta.
            window.open(anexo.dataset.url, "_blank", "noopener");
            return;
        }
        if (ev.target.closest("[data-fechar]")) { fecharGaveta(); return; }
        if (ev.target.closest("#eqVisuFechar")) { fecharAnexo(); }
    });
    document.addEventListener("keydown", function (ev) {
        if (ev.key !== "Escape") { return; }
        if (!$("eqVisu").hidden) { fecharAnexo(); } else if (!gaveta.hidden) { fecharGaveta(); }
    });
})();
