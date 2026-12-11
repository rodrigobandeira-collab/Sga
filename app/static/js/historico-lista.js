/* =============================================================================
   Histórico — gaveta de detalhe (historico_lista.html)
   Clique numa solicitação → busca /historico/<id>/painel e preenche Resumo,
   Etapas e Comentários. A aba Auditoria chama abrirModalAuditoria (auditoria.js),
   que desenha dentro do #modal-auditoria que mora na própria aba.
   Todo texto vindo do servidor entra por textContent, nunca por innerHTML.
============================================================================= */
(function () {
    "use strict";

    var $ = function (id) { return document.getElementById(id); };
    var gaveta = $("hsGaveta"), fundo = $("hsFundo");
    // Modo médico: só consulta — sem comentar nem anexar (o servidor também recusa).
    var leitura = gaveta && gaveta.dataset.leitura === "1";
    if (!gaveta) { return; }
    // Página /historico/<id>: a mesma gaveta, já aberta, sem fundo nem fechar.
    var pagina = gaveta.dataset.pagina || "";

    var atual = null;      // id da solicitação aberta
    var dados = null;      // resposta do /painel
    var linhaAtiva = null;
    var auditoriaCarregada = false;

    function el(tag, cls, txt) {
        var e = document.createElement(tag);
        if (cls) { e.className = cls; }
        if (txt != null) { e.textContent = txt; }
        return e;
    }
    function selo(nome, tom) { return el("span", "hs-selo hs-tom--" + (tom || "andamento"), nome); }
    var COR_TOM = { andamento: "var(--info-ink)", espera: "var(--warn-ink)", ok: "var(--success-hover)",
                    alerta: "var(--alert-ink)", encerrada: "var(--ink-3)" };

    // ------------------------------------------------------------------ abas
    function abrirAba(nome) {
        gaveta.querySelectorAll(".hs-abas [role=tab]").forEach(function (b) {
            b.setAttribute("aria-selected", b.dataset.aba === nome ? "true" : "false");
        });
        gaveta.querySelectorAll("[data-painel]").forEach(function (p) {
            p.hidden = p.dataset.painel !== nome || !dados;
        });
        if (nome === "auditoria" && atual && !auditoriaCarregada && window.abrirModalAuditoria) {
            auditoriaCarregada = true;
            window.abrirModalAuditoria(atual);
        }
        if (nome === "comentarios" && dados && !pagina && !leitura) { $("hsTexto").focus(); }
        if (nome === "anexos" && atual) { carregarAnexos(); }
    }
    gaveta.querySelector(".hs-abas").addEventListener("click", function (ev) {
        var b = ev.target.closest("[role=tab]");
        if (b) { abrirAba(b.dataset.aba); }
    });

    // --------------------------------------------------------------- preencher
    function preencher(d) {
        $("hsIdent").textContent = "Solicitação " + d.id + " · prontuário " + (d.prontuario || "—");
        $("hsNome").textContent = d.paciente;
        $("hsQuem").textContent = [d.medico, d.convenio, d.marca].filter(Boolean).join(" · ");
        if ($("hsPagina")) { $("hsPagina").href = "/historico/" + encodeURIComponent(d.id); }
        if (pagina) { document.title = d.id + " · " + d.paciente + " · Histórico · SGI"; }

        var etapa = $("hsEtapa"); etapa.replaceChildren(d.etapa_atual ? selo(d.etapa_atual, d.tom_atual) : el("span", "hs-sub", "—"));
        var dur = $("hsDurAtual"); dur.textContent = d.duracao_atual || "—";
        dur.classList.toggle("hs-vermelho", !!d.parada);
        $("hsTotal").textContent = d.tempo_total || "—";

        // Resumo
        $("hsData").textContent = d.data || "—";
        $("hsFone").textContent = d.telefone || "—";
        $("hsEmpresa").textContent = d.empresa || "—";
        $("hsLado").textContent = d.lateralidade || "—";
        $("hsAgenda").textContent = d.agendamento || "—";
        // Data e hora na agenda cirúrgica do MV (aviso da solicitação).
        var cg = d.cirurgia;
        $("hsCirurgia").textContent = cg
            ? cg.dia + (cg.hora ? " às " + cg.hora : "") + (cg.sala ? " · " + cg.sala : "") +
              " · aviso " + cg.aviso + (cg.situacao ? " · " + cg.situacao : "") +
              (cg.atendimento ? " · atendimento " + cg.atendimento : "")
            : "—";
        var procs = $("hsProcs"); procs.replaceChildren();
        (d.procedimentos.length ? d.procedimentos : [{ nome: "Nenhum procedimento cadastrado", cod: "" }]).forEach(function (p) {
            var li = el("li"); li.appendChild(el("span", null, p.nome)); li.appendChild(el("span", "hs-mono hs-sub", p.cod));
            procs.appendChild(li);
        });

        // Orçamentos que saíram desta solicitação, com o botão para abrir.
        var orcs = $("hsOrcs");
        if (orcs) {
            orcs.replaceChildren();
            (d.orcamentos || []).forEach(function (o) {
                var li = el("li");
                var txt = el("span", null, "Nº " + o.numero + " · " + o.valor + " · " + o.data +
                             (o.status !== "Ativo" ? " · " + o.status.toLowerCase() : ""));
                var a = el("a", "btn btn--sm", "Abrir orçamento");
                a.href = "/orcamento/" + encodeURIComponent(o.numero) + "/impressao";
                a.target = "_blank"; a.rel = "noopener";
                li.appendChild(txt); li.appendChild(a);
                orcs.appendChild(li);
            });
            $("hsOrcsCaixa").hidden = !(d.orcamentos || []).length;
        }

        // Etapas
        $("hsQtEtapas").textContent = d.etapas.length || "";
        var lista = $("hsEtapas"); lista.replaceChildren();
        if (!d.etapas.length) { lista.appendChild(el("li", "hs-vazio", "Nenhuma etapa registrada.")); }
        d.etapas.forEach(function (e) {
            var li = el("li", e.atual ? "is-atual" : "");
            li.style.setProperty("--tom", COR_TOM[e.tom] || COR_TOM.andamento);
            var topo = el("div", "hs-etapa-topo");
            var esq = el("span"); esq.appendChild(selo(e.nome, e.tom)); esq.appendChild(el("small", null, e.data));
            topo.appendChild(esq);
            topo.appendChild(el("span", "hs-etapa-dur" + (e.parada ? " hs-vermelho" : ""),
                                e.atual ? "há " + e.duracao : e.duracao));
            li.appendChild(topo);
            if (e.comentarios) {
                var b = el("button", "hs-ver-coms", e.comentarios + " comentário" + (e.comentarios > 1 ? "s" : ""));
                b.type = "button";
                b.addEventListener("click", function () { $("hsFiltroCom").value = e.nome; desenharComs(); abrirAba("comentarios"); });
                li.appendChild(b);
            }
            lista.appendChild(li);
        });

        // Comentários
        $("hsQtComs").textContent = d.comentarios.length || "";
        var filtro = $("hsFiltroCom");
        filtro.replaceChildren(el("option", null, "Todas as etapas")); filtro.options[0].value = "";
        Array.from(new Set(d.comentarios.map(function (c) { return c.etapa; }))).forEach(function (n) {
            var o = el("option", null, n); o.value = n; filtro.appendChild(o);
        });
        $("hsEtapaCom").textContent = d.etapa_atual || "—";
        $("hsComentar").hidden = leitura || !d.etapa_atual_id;
        desenharComs();
        carregarAnexos();
    }

    // ------------------------------------------------------------------ anexos
    var EXT_ICONE = { PDF: "fa-file-pdf", JPG: "fa-file-image", JPEG: "fa-file-image", PNG: "fa-file-image",
                      DOC: "fa-file-word", DOCX: "fa-file-word", XLS: "fa-file-excel", XLSX: "fa-file-excel" };
    function tamanho(b) {
        if (b == null) { return ""; }
        return b < 1024 * 1024 ? Math.max(1, Math.round(b / 1024)) + " KB" : (b / 1024 / 1024).toFixed(1) + " MB";
    }
    var pedidoAnexos = 0;
    function carregarAnexos() {
        if (!atual) { return; }
        var meu = ++pedidoAnexos, id = atual;
        fetch("/listar_anexos/" + encodeURIComponent(id), { headers: { "Accept": "application/json" } })
            .then(function (r) { return r.ok ? r.json() : []; })
            .catch(function () { return null; })
            .then(function (lista) {
                if (meu !== pedidoAnexos || id !== atual) { return; }
                desenharAnexos(lista);
            });
    }
    function desenharAnexos(lista) {
        var ul = $("hsAnexos"); ul.replaceChildren();
        if (lista === null) { ul.appendChild(el("li", "hs-vazio", "Não foi possível carregar os anexos.")); return; }
        $("hsQtAnexos").textContent = lista.length || "";
        $("hsAnxResumo").textContent = lista.length ? lista.length + " documento" + (lista.length > 1 ? "s" : "") : "";
        if (!lista.length) { ul.appendChild(el("li", "hs-vazio", "Nenhum documento anexado ainda.")); return; }
        lista.forEach(function (a) {
            var li = el("li", "hs-anexo" + (a.Existe === false ? " is-falta" : ""));
            var ic = el("i", "fa-solid " + (EXT_ICONE[a.Extensao] || "fa-file")); ic.setAttribute("aria-hidden", "true");
            var ico = el("span", "hs-anexo__ico"); ico.appendChild(ic);
            var meio = el("div", "hs-anexo__meio");
            var nome = el("a", "hs-anexo__nome", a.AnexoNome || a.Arquivo);
            nome.href = "/baixar_anexo/" + encodeURIComponent(a.AnexoSolicitacaoID);
            nome.target = "_blank"; nome.rel = "noopener noreferrer";
            meio.appendChild(nome);
            meio.appendChild(el("span", "hs-sub", [a.TipoAnexoNome || "Sem tipo", a.DataFmt, a.AutorNome,
                                                     a.Existe === false ? "arquivo não encontrado" : tamanho(a.TamanhoBytes)]
                                                    .filter(Boolean).join(" · ")));
            li.appendChild(ico); li.appendChild(meio);
            ul.appendChild(li);
        });
    }
    function anexar() {
        if (!dados || !window.abrirModalAnexos) { return; }
        window.abrirModalAnexos(dados.id, dados.prontuario || "", dados.paciente || "");
    }
    ["hsAnxNovo"].forEach(function (b) { if ($(b)) { $(b).addEventListener("click", anexar); } });
    // O modal não avisa quando fecha: embrulha a função para recarregar a lista
    // (e a auditoria, onde o anexo vira evento).
    if (window.fecharModalAnexos) {
        var fecharAnexosOriginal = window.fecharModalAnexos;
        window.fecharModalAnexos = function () {
            fecharAnexosOriginal.apply(this, arguments);
            if (atual) { auditoriaCarregada = false; carregarAnexos(); }
        };
    }

    function desenharComs() {
        var caixa = $("hsComs"); caixa.replaceChildren();
        var so = $("hsFiltroCom").value;
        var lista = dados.comentarios.filter(function (c) { return !so || c.etapa === so; });
        if (!lista.length) { caixa.appendChild(el("p", "hs-vazio", "Nenhum comentário" + (so ? " nesta etapa." : " ainda."))); return; }
        lista.forEach(function (c) {
            var item = el("div", "hs-com");
            var av = el("span", "hs-com__avatar", c.iniciais); av.style.background = c.cor; av.setAttribute("aria-hidden", "true");
            var corpo = el("div", "hs-com__corpo");
            var topo = el("div", "hs-com__topo");
            topo.appendChild(el("strong", null, c.autor)); topo.appendChild(el("span", null, c.quando)); topo.appendChild(selo(c.etapa, c.tom));
            corpo.appendChild(topo); corpo.appendChild(el("div", "hs-com__texto", c.texto));
            item.appendChild(av); item.appendChild(corpo); caixa.appendChild(item);
        });
    }
    $("hsFiltroCom").addEventListener("change", desenharComs);

    // ---------------------------------------------------------- abrir/fechar
    function carregar(id) {
        $("hsCarregando").hidden = false;
        $("hsCarregando").textContent = "Carregando…";
        gaveta.querySelectorAll("[data-painel]").forEach(function (p) { p.hidden = true; });
        return fetch("/historico/" + encodeURIComponent(id) + "/painel", { headers: { "Accept": "application/json" } })
            .then(function (r) {
                if (/\/login/.test(r.url)) { throw new Error("Sua sessão expirou. Entre novamente."); }
                if (!r.ok) { throw new Error("Não foi possível carregar esta solicitação."); }
                return r.json();
            })
            .then(function (d) {
                if (id !== atual) { return; }         // chegou depois de trocar de linha
                dados = d; preencher(d);
                $("hsCarregando").hidden = true;
                var ativa = gaveta.querySelector(".hs-abas [aria-selected=true]");
                abrirAba(ativa ? ativa.dataset.aba : "etapas");
            })
            .catch(function (err) { $("hsCarregando").textContent = err.message; });
    }

    function abrir(id, linha) {
        atual = String(id); dados = null; auditoriaCarregada = false;
        var aud = $("modal-auditoria"); if (aud) { aud.replaceChildren(); aud.style.display = "none"; }
        if (linhaAtiva) { linhaAtiva.classList.remove("is-sel"); }
        linhaAtiva = linha || null;
        if (linhaAtiva) { linhaAtiva.classList.add("is-sel"); }
        if (fundo) { fundo.hidden = false; }
        gaveta.hidden = false;
        if (!pagina) { document.body.style.overflow = "hidden"; $("hsFechar").focus(); }
        carregar(atual);
    }

    function fechar() {
        if (gaveta.hidden || pagina) { return; }
        gaveta.hidden = true; fundo.hidden = true;
        document.body.style.overflow = "";
        if (linhaAtiva) { linhaAtiva.focus(); }
        atual = null;
    }

    var tabela = $("hsTabela");
    if (tabela) {
        tabela.addEventListener("click", function (ev) {
            var b = ev.target.closest(".hs-linha");
            if (b) { abrir(b.dataset.id, b); }
        });
    }
    if ($("hsFechar")) { $("hsFechar").addEventListener("click", fechar); }
    if (fundo) { fundo.addEventListener("click", fechar); }
    document.addEventListener("keydown", function (ev) {
        // Esc com o modal de anexos aberto fecha só o modal.
        var anx = $("modal-anexos");
        if (ev.key === "Escape" && !(anx && anx.style.display && anx.style.display !== "none")) { fechar(); }
    });
    if (pagina) { abrir(pagina); }

    // Link antigo /historico?abrir=<id> já chega com a gaveta aberta.
    var pedido = new URLSearchParams(location.search).get("abrir");
    if (pedido) {
        var linha = tabela && tabela.querySelector('.hs-linha[data-id="' + CSS.escape(pedido) + '"]');
        abrir(pedido, linha);
    }

    // --------------------------------------------------------------- comentar
    $("hsComentar").addEventListener("submit", function (ev) {
        ev.preventDefault();
        if (leitura) { return; }
        var texto = $("hsTexto").value.trim(), erro = $("hsErroCom");
        erro.hidden = true;
        if (!texto) { erro.textContent = "Escreva o comentário antes de enviar."; erro.hidden = false; return; }
        if (!dados || !dados.etapa_atual_id) { return; }
        var corpo = new FormData();
        corpo.append("comentario_texto", texto);
        corpo.append("status_historico_id", dados.etapa_atual_id);
        var botao = ev.target.querySelector("[type=submit]"); botao.disabled = true;
        fetch("/comentarios/salvar", { method: "POST", body: corpo })
            .then(function (r) { return r.json().catch(function () { return {}; }); })
            .then(function (res) {
                if (!res.success) { throw new Error(res.error || "Não foi possível salvar o comentário."); }
                $("hsTexto").value = ""; $("hsFiltroCom").value = "";
                auditoriaCarregada = false;         // o comentário vira evento de auditoria
                return carregar(atual);
            })
            .catch(function (err) { erro.textContent = err.message; erro.hidden = false; })
            .then(function () { botao.disabled = false; });
    });

})();

/* "Mais filtros": fora da gaveta, porque o histórico de exames não tem gaveta. */
(function () {
    var mais = document.getElementById("hsMais"), caixaMais = document.getElementById("hsMaisFiltros");
    if (mais && caixaMais) {
        mais.addEventListener("click", function () {
            var abrirMais = caixaMais.hidden;
            caixaMais.hidden = !abrirMais;
            mais.setAttribute("aria-expanded", abrirMais ? "true" : "false");
        });
    }
})();

/* Cabeçalho, filtros e nomes das colunas ficam parados; só a lista desce.
   As três faixas são sticky em CSS, mas cada uma precisa saber a altura da
   anterior — e essa altura muda com os KPIs, com "Mais filtros" aberto e com a
   largura da tela. Medir aqui é mais honesto do que chutar um valor fixo. */
(function () {
  const cabecalho = document.querySelector('.page-header');
  const barra = document.querySelector('.hs-barra');
  if (!cabecalho || !barra) return;

  function medir() {
    const alturaCabecalho = cabecalho.offsetHeight;
    const raiz = document.documentElement.style;
    raiz.setProperty('--hs-topo', alturaCabecalho + 'px');
    raiz.setProperty('--hs-topo-2', (alturaCabecalho + barra.offsetHeight) + 'px');
  }

  medir();
  window.addEventListener('resize', medir);
  // "Mais filtros" abre e fecha a barra; o ResizeObserver pega isso e qualquer
  // outra mudança de altura sem precisar de gancho em cada botão.
  if (window.ResizeObserver) {
    const observador = new ResizeObserver(medir);
    observador.observe(cabecalho);
    observador.observe(barra);
  }
})();

/* Busca dinâmica: a lista se refaz conforme se digita, sem Enter e sem
   recarregar a página.

   Busca a MESMA URL da tela e troca só o miolo de #hsTabela. Fazer assim, em
   vez de criar um endpoint novo, garante que filtro, permissão, modo de
   trabalho e paginação continuem sendo decididos num lugar só — o servidor.
   O elemento #hsTabela é preservado porque é nele que está o clique delegado
   das linhas; recriá-lo levaria o ouvinte junto. */
(function () {
  const form = document.getElementById('hsFiltros');
  const tabela = document.getElementById('hsTabela');
  if (!form || !tabela) return;
  const campo = form.querySelector('input[name="busca"]');
  if (!campo) return;

  const contagem = form.querySelector('.hs-contagem');
  let timer = null;
  let pedido = 0;

  function urlAtual() {
    const dados = new FormData(form);
    const params = new URLSearchParams();
    for (const [chave, valor] of dados.entries()) {
      if (String(valor).trim() !== '') params.append(chave, valor);
    }
    return form.getAttribute('action') + '?' + params.toString();
  }

  // Tudo o que depende do recorte, e não só a tabela: sem isto os cartões
  // seguiam com os números antigos, e os links de período e dos cartões,
  // montados com os filtros antigos, perdiam o médico ou o convênio escolhido.
  function aplicar(doc) {
    const nova = doc.getElementById('hsTabela');
    if (nova) {
      tabela.innerHTML = nova.innerHTML;
      tabela.className = nova.className;
    }
    const novaContagem = doc.querySelector('.hs-contagem');
    if (contagem && novaContagem) contagem.textContent = novaContagem.textContent;
    // Indicadores, barra de situação, períodos, filtros (as opções e as
    // contagens mudam com o recorte), chips e links de exportar.
    ['#hsKpis', '#hsSituacao', '.hs-periodo', '#hsOcultos', '#hsFacetas', '#hsFacetasMais', '#hsChips', '.exportar']
      .forEach(function (seletor) {
        const atual = document.querySelector(seletor), novo = doc.querySelector(seletor);
        if (atual && novo) atual.innerHTML = novo.innerHTML;
      });
    ['ordem', 'data_ini', 'data_fim'].forEach(function (nome) {
      const c = form.querySelector('[name="' + nome + '"]'), n = doc.querySelector('#hsFiltros [name="' + nome + '"]');
      if (c && n) c.value = n.value;
    });
    const nb = doc.querySelector('#hsFiltros input[name="busca"]');
    if (nb && document.activeElement !== campo) campo.value = nb.value;
    if (window.filtroMulti) window.filtroMulti.iniciar();
  }

  function navegar(url) {
    const meu = ++pedido;
    tabela.classList.add('is-buscando');
    return fetch(url, { headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) { return r.ok ? r.text() : Promise.reject(); })
      .then(function (t) {
        if (meu !== pedido) return;
        aplicar(new DOMParser().parseFromString(t, 'text/html'));
        history.replaceState(null, '', url);
      })
      .catch(function () { if (meu === pedido) window.location.href = url; })
      .finally(function () { if (meu === pedido) tabela.classList.remove('is-buscando'); });
  }

  // Cartões, barra de situação, períodos e chips: trocam o recorte sem recarregar.
  document.addEventListener('click', function (ev) {
    const a = ev.target.closest('a.js-hs-nav');
    if (!a || ev.ctrlKey || ev.metaKey || ev.shiftKey) return;
    ev.preventDefault();
    clearTimeout(timer);
    navegar(a.href);
  });

  async function buscar() {
    const url = urlAtual();
    const meu = ++pedido;
    tabela.classList.add('is-buscando');
    try {
      const resp = await fetch(url, { headers: { 'X-Requested-With': 'fetch' } });
      if (!resp.ok) return;
      const texto = await resp.text();
      // Resposta fora de ordem: só a mais recente vale. Sem isto, digitar
      // rápido faz a lista piscar entre resultados antigos.
      if (meu !== pedido) return;

      aplicar(new DOMParser().parseFromString(texto, 'text/html'));

      // Mantém a URL em dia para F5 e para compartilhar o link.
      history.replaceState(null, '', url);
    } catch (e) {
      /* rede caiu: deixa a lista como está, em vez de esvaziar a tela */
    } finally {
      if (meu === pedido) tabela.classList.remove('is-buscando');
    }
  }

  campo.addEventListener('input', function () {
    clearTimeout(timer);
    // 300ms: tempo de quem digita um nome inteiro sem disparar uma busca por
    // letra, e curto o bastante para não parecer travado.
    timer = setTimeout(buscar, 300);
  });

  // Enter não recarrega mais a página: já está tudo em tela.
  campo.addEventListener('keydown', function (ev) {
    if (ev.key === 'Enter') { ev.preventDefault(); clearTimeout(timer); buscar(); }
  });

  // Trocar médico, convênio ou etapa também atualiza na hora.
  form.addEventListener('change', function (ev) {
    if (ev.target.name && ev.target.name !== 'busca') { clearTimeout(timer); buscar(); }
  });

  // Paginação dentro da lista trocada: segue sem recarregar a página.
  tabela.addEventListener('click', function (ev) {
    const link = ev.target.closest('.hs-paginas a');
    if (!link) return;
    ev.preventDefault();
    navegar(link.href).then(function () { window.scrollTo({ top: 0, behavior: 'smooth' }); });
  });
})();
