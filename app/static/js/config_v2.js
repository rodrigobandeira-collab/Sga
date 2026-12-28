/* =============================================================================
   Configurações por seções (configuracoes_v2.html)
   Navegação lateral, painel do usuário com vínculos, grade perfis × módulos,
   profissionais, status e transições, etapas por tela e menus.
   Criar/editar via modais continua nos config_*.js de antes; aqui só o novo.
   Texto vindo do servidor entra sempre por textContent.
============================================================================= */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var MODULOS = [];
  try { MODULOS = JSON.parse($("cfModulos").textContent || "[]"); } catch (e) { /* sem lista */ }
  var ROTULO = {}; MODULOS.forEach(function (m) { ROTULO[m[0]] = m[1]; });

  function el(tag, cls, txt) {
    var e = document.createElement(tag);
    if (cls) { e.className = cls; }
    if (txt != null) { e.textContent = txt; }
    return e;
  }
  function botao(cls, txt, rotulo) {
    var b = el("button", cls, txt); b.type = "button";
    if (rotulo) { b.setAttribute("aria-label", rotulo); b.title = rotulo; }
    return b;
  }
  function icone(nome) { var i = el("i", "fa-solid " + nome); i.setAttribute("aria-hidden", "true"); return i; }
  async function json(url, opts) {
    var r = await fetch(url, opts);
    if (/\/login/.test(r.url)) { throw new Error("Sua sessão expirou. Entre novamente."); }
    var d = await r.json().catch(function () { return {}; });
    if (!r.ok || d.success === false) { throw new Error(d.error || "Não foi possível concluir."); }
    return d;
  }
  function enviar(url, metodo, corpo) {
    return json(url, { method: metodo, headers: { "Content-Type": "application/json" }, body: JSON.stringify(corpo || {}) });
  }
  function avisar(tom, titulo) { if (window.notificar) { window.notificar({ tom: tom, titulo: titulo }); } }
  function contagemNav(chave, n) {
    var s = $("cfQt-" + chave); if (!s) { return; }
    s.textContent = String(n); s.hidden = false;
  }

  // ============================================================ navegação
  var carregado = {};
  function abrirSecao(id) {
    var sec = $("sec-" + id) || $("sec-usuarios");
    id = sec.id.replace("sec-", "");
    document.querySelectorAll(".cf-secao").forEach(function (s) { s.hidden = s !== sec; });
    document.querySelectorAll(".cf-nav [data-secao]").forEach(function (a) {
      var on = a.dataset.secao === id;
      a.classList.toggle("is-on", on);
      if (on) { a.setAttribute("aria-current", "page"); } else { a.removeAttribute("aria-current"); }
    });
    document.querySelectorAll(".cf-acao").forEach(function (b) { b.hidden = b.dataset.secao !== id; });
    $("cfGrupo").textContent = sec.dataset.grupo || "";
    $("cfTitulo").textContent = sec.dataset.titulo || "";
    $("cfDesc").textContent = sec.dataset.desc || "";
    document.title = (sec.dataset.titulo || "Configurações") + " · Configurações · SGI";
    if (!carregado[id]) {
      carregado[id] = true;
      if (id === "fluxo") { carregarFluxo(); clicar("tab-fluxo-status"); }
      if (id === "etapas") { carregarEtapas(); }
      if (id === "menus") { carregarMenus(); clicar("tab-telas"); }
    }
  }
  function clicar(id) { var b = $(id); if (b) { b.click(); } }
  window.addEventListener("hashchange", function () { abrirSecao(location.hash.slice(1)); });

  // ============================================================ usuários
  var linhaAtiva = null, vincAoAbrir = null;
  var VINC = [["cfVincOrientador", "orientador"], ["cfVincAutorizador", "autorizador"], ["cfVincMedico", "medico"]];

  // ---- secretária de médico: vários médicos no lugar do médico único
  function ehSecretaria() {
    var opt = $("perfilUsuario").selectedOptions[0];
    var nome = (opt && opt.value ? opt.textContent : "").trim().toLowerCase()
      .normalize("NFD").replace(/[\u0300-\u036f]/g, "");
    return nome === "secretaria";
  }
  function caixasSec() { return Array.prototype.slice.call(document.querySelectorAll("#cfVincSecLista input[type=checkbox]")); }
  function codsSec() { return caixasSec().filter(function (c) { return c.checked; }).map(function (c) { return c.value; }); }
  function contarSec() {
    var n = codsSec().length, q = $("cfVincSecQtd");
    if (q) { q.textContent = n ? "· " + n + " marcado" + (n > 1 ? "s" : "") : ""; }
  }
  function filtrarSec() {
    var t = (($("cfVincSecBusca") || {}).value || "").trim().toLowerCase();
    document.querySelectorAll("#cfVincSecLista label[data-nome]").forEach(function (l) {
      var marcado = l.querySelector("input").checked;   // marcado nunca some
      l.style.display = !t || marcado || l.dataset.nome.indexOf(t) >= 0 ? "" : "none";
    });
  }
  function mostrarSecretaria() {
    if (!$("cfVincSec")) { return; }
    var sec = ehSecretaria();
    $("cfVincSec").hidden = !sec; $("cfVincSecRot").hidden = !sec;
    $("cfVincMedico").hidden = sec; $("cfVincMedicoRot").hidden = sec;
  }
  function carregarSec(lista, habilitar) {
    caixasSec().forEach(function (c) { c.checked = lista.indexOf(c.value) >= 0; c.disabled = !habilitar; });
    if ($("cfVincSecBusca")) { $("cfVincSecBusca").value = ""; }
    contarSec(); filtrarSec();
  }

  function mostrarPainel(sim) {
    $("cfPainelVazio").hidden = sim;
    if (!sim && linhaAtiva) { linhaAtiva.classList.remove("is-sel"); linhaAtiva = null; }
  }
  function mostrarPerfil() {
    var opt = $("perfilUsuario").selectedOptions[0];
    var ve = $("cfPerfilVe"), marcas = $("cfPerfilMarcas");
    ve.replaceChildren(); marcas.replaceChildren();
    if (!opt || !opt.value) { ve.textContent = "Vê: escolha um perfil."; marcas.textContent = ""; return; }
    var mods = (opt.dataset.modulos || "").split(",").filter(Boolean);
    ve.append("Vê: ");
    ve.appendChild(el("strong", null, mods.length ? mods.map(function (m) { return ROTULO[m] || m; }).join(", ") : "nenhuma tela — o perfil não tem módulos"));
    ve.classList.toggle("cf-vermelho", !mods.length);
    marcas.append("Marcas do perfil: ");
    marcas.appendChild(el("strong", null, opt.dataset.marcas || "—"));
    // Cirurgias/Exames do perfil (config_usuarios.js). Fica aqui porque este é
    // o ponto por onde o perfil é definido, tanto ao abrir quanto ao trocar.
    if (window.__acessoPerfilRecarregar) { window.__acessoPerfilRecarregar(); }
    mostrarSecretaria();
  }
  function cabecalhoPainel(nome, email, ini, cor) {
    $("tituloModalUsuario").textContent = nome;
    $("cfPainelEmail").textContent = email;
    var av = $("cfPainelAvatar");
    av.textContent = ini; av.className = "cf-avatar cf-avatar--g cf-cor--" + cor;
  }
  function modoSenha(aberta, focar) {
    $("cfSenhaFechada").hidden = aberta;
    $("senhaUsuario").hidden = !aberta;
    $("hintSenhaUsuario").hidden = !aberta;
    if (aberta && focar) { $("senhaUsuario").focus(); }
  }

  function ligarUsuarios() {
    var tabela = $("cfTabelaUsu");
    if (!tabela) { return; }
    var originais = {
      abrir: window.abrirModalUsuario, editar: window.editarUsuario,
      fechar: window.fecharModalUsuario, salvar: window.salvarUsuario
    };

    window.abrirModalUsuario = function () {
      if (linhaAtiva) { linhaAtiva.classList.remove("is-sel"); linhaAtiva = null; }
      originais.abrir();
      cabecalhoPainel("Novo usuário", "Preencha os dados e salve.", "+", 0);
      // Já dá para ligar ao criar: os vínculos vão logo depois que o usuário é gravado.
      VINC.forEach(function (v) { $(v[0]).value = ""; $(v[0]).disabled = false; });
      carregarSec([], true);
      $("cfVincDica").textContent = "Ligado a um médico, o usuário vê só as solicitações dele no Histórico. O vínculo é gravado junto com o usuário.";
      $("cfDesativarUsu").hidden = true;
      $("hintLoginUsuario").hidden = false;
      modoSenha(true);
      vincAoAbrir = { orientador: "", autorizador: "", medico: "", medicos: [] };
      mostrarPainel(true); mostrarPerfil();
      $("nomeUsuario").focus();
    };
    window.fecharModalUsuario = function () {
      originais.fechar();
      mostrarPainel(false);
    };
    window.salvarUsuario = async function (ev) {
      ev.preventDefault();
      var id = $("usuarioId").value;
      // Usuário novo: o original grava e chama isto com o ID novo, antes de recarregar.
      window.__vinculosDoNovoUsuario = id ? null : function (novoId) { return salvarVinculos(String(novoId), true); };
      if (id && vincAoAbrir) {
        if (!(await salvarVinculos(id, false))) { return; }
      }
      try { sessionStorage.setItem("cfUsuarioSel", id || ""); } catch (e) { /* sem storage */ }
      return originais.salvar(ev);
    };

    async function salvarVinculos(id, criado) {
      if (!vincAoAbrir) { return true; }
      {
        try {
          for (var i = 0; i < VINC.length; i++) {
            var campo = $(VINC[i][0]), tipo = VINC[i][1], novo = campo.value;
            // Secretária: os médicos vão juntos, logo abaixo.
            if (tipo === "medico" && ehSecretaria()) { continue; }
            if (novo === vincAoAbrir[tipo]) { continue; }
            var base = "/configuracoes/vinculo_" + tipo;
            if (!novo) { await enviar(base + "/remover", "POST", { UsuarioID: parseInt(id, 10) }); }
            else if (tipo === "medico") {
              var r = await enviar(base, "POST", { UsuarioID: parseInt(id, 10), MedicoCod: novo });
              // Nome do médico que não aparece em nenhuma solicitação: o vínculo
              // salva, mas o Histórico dele vai abrir vazio — melhor saber agora.
              if (r.aviso) { alert(r.aviso); }
            }
            else { await enviar(base, "POST", { UsuarioID: parseInt(id, 10), DestinoID: parseInt(novo, 10) }); }
          }
          if (ehSecretaria()) {
            var cods = codsSec();
            if (cods.slice().sort().join(",") !== (vincAoAbrir.medicos || []).slice().sort().join(",")) {
              var rs = await enviar("/configuracoes/vinculo_secretaria", "POST",
                                    { UsuarioID: parseInt(id, 10), MedicoCods: cods });
              if (rs.aviso) { alert(rs.aviso); }
            }
          }
        } catch (err) {
          alert((criado ? "O usuário foi criado, mas o vínculo não foi salvo: abra o usuário e ligue de novo. "
                      : "Não foi possível salvar o vínculo. ") + err.message);
          return false;
        }
      }
      if (criado) { try { sessionStorage.setItem("cfUsuarioSel", id); } catch (e) { /* sem storage */ } }
      return true;
    }

    async function selecionar(b) {
      if (linhaAtiva) { linhaAtiva.classList.remove("is-sel"); }
      linhaAtiva = b; b.classList.add("is-sel");
      await originais.editar(b.dataset.id);
      cabecalhoPainel(b.dataset.nome, b.dataset.email || "Sem e-mail", b.dataset.ini, b.dataset.cor);
      vincAoAbrir = { orientador: b.dataset.orientador || "", autorizador: b.dataset.autorizador || "", medico: b.dataset.medico || "",
                      medicos: (b.dataset.medicos || "").split(",").filter(Boolean) };
      VINC.forEach(function (v) { $(v[0]).disabled = false; $(v[0]).value = vincAoAbrir[v[1]]; });
      carregarSec(vincAoAbrir.medicos, true);
      $("cfVincDica").textContent = "Tudo do usuário num lugar só. Ligado a um médico, o usuário vê só as solicitações dele no Histórico.";
      $("hintLoginUsuario").hidden = true;
      // Quem ainda não tem senha local precisa ganhar uma: o campo já abre.
      modoSenha($("senhaUsuario").dataset.tinhaSenha !== "1");
      var des = $("cfDesativarUsu"); des.hidden = false;
      des.onclick = function () { window.desativarUsuario(b.dataset.id); };
      mostrarPainel(true); mostrarPerfil();
    }
    if ($("cfVincSecLista")) {
      $("cfVincSecLista").addEventListener("change", contarSec);
      $("cfVincSecBusca").addEventListener("input", filtrarSec);
    }
    tabela.addEventListener("click", function (ev) {
      var b = ev.target.closest(".cf-linha[data-id]");
      if (b) { selecionar(b); }
    });
    $("cfRedefinir").addEventListener("click", function () { modoSenha(true, true); });
    $("perfilUsuario").addEventListener("change", mostrarPerfil);

    // Busca e filtro por perfil.
    var linhas = Array.prototype.slice.call(tabela.querySelectorAll(".cf-linha[data-id]"));
    var cont = $("cfContUsu"), inativos = parseInt(cont.dataset.inativos || "0", 10);
    function filtrar() {
      var t = $("cfBuscaUsu").value.trim().toLowerCase(), p = $("cfFiltroPerfil").value, n = 0;
      linhas.forEach(function (l) {
        var ok = (!t || l.textContent.toLowerCase().indexOf(t) >= 0) && (!p || l.dataset.perfil === p);
        l.hidden = !ok; if (ok) { n++; }
      });
      $("cfVazioUsu").hidden = n > 0 || !linhas.length;
      var total = linhas.length;
      cont.textContent = n === total
        ? total + " usuário" + (total !== 1 ? "s" : "") + " ativo" + (total !== 1 ? "s" : "") +
          (inativos ? " · " + inativos + " desativado" + (inativos !== 1 ? "s" : "") : "")
        : "Mostrando " + n + " de " + total;
    }
    $("cfBuscaUsu").addEventListener("input", filtrar);
    $("cfFiltroPerfil").addEventListener("change", filtrar);

    // Como no artboard, o painel já abre com um usuário: o último salvo, ou o primeiro.
    var sel = null;
    try { sel = sessionStorage.getItem("cfUsuarioSel"); sessionStorage.removeItem("cfUsuarioSel"); } catch (e) { /* sem storage */ }
    var alvo = (sel && tabela.querySelector('.cf-linha[data-id="' + CSS.escape(sel) + '"]')) || linhas[0];
    if (alvo) { selecionar(alvo); }
  }

  // ============================================================ perfis
  function ligarPerfis() {
    document.querySelectorAll(".cf-matriz").forEach(function (t) {
      t.addEventListener("click", async function (ev) {
        var chave = ev.target.closest(".cf-chave");
        if (!chave || chave.disabled) { return; }
        var tr = chave.closest("tr"), id = tr.dataset.perfil;
        var ligar = chave.getAttribute("aria-checked") !== "true";
        chave.setAttribute("aria-checked", ligar ? "true" : "false");
        tr.querySelectorAll(".cf-chave").forEach(function (c) { c.disabled = true; });
        try {
          var p = (await json("/configuracoes/perfil/" + id)).perfil || {};
          // Módulos que o banco tem e a grade não mostra ficam como estão.
          var mods = new Set(p.Modulos || []);
          if (ligar) { mods.add(chave.dataset.modulo); } else { mods.delete(chave.dataset.modulo); }
          await enviar("/configuracoes/perfil/" + id, "PUT",
            { PerfilNome: p.PerfilNome, Modulos: Array.from(mods), Marcas: p.Marcas || [] });
          var n = tr.querySelectorAll('.cf-chave[aria-checked="true"]').length;
          var sub = tr.querySelector("th small:not(.cf-matriz__marcas)");
          if (sub) {
            sub.classList.toggle("cf-vermelho", !n);
            sub.textContent = sub.textContent.replace(/ · sem módulos$/, "") + (n ? "" : " · sem módulos");
          }
          var opt = document.querySelector('#perfilUsuario option[value="' + id + '"]');
          if (opt) { opt.dataset.modulos = Array.from(mods).join(","); mostrarPerfil(); }
          avisar("ok", (ROTULO[chave.dataset.modulo] || chave.dataset.modulo) + (ligar ? " liberado" : " retirado") + " para " + p.PerfilNome);
        } catch (err) {
          chave.setAttribute("aria-checked", ligar ? "false" : "true");
          alert("Não foi possível salvar o perfil. " + err.message);
        } finally {
          tr.querySelectorAll(".cf-chave").forEach(function (c) { c.disabled = false; });
        }
      });
    });

    // O salvar do modal antigo mandava só nome e módulos: a rota apagava as
    // marcas do perfil. Aqui as marcas atuais vão junto.
    window.salvarPerfil = async function (ev) {
      ev.preventDefault();
      var id = $("perfilId").value, nome = $("nomePerfil").value.trim();
      var modulos = Array.from(document.querySelectorAll("input[name='modulosPerfil']:checked")).map(function (c) { return c.value; });
      if (!nome) { alert("Informe o nome do perfil."); return; }
      try {
        var marcas = [];
        if (id) { marcas = ((await json("/configuracoes/perfil/" + id)).perfil || {}).Marcas || []; }
        await enviar(id ? "/configuracoes/perfil/" + id : "/configuracoes/perfil", id ? "PUT" : "POST",
          { PerfilNome: nome, Modulos: modulos, Marcas: marcas });
        location.hash = "perfis"; location.reload();
      } catch (err) { alert("Não foi possível salvar o perfil. " + err.message); }
    };
  }

  // ============================================================ profissionais
  function ligarProfissionais() {
    var atual = "orientadores";
    var ACAO = { orientadores: ["Novo orientador", "abrirModalOrientador"], autorizadores: ["Novo autorizador", "abrirModalAutorizador"], medicos: ["Novo médico", "abrirModalMedico"] };
    var novo = $("cfNovoProf");
    novo.addEventListener("click", function () { var f = window[ACAO[atual][1]]; if (f) { f(); } });
    document.querySelectorAll("[data-prof]").forEach(function (b) {
      b.addEventListener("click", function () {
        atual = b.dataset.prof;
        document.querySelectorAll("[data-prof]").forEach(function (x) {
          x.classList.toggle("is-on", x === b); x.setAttribute("aria-pressed", x === b ? "true" : "false");
        });
        document.querySelectorAll("[data-lista-prof]").forEach(function (l) { l.hidden = l.dataset.listaProf !== atual; });
        novo.textContent = ACAO[atual][0];
      });
    });
    $("cfBuscaProf").addEventListener("input", function (ev) {
      var t = ev.target.value.trim().toLowerCase();
      document.querySelectorAll("[data-lista-prof] .cf-linha").forEach(function (l) {
        l.hidden = !!t && l.textContent.toLowerCase().indexOf(t) < 0;
      });
    });
  }

  // ============================================================ status e transições
  // Grupos pelo mesmo tom do Histórico (a categoria no banco está vazia).
  var TOM = {
    ok: [9, 12, 15, 19, 20, 21, 27, 32], espera: [4, 6, 7, 13, 22, 23, 25, 26, 28, 30, 31, 33, 34, 35, 38, 39],
    alerta: [8, 10, 11, 18, 36, 40], encerrada: [16, 17, 24, 37]
  };
  var GRUPO = [["andamento", "Em andamento"], ["espera", "Em espera"], ["ok", "Concluídas"], ["alerta", "Problema"], ["encerrada", "Encerradas"]];
  var NOME_GRUPO = {}; GRUPO.forEach(function (g) { NOME_GRUPO[g[0]] = g[1]; });
  function tomDe(id) { for (var t in TOM) { if (TOM[t].indexOf(+id) >= 0) { return t; } } return "andamento"; }
  // modo: o fluxo é separado entre Cirurgias e Exames (app/utils/fluxo.py).
  // Tudo nesta seção — listar, incluir, remover — vale só para o modo aberto.
  var fx = { status: [], trans: {}, telas: {}, sel: null, modo: "cirurgia" };

  // Ponto de entrada do alternador Cirurgias/Exames (fim do arquivo).
  window.trocarModoFluxoV2 = function (novo) {
    if (novo !== "cirurgia" && novo !== "exames") { return; }
    fx.modo = novo;
    fx.sel = null;              // o status aberto é do outro fluxo
    carregarFluxo();
  };

  async function carregarFluxo() {
    try {
      var r = await Promise.all([json("/configuracoes/fluxo_status?modo=" + encodeURIComponent(fx.modo)),
                                 json("/configuracoes/etapas_tela").catch(function () { return {}; })]);
      fx.status = r[0].status || []; fx.trans = r[0].transicoes || {};
      // StatusCategoria vem junto: é o que diz se a etapa é de um módulo ou
      // dos dois, e é editável no detalhe (ver seletorModulo).
      fx.categoria = {};
      fx.status.forEach(function (s) { fx.categoria[s.StatusID] = (s.StatusCategoria || "").toLowerCase(); });
      fx.telas = {};
      (r[1].etapas || []).forEach(function (e) { fx.telas[e.StatusID] = (fx.telas[e.StatusID] || 0) + 1; });
      contagemNav("fluxo", fx.status.length);
      $("fxBusca").placeholder = "Buscar status (" + fx.status.length + ")";
      if (!fx.sel && fx.status.length) { fx.sel = fx.status[0].StatusID; }
      desenharListaFluxo(); desenharDetalheFluxo();
    } catch (err) { $("fxLista").replaceChildren(el("p", "cf-vazio", err.message)); }
  }
  function ehInativo(id) {
    var s = fx.status.find(function (x) { return String(x.StatusID) === String(id); });
    return !!s && s.Ativo !== null && s.Ativo !== undefined && Number(s.Ativo) === 0;
  }
  function nomeStatus(id) { var s = fx.status.find(function (x) { return String(x.StatusID) === String(id); }); return s ? s.StatusNome : "Status " + id; }
  function desenharListaFluxo() {
    var t = $("fxBusca").value.trim().toLowerCase(), caixa = $("fxLista");
    caixa.replaceChildren();
    GRUPO.forEach(function (g) {
      var itens = fx.status.filter(function (s) { return tomDe(s.StatusID) === g[0] && (!t || s.StatusNome.toLowerCase().indexOf(t) >= 0); });
      if (!itens.length) { return; }
      caixa.appendChild(el("span", "cf-fluxo__grupo", g[1]));
      itens.forEach(function (s) {
        var on = String(s.StatusID) === String(fx.sel);
        var b = botao("cf-fluxo__item" + (on ? " is-on" : ""));
        if (on) { b.setAttribute("aria-current", "true"); }
        var inativo = ehInativo(s.StatusID);
        if (inativo) { b.style.opacity = "0.55"; b.title = "Desativado: não aparece nas telas nem recebe guias"; }
        b.appendChild(el("span", null, s.StatusNome));
        var n = (fx.trans[s.StatusID] || []).length;
        b.appendChild(el("small", null, inativo ? "desativado" : n + " destino" + (n !== 1 ? "s" : "")));
        b.addEventListener("click", function () { fx.sel = s.StatusID; desenharListaFluxo(); desenharDetalheFluxo(); });
        caixa.appendChild(b);
      });
    });
    if (!caixa.children.length) { caixa.appendChild(el("p", "cf-vazio", "Nenhum status com esse nome.")); }
  }
  function blocoStatus(id, removivel) {
    var c = el("span", "cf-bloco-status cf-tom--" + tomDe(id));
    c.appendChild(el("span", null, nomeStatus(id) + (ehInativo(id) ? " (desativado)" : "")));
    if (ehInativo(id)) { c.style.opacity = "0.55"; }
    if (removivel) {
      var x = botao("cf-bloco-status__x", "×", "Tirar " + nomeStatus(id) + " dos destinos");
      x.addEventListener("click", async function () {
        try {
          await json("/configuracoes/fluxo_status/transicao?StatusOrigemID=" + fx.sel +
                     "&StatusDestinoID=" + id + "&modo=" + encodeURIComponent(fx.modo), { method: "DELETE" });
          fx.trans[fx.sel] = (fx.trans[fx.sel] || []).filter(function (d) { return String(d) !== String(id); });
          desenharListaFluxo(); desenharDetalheFluxo();
        } catch (err) { alert("Não foi possível remover. " + err.message); }
      });
      c.appendChild(x);
    }
    return c;
  }
  function desenharDetalheFluxo() {
    var caixa = $("fxDetalhe"); caixa.replaceChildren();
    if (!fx.sel) { caixa.appendChild(el("p", "cf-vazio", "Escolha um status à esquerda.")); return; }
    var id = fx.sel, para = fx.trans[id] || [];
    var de = Object.keys(fx.trans).filter(function (o) { return (fx.trans[o] || []).map(String).indexOf(String(id)) >= 0; });

    var topo = el("div", "cf-fluxo__topo");
    var quem = el("div", "cf-fluxo__quem");
    quem.appendChild(el("span", "cf-chip cf-tom--" + tomDe(id), nomeStatus(id)));
    var nt = fx.telas[id] || 0;
    quem.appendChild(el("span", "cf-fraco", "grupo " + NOME_GRUPO[tomDe(id)].toLowerCase() + " · " +
      (nt ? "usado em " + nt + " tela" + (nt !== 1 ? "s" : "") : "não aparece em nenhuma tela")));
    topo.appendChild(quem);
    var ren = botao("link-btn", "Renomear");
    ren.addEventListener("click", function () { if (window.abrirModalStatusEditar) { window.abrirModalStatusEditar(id); } });
    topo.appendChild(ren);
    // Desativar: some das abas e do "Enviar para"; o servidor só deixa sem
    // guia parada na etapa (/configuracoes/status/<id>/ativo).
    var inativo = ehInativo(id);
    var tg = botao(inativo ? "link-btn" : "link-btn cf-vermelho", inativo ? "Reativar" : "Desativar");
    tg.style.marginLeft = "12px";
    tg.addEventListener("click", async function () {
      var nome = nomeStatus(id);
      var pergunta = inativo
        ? { titulo: "Reativar '" + nome + "'?", texto: "Volta a aparecer nas telas em que está configurado e como destino do fluxo.", ok: "Reativar" }
        : { titulo: "Desativar '" + nome + "'?", texto: "Some das abas das telas e das opções de \"Enviar para\". Nada é apagado: dá para reativar depois.", ok: "Desativar", perigo: true };
      var ok = window.confirmar ? await window.confirmar(pergunta) : confirm(pergunta.titulo + "\n\n" + pergunta.texto);
      if (!ok) { return; }
      try {
        await enviar("/configuracoes/status/" + id + "/ativo", "POST", { ativo: inativo });
        var s = fx.status.find(function (x) { return String(x.StatusID) === String(id); });
        if (s) { s.Ativo = inativo ? 1 : 0; }
        avisar("ok", inativo ? "Status reativado." : "Status desativado.");
        desenharListaFluxo(); desenharDetalheFluxo();
      } catch (err) { alert(err.message); }
    });
    topo.appendChild(tg);
    caixa.appendChild(topo);
    if (inativo) {
      caixa.appendChild(el("p", "cf-nota cf-vermelho",
        "Desativado: não aparece nas abas das telas e nenhuma guia pode ser enviada para cá."));
    }
    caixa.appendChild(seletorModulo(id));

    var grade = el("div", "cf-fluxo__grade");
    var colDe = el("div", "cf-fluxo__col"); colDe.appendChild(el("span", "cf-rotulo", "Chega de"));
    if (de.length) { de.forEach(function (o) { colDe.appendChild(blocoStatus(o, false)); }); }
    else { colDe.appendChild(el("span", "cf-fraco", "Nenhum status leva até aqui.")); }
    var seta = el("span", "cf-fluxo__seta", "→"); seta.setAttribute("aria-hidden", "true");
    var colPara = el("div", "cf-fluxo__col"); colPara.appendChild(el("span", "cf-rotulo", "Pode seguir para"));
    if (para.length) { para.forEach(function (d) { colPara.appendChild(blocoStatus(d, true)); }); }
    else { colPara.appendChild(el("span", "cf-fraco", "Nenhum destino: a solicitação para aqui.")); }

    // "+ Incluir destino" vira a lista de status ao clicar.
    var incluir = botao("cf-incluir", "+ Incluir destino");
    var escolha = el("select", "cf-campo cf-incluir-sel"); escolha.hidden = true;
    escolha.setAttribute("aria-label", "Status de destino");
    escolha.appendChild(el("option", null, "Escolha o destino…")); escolha.options[0].value = "";
    fx.status.filter(function (s) { return String(s.StatusID) !== String(id) && !ehInativo(s.StatusID) && para.map(String).indexOf(String(s.StatusID)) < 0; })
      .forEach(function (s) { var o = el("option", null, s.StatusNome); o.value = s.StatusID; escolha.appendChild(o); });
    incluir.addEventListener("click", function () { incluir.hidden = true; escolha.hidden = false; escolha.focus(); });
    escolha.addEventListener("blur", function () { if (!escolha.value) { escolha.hidden = true; incluir.hidden = false; } });
    escolha.addEventListener("change", async function () {
      if (!escolha.value) { return; }
      try {
        await enviar("/configuracoes/fluxo_status/transicao", "POST",
                     { StatusOrigemID: +id, StatusDestinoID: +escolha.value, modo: fx.modo });
        (fx.trans[id] = fx.trans[id] || []).push(+escolha.value);
        desenharListaFluxo(); desenharDetalheFluxo();
      } catch (err) { alert("Não foi possível incluir. " + err.message); escolha.value = ""; }
    });
    colPara.appendChild(incluir); colPara.appendChild(escolha);

    grade.appendChild(colDe); grade.appendChild(seta); grade.appendChild(colPara);
    caixa.appendChild(grade);
    caixa.appendChild(el("p", "cf-nota", "Um status por vez: de onde chega e para onde pode ir. O × tira o destino na hora."));
  }
  function ligarFluxo() {
    $("fxBusca").addEventListener("input", desenharListaFluxo);
    // Novo status / renomear usam o modal antigo; depois de salvar, recarrega.
    var salvarOriginal = window.salvarStatus;
    if (salvarOriginal) {
      window.salvarStatus = async function () {
        var r = await salvarOriginal.apply(this, arguments);
        setTimeout(carregarFluxo, 600);
        return r;
      };
    }
  }

  // ============================================================ etapas por tela
  var et = { tela: null, telas: [], todos: [], lista: [], porTela: {}, timer: null };
  async function carregarEtapas(tela) {
    try {
      // Sem ?tela o servidor devolve as etapas de todas as telas: dá o total
      // de cada chip e a lista da tela escolhida numa ida só.
      var d = await json("/configuracoes/etapas_tela");
      et.telas = d.telas || []; et.todos = d.todos_status || [];
      et.porTela = {};
      (d.etapas || []).forEach(function (e) { (et.porTela[e.Tela] = et.porTela[e.Tela] || []).push(e); });
      contagemNav("etapas", et.telas.length);
      et.tela = tela || et.tela || (et.telas[0] && et.telas[0].id);
      if (!et.tela) { return; }
      et.lista = (et.porTela[et.tela] || []).slice().sort(function (a, b) { return a.Ordem - b.Ordem; })
        .map(function (e) { return { id: e.StatusID, nome: e.StatusNome }; });
      desenharEtapas();
    } catch (err) { $("etStatus").textContent = err.message; }
  }
  function desenharEtapas(focar) {
    // Telas agrupadas por módulo: as de Cirurgias e as de Exames são fluxos
    // diferentes, e misturá-las numa fileira só convida ao engano.
    var nav = $("etTelas"); nav.replaceChildren();
    var ROTULO_MODO = { cirurgia: "Cirurgias", exames: "Exames" };
    var vistos = {};
    et.telas.forEach(function (t) {
      var modo = t.modo || "";
      if (!vistos[modo]) {
        vistos[modo] = true;
        nav.appendChild(el("span", "cf-telas__grupo", ROTULO_MODO[modo] || "Outras"));
      }
      var on = t.id === et.tela;
      var b = botao("cf-tela" + (on ? " is-on" : ""));
      b.setAttribute("aria-pressed", on ? "true" : "false");
      b.appendChild(el("span", null, t.nome));
      b.appendChild(el("strong", null, String(on ? et.lista.length : (et.porTela[t.id] || []).length)));
      b.addEventListener("click", function () { carregarEtapas(t.id); });
      nav.appendChild(b);
    });
    var nomeTela = (et.telas.find(function (t) { return t.id === et.tela; }) || {}).nome || "";
    $("etPreviaTitulo").textContent = "Como fica na tela " + nomeTela;
    var ol = $("etLista"); ol.replaceChildren();
    et.lista.forEach(function (e, i) {
      var li = el("li", "cf-etapa"); li.draggable = true; li.tabIndex = 0;
      li.setAttribute("aria-label", (i + 1) + ". " + e.nome + ". Alt + seta para cima ou para baixo muda a ordem.");
      var alca = el("span", "cf-etapa__alca", "⋮⋮"); alca.setAttribute("aria-hidden", "true");
      li.appendChild(alca);
      li.appendChild(el("span", "cf-etapa__n", String(i + 1)));
      li.appendChild(el("span", "cf-etapa__nome", e.nome));
      var tira = botao("cf-etapa__x", "×", "Tirar " + e.nome + " da tela");
      // A linha inteira é arrastável (draggable), e apertar o mouse sobre um
      // filho dela começa o arraste — o clique no × era engolido antes de
      // virar click, e a etapa não saía da lista. Tirar o botão do arraste é
      // o que faz o × responder.
      tira.draggable = false;
      tira.addEventListener("mousedown", function (ev) { ev.stopPropagation(); });
      tira.addEventListener("click", function (ev) {
        ev.preventDefault(); ev.stopPropagation();
        et.lista.splice(i, 1); desenharEtapas(); salvarEtapas();
      });
      li.appendChild(tira);
      li.addEventListener("keydown", function (ev) {
        if (!ev.altKey || (ev.key !== "ArrowUp" && ev.key !== "ArrowDown")) { return; }
        ev.preventDefault(); mover(i, ev.key === "ArrowUp" ? i - 1 : i + 1, true);
      });
      li.addEventListener("dragstart", function (ev) {
        // Arraste começado em cima do × não é arraste: é a pessoa tentando
        // remover a etapa.
        if (ev.target.closest && ev.target.closest(".cf-etapa__x")) { ev.preventDefault(); return; }
        ev.dataTransfer.setData("text/plain", String(i)); li.classList.add("is-arrastando");
      });
      li.addEventListener("dragend", function () { li.classList.remove("is-arrastando"); });
      li.addEventListener("dragover", function (ev) { ev.preventDefault(); li.classList.add("is-alvo"); });
      li.addEventListener("dragleave", function () { li.classList.remove("is-alvo"); });
      li.addEventListener("drop", function (ev) { ev.preventDefault(); li.classList.remove("is-alvo"); mover(+ev.dataTransfer.getData("text/plain"), i); });
      ol.appendChild(li);
    });
    if (!et.lista.length) { ol.appendChild(el("li", "cf-vazio", "Nenhuma etapa nesta tela ainda.")); }
    if (focar != null && ol.children[focar]) { ol.children[focar].focus(); }
    /* Só as etapas do MODO desta tela, mais as que servem aos dois.

       StatusCategoria nula quer dizer "dos dois" — Documentação, Liberada e
       Autorizada são as mesmas nos dois fluxos. Sem o filtro, a fila de exames
       podia receber "Validação OPME" como aba: o mesmo vazamento que já foi
       corrigido no fluxo de status. */
    var modoTela = (et.telas.find(function (t) { return t.id === et.tela; }) || {}).modo || null;
    var add = $("etAdd"); add.replaceChildren(el("option", null, "+ Adicionar status à tela")); add.options[0].value = "";
    et.todos
      .filter(function (s) { return !et.lista.some(function (e) { return String(e.id) === String(s.StatusID); }); })
      .filter(function (s) {
        var cat = (s.StatusCategoria || "").toLowerCase();
        return !modoTela || !cat || cat === modoTela;
      })
      .forEach(function (s) {
        var cat = (s.StatusCategoria || "").toLowerCase();
        var o = el("option", null, s.StatusNome + (cat ? "" : "  · dos dois"));
        o.value = s.StatusID; add.appendChild(o);
      });
    var prev = $("etPrevia"); prev.replaceChildren();
    et.lista.forEach(function (e, i) { prev.appendChild(el("span", "cf-etapas__aba" + (i === 0 ? " is-on" : ""), e.nome)); });
  }
  /* De que módulo é esta etapa: Cirurgias, Exames ou os dois.

     "Os dois" é um valor de verdade, não a ausência de escolha — Documentação
     e Liberada são a mesma etapa nos dois fluxos. Gravar aqui muda o que a
     seção "Etapas por tela" oferece e o que o fluxo aceita como destino. */
  function seletorModulo(id) {
    var atual = fx.categoria[id] || "";
    var cx = el("div", "cf-modo-etapa");
    cx.appendChild(el("span", "cf-rotulo", "Vale para"));
    var grupo = el("div", "cf-modo-etapa__btns");
    [["cirurgia", "Cirurgias"], ["exames", "Exames"], ["", "Os dois"]].forEach(function (par) {
      var b = botao("cf-modo-etapa__btn" + (atual === par[0] ? " is-on" : ""), par[1]);
      b.addEventListener("click", async function () {
        if ((fx.categoria[id] || "") === par[0]) { return; }
        try {
          var r = await enviar("/configuracoes/status/" + id + "/modo", "POST", { modo: par[0] || "ambos" });
          fx.categoria[id] = (r && r.modo) || "";
          var s = fx.status.find(function (x) { return String(x.StatusID) === String(id); });
          if (s) { s.StatusCategoria = fx.categoria[id]; }
          // O reparo do servidor pode ter devolvido saídas: relê o fluxo.
          carregarFluxo();
        } catch (err) { alert("Não foi possível mudar o módulo. " + err.message); }
      });
      grupo.appendChild(b);
    });
    cx.appendChild(grupo);
    return cx;
  }

  function mover(de, para, focar) {
    if (de === para || para < 0 || para >= et.lista.length) { return; }
    var item = et.lista.splice(de, 1)[0]; et.lista.splice(para, 0, item);
    desenharEtapas(focar ? para : null); salvarEtapas();
  }
  function salvarEtapas() {
    clearTimeout(et.timer);
    $("etStatus").textContent = "Salvando…";
    et.timer = setTimeout(async function () {
      try {
        var tela = et.tela, etapas = et.lista.map(function (e, i) { return { StatusID: e.id, Ordem: i + 1, StatusNome: e.nome, Tela: tela }; });
        await enviar("/configuracoes/etapas_tela", "PUT", { tela: tela, etapas: etapas });
        et.porTela[tela] = etapas;
        var h = new Date();
        $("etStatus").textContent = "Salvo às " + String(h.getHours()).padStart(2, "0") + ":" + String(h.getMinutes()).padStart(2, "0") + " · arraste para mudar a ordem";
      } catch (err) {
        // A tela já mostrou a etapa removida; se o servidor recusou, a lista
        // passa a mentir. Recarregar devolve o estado real.
        $("etStatus").textContent = "Não foi possível salvar: " + err.message;
        carregarEtapas(et.tela);
      }
    }, 400);
  }
  function ligarEtapas() {
    $("etAdd").addEventListener("change", function (ev) {
      var id = ev.target.value; if (!id) { return; }
      var s = et.todos.find(function (x) { return String(x.StatusID) === String(id); });
      if (s) { et.lista.push({ id: s.StatusID, nome: s.StatusNome }); desenharEtapas(); salvarEtapas(); }
    });
  }

  // ============================================================ menus e telas
  // Edição na própria tela, como "Etapas por tela": chips escolhem o menu; a
  // lista, os perfis, o nome, a tela e o ativo salvam sozinhos (PUT do menu).
  // Menu novo só existe depois de "Criar menu" (precisa de nome e tela).
  var mn = { timer: null, menus: [], status: [], perfis: [], telas: [], sel: null, novo: false, salvar: null };
  async function carregarMenus(manter) {
    try {
      var r = await Promise.all([json("/configuracoes/menu_etapa"), json("/configuracoes/tela")]);
      mn.menus = r[0].menus || []; mn.status = r[0].todos_status || []; mn.perfis = r[0].todos_perfis || [];
      mn.telas = r[0].todos_telas || [];
      contagemNav("menus", mn.menus.length);
      if (!manter || !mn.menus.some(function (m) { return m.MenuID === mn.sel; })) {
        mn.sel = mn.menus.length ? mn.menus[0].MenuID : null; mn.novo = !mn.menus.length;
      }
      desenharMenus();
      desenharTelas(r[1].telas || []);
    } catch (err) { $("mnChips").replaceChildren(el("p", "cf-vazio", err.message)); }
  }
  function menuAtual() {
    if (mn.novo) { return mn.rascunho; }
    return mn.menus.find(function (m) { return m.MenuID === mn.sel; });
  }
  function desenharMenus() {
    var chips = $("mnChips"); chips.replaceChildren();
    mn.menus.forEach(function (m) {
      var on = !mn.novo && m.MenuID === mn.sel, ativo = m.Ativo !== 0 && m.Ativo !== false;
      var b = botao("cf-tela" + (on ? " is-on" : "") + (ativo ? "" : " is-inativo"));
      b.setAttribute("aria-pressed", on ? "true" : "false");
      b.appendChild(el("span", null, m.MenuNome || "Sem nome"));
      b.appendChild(el("strong", null, String((m.etapas || []).length)));
      if (!ativo) { b.appendChild(el("span", "mn-off", "desativado")); }
      b.addEventListener("click", function () { mn.novo = false; mn.sel = m.MenuID; desenharMenus(); });
      chips.appendChild(b);
    });
    var novo = botao("cf-tela mn-novo" + (mn.novo ? " is-on" : ""), "+ Novo menu");
    novo.addEventListener("click", function () { window.cfNovoMenu(); });
    chips.appendChild(novo);
    desenharEditor();
  }
  window.cfNovoMenu = function () {
    mn.novo = true;
    mn.rascunho = { MenuNome: "", Tela: "", Ativo: 1, etapas: [], perfis: [] };
    desenharMenus();
    $("mnNome").focus();
  };
  function desenharEditor(focar) {
    var m = menuAtual(), ed = $("mnEditor");
    ed.hidden = !m;
    if (!m) { return; }
    // Campos (sem reescrever o que a pessoa está digitando)
    if (document.activeElement !== $("mnNome")) { $("mnNome").value = m.MenuNome || ""; }
    var tela = $("mnTela"); tela.replaceChildren(el("option", null, "Selecione a tela")); tela.options[0].value = "";
    mn.telas.forEach(function (t) { var o = el("option", null, t.TelaNome); o.value = t.TelaSlug; tela.appendChild(o); });
    tela.value = m.Tela || "";
    var ativo = m.Ativo !== 0 && m.Ativo !== false;
    $("mnAtivo").setAttribute("aria-checked", ativo ? "true" : "false");
    $("mnAtivoTxt").textContent = ativo ? "Ativo" : "Desativado";
    $("mnAtivo").disabled = mn.novo;
    $("mnExcluir").hidden = mn.novo; $("mnCriar").hidden = !mn.novo;

    // Lista de etapas
    var ol = $("mnLista"); ol.replaceChildren();
    (m.etapas || []).forEach(function (e, i) {
      var li = el("li", "cf-etapa"); li.draggable = true; li.tabIndex = 0;
      li.setAttribute("aria-label", (i + 1) + ". " + e.StatusNome + ". Alt + seta para cima ou para baixo muda a ordem.");
      var alca = el("span", "cf-etapa__alca", "⋮⋮"); alca.setAttribute("aria-hidden", "true");
      li.appendChild(alca);
      li.appendChild(el("span", "cf-etapa__n", String(i + 1)));
      li.appendChild(el("span", "cf-etapa__nome", e.StatusNome));
      var tira = botao("cf-etapa__x", "×", "Tirar " + e.StatusNome + " do menu");
      tira.addEventListener("click", function () { m.etapas.splice(i, 1); mudou(); });
      li.appendChild(tira);
      li.addEventListener("keydown", function (ev) {
        if (!ev.altKey || (ev.key !== "ArrowUp" && ev.key !== "ArrowDown")) { return; }
        ev.preventDefault(); moverEtapaMenu(m, i, ev.key === "ArrowUp" ? i - 1 : i + 1, true);
      });
      li.addEventListener("dragstart", function (ev) { ev.dataTransfer.setData("text/plain", String(i)); li.classList.add("is-arrastando"); });
      li.addEventListener("dragend", function () { li.classList.remove("is-arrastando"); });
      li.addEventListener("dragover", function (ev) { ev.preventDefault(); li.classList.add("is-alvo"); });
      li.addEventListener("dragleave", function () { li.classList.remove("is-alvo"); });
      li.addEventListener("drop", function (ev) { ev.preventDefault(); li.classList.remove("is-alvo"); moverEtapaMenu(m, +ev.dataTransfer.getData("text/plain"), i); });
      ol.appendChild(li);
    });
    if (!(m.etapas || []).length) { ol.appendChild(el("li", "cf-vazio", "Nenhuma etapa neste menu ainda.")); }
    if (focar != null && ol.children[focar]) { ol.children[focar].focus(); }
    var n = (m.etapas || []).length;
    if (!mn.salvando) { $("mnDica").textContent = n + " etapa" + (n !== 1 ? "s" : "") + " · arraste para mudar a ordem · salva sozinho"; }
    var add = $("mnAdd"); add.replaceChildren(el("option", null, "+ Adicionar etapa ao menu")); add.options[0].value = "";
    mn.status.filter(function (s) { return !(m.etapas || []).some(function (e) { return String(e.StatusID) === String(s.StatusID); }); })
      .forEach(function (s) { var o = el("option", null, s.StatusNome); o.value = s.StatusID; add.appendChild(o); });

    // Perfis
    var pf = $("mnPerfis"); pf.replaceChildren();
    mn.perfis.forEach(function (p) {
      var on = (m.perfis || []).some(function (x) { return String(x.PerfilID) === String(p.PerfilID); });
      var b = botao("mn-perfil" + (on ? " is-on" : ""), p.PerfilNome);
      b.setAttribute("aria-pressed", on ? "true" : "false");
      b.addEventListener("click", function () {
        if (on) { m.perfis = m.perfis.filter(function (x) { return String(x.PerfilID) !== String(p.PerfilID); }); }
        else { (m.perfis = m.perfis || []).push({ PerfilID: p.PerfilID, PerfilNome: p.PerfilNome }); }
        mudou();
      });
      pf.appendChild(b);
    });

    // Prévia
    var prev = $("mnPrevia"); prev.replaceChildren();
    (m.etapas || []).forEach(function (e, i) { prev.appendChild(el("span", "cf-etapas__aba" + (i === 0 ? " is-on" : ""), e.StatusNome)); });
    if (!n) { prev.appendChild(el("span", "cf-fraco mn-previa-vazia", "Sem etapas, o menu fica vazio.")); }
    var nomeTela = (mn.telas.find(function (t) { return t.TelaSlug === m.Tela; }) || {}).TelaNome;
    $("mnPreviaTitulo").textContent = "Como fica o menu" + (nomeTela ? " na tela " + nomeTela : "");
  }
  function moverEtapaMenu(m, de, para, focar) {
    if (de === para || para < 0 || para >= m.etapas.length) { return; }
    var item = m.etapas.splice(de, 1)[0]; m.etapas.splice(para, 0, item);
    mudou(focar ? para : null);
  }
  // Qualquer mudança: redesenha e, se o menu já existe, salva (400 ms depois).
  function mudou(focar) {
    desenharEditor(focar);
    if (mn.novo) { return; }
    var m = menuAtual();
    clearTimeout(mn.timer);
    $("mnStatus").textContent = "Salvando…";
    mn.timer = setTimeout(async function () {
      try {
        await enviar("/configuracoes/menu_etapa/" + m.MenuID, "PUT", {
          MenuNome: (m.MenuNome || "").trim() || undefined, Tela: m.Tela || null,
          etapas: m.etapas.map(function (e, i) { return { StatusID: e.StatusID, Ordem: i + 1 }; }),
          perfis: (m.perfis || []).map(function (p) { return p.PerfilID; })
        });
        var h = new Date();
        $("mnStatus").textContent = "Salvo às " + String(h.getHours()).padStart(2, "0") + ":" + String(h.getMinutes()).padStart(2, "0");
        desenharMenus();
      } catch (err) { $("mnStatus").textContent = "Não foi possível salvar: " + err.message; }
    }, 400);
  }
  function ligarMenusEditor() {
    $("mnNome").addEventListener("input", function (ev) {
      var m = menuAtual(); if (!m) { return; }
      m.MenuNome = ev.target.value;
      if (ev.target.value.trim()) { mudou(); }
    });
    $("mnTela").addEventListener("change", function (ev) { var m = menuAtual(); if (m) { m.Tela = ev.target.value; mudou(); } });
    $("mnAdd").addEventListener("change", function (ev) {
      var m = menuAtual(), id = ev.target.value; if (!m || !id) { return; }
      var s = mn.status.find(function (x) { return String(x.StatusID) === String(id); });
      if (s) { (m.etapas = m.etapas || []).push({ StatusID: s.StatusID, StatusNome: s.StatusNome }); mudou(); }
    });
    $("mnAtivo").addEventListener("click", async function () {
      var m = menuAtual(); if (!m || mn.novo) { return; }
      var ativar = !(m.Ativo !== 0 && m.Ativo !== false);
      try {
        await enviar("/configuracoes/menu_etapa/" + m.MenuID + (ativar ? "/reativar" : "/desativar"), "POST", {});
        m.Ativo = ativar ? 1 : 0;
        desenharMenus();
        avisar("ok", "Menu " + (m.MenuNome || "") + (ativar ? " reativado" : " desativado"));
      } catch (err) { alert("Não foi possível mudar o menu. " + err.message); }
    });
    $("mnExcluir").addEventListener("click", async function () {
      var m = menuAtual(); if (!m || mn.novo) { return; }
      var ok = window.confirmar ? await window.confirmar('Excluir o menu "' + (m.MenuNome || "") + '"? Não dá para desfazer.') : confirm("Excluir o menu?");
      if (!ok) { return; }
      try {
        await json("/configuracoes/menu_etapa/" + m.MenuID, { method: "DELETE" });
        avisar("ok", "Menu excluído");
        carregarMenus(false);
      } catch (err) { alert("Não foi possível excluir. " + err.message); }
    });
    $("mnCriar").addEventListener("click", async function () {
      var m = mn.rascunho;
      if (!(m.MenuNome || "").trim()) { $("mnStatus").textContent = "Dê um nome ao menu."; $("mnNome").focus(); return; }
      if (!m.Tela) { $("mnStatus").textContent = "Escolha a tela do menu."; $("mnTela").focus(); return; }
      try {
        var r = await enviar("/configuracoes/menu_etapa", "POST", {
          MenuNome: m.MenuNome.trim(), Tela: m.Tela,
          etapas: m.etapas.map(function (e, i) { return { StatusID: e.StatusID, Ordem: i + 1 }; }),
          perfis: m.perfis.map(function (p) { return p.PerfilID; })
        });
        mn.novo = false; mn.sel = r.MenuID;
        avisar("ok", "Menu " + m.MenuNome.trim() + " criado");
        carregarMenus(true);
      } catch (err) { $("mnStatus").textContent = "Não foi possível criar: " + err.message; }
    });
  }
  function desenharTelas(telas) {
    $("cfTelasQt").textContent = "(" + telas.length + ")";
    var caixa = $("cfTelasLista"); caixa.replaceChildren();
    telas.forEach(function (t) {
      var ativo = t.Ativo !== 0 && t.Ativo !== false;
      var p = el("span", "cf-telapill menu-etapa-card" + (ativo ? "" : " is-inativo"));
      p.dataset.id = t.TelaID; p.dataset.nome = t.TelaNome || "";
      var nome = botao("cf-telapill__nome", t.TelaNome || "", "Renomear " + (t.TelaNome || "tela"));
      nome.addEventListener("click", function () { window.editarTela(t.TelaID); });
      var at = botao("cf-telapill__acao", null, ativo ? "Desativar " + t.TelaNome : "Reativar " + t.TelaNome);
      at.appendChild(icone(ativo ? "fa-eye-slash" : "fa-eye"));
      at.addEventListener("click", function () { (ativo ? window.desativarTela : window.reativarTela)(t.TelaID); });
      p.appendChild(nome); p.appendChild(at);
      caixa.appendChild(p);
    });
  }
  function ligarMenus() {
    ligarMenusEditor();
    // Telas continuam no modal antigo (config_tela.js), que redesenha a lista
    // escondida depois de salvar; aqui só relê a barra de telas.
    var obs = new MutationObserver(function () {
      if (!carregado.menus) { return; }
      clearTimeout(mn.timerTelas); mn.timerTelas = setTimeout(function () { carregarMenus(true); }, 150);
    });
    var c = $("telasLista"); if (c) { obs.observe(c, { childList: true }); }
  }

  // ============================================================ modal de menu
  // O config_menu_etapa.js monta a lista (.menu-etapa-status-item) e salva
  // na ordem em que os itens estão; aqui cada item ganha número, alça de
  // arrastar e teclado (Alt+↑/↓), e a prévia das abas acompanha a lista.
  function ligarModalMenu() {
    var lista = $("menuEtapaListaStatus"), add = $("menuEtapaAddStatus");
    if (!lista) { return; }
    var arrastando = null;
    function enfeitar() {
      var itens = lista.querySelectorAll(".menu-etapa-status-item");
      itens.forEach(function (it, i) {
        if (!it.dataset.enfeitado) {
          it.dataset.enfeitado = "1";
          it.draggable = true; it.tabIndex = 0; it.setAttribute("role", "listitem");
          var alca = el("span", "me-alca", "⋮⋮"); alca.setAttribute("aria-hidden", "true");
          it.insertBefore(el("span", "me-n"), it.firstChild);
          it.insertBefore(alca, it.firstChild);
          var x = it.querySelector(".btn-excluir-etapa");
          if (x) { x.replaceChildren(document.createTextNode("×")); x.setAttribute("aria-label", "Tirar " + it.textContent.replace(/[⋮×\d]/g, "").trim() + " do menu"); }
          it.addEventListener("dragstart", function (ev) { arrastando = it; it.classList.add("is-arrastando"); ev.dataTransfer.effectAllowed = "move"; });
          it.addEventListener("dragend", function () { it.classList.remove("is-arrastando"); arrastando = null; enfeitar(); });
          it.addEventListener("dragover", function (ev) {
            ev.preventDefault();
            if (!arrastando || arrastando === it) { return; }
            var r = it.getBoundingClientRect();
            lista.insertBefore(arrastando, ev.clientY < r.top + r.height / 2 ? it : it.nextSibling);
          });
          it.addEventListener("keydown", function (ev) {
            if (!ev.altKey || (ev.key !== "ArrowUp" && ev.key !== "ArrowDown")) { return; }
            ev.preventDefault();
            if (ev.key === "ArrowUp" && it.previousElementSibling) { lista.insertBefore(it, it.previousElementSibling); }
            if (ev.key === "ArrowDown" && it.nextElementSibling) { lista.insertBefore(it.nextElementSibling, it); }
            it.focus();
          });
        }
        it.querySelector(".me-n").textContent = String(i + 1);
      });
      var prev = $("menuEtapaPrevia");
      if (prev) {
        prev.replaceChildren();
        itens.forEach(function (it, i) {
          var nome = (it.querySelector("span:not(.me-alca):not(.me-n)") || it).textContent.trim();
          prev.appendChild(el("span", "me-aba" + (i === 0 ? " is-on" : ""), nome));
        });
        if (!itens.length) { prev.appendChild(el("span", "me-nota", "Nenhuma etapa ainda.")); }
      }
      $("menuEtapaDica").textContent = itens.length
        ? itens.length + " etapa" + (itens.length !== 1 ? "s" : "") + " · arraste para mudar a ordem"
        : "Nenhuma etapa: adicione abaixo";
    }
    new MutationObserver(enfeitar).observe(lista, { childList: true });
    // Escolher no "+ Adicionar etapa" já adiciona, como em Etapas por tela.
    if (add) { add.addEventListener("change", function () { if (add.value && window.menuEtapaAdicionarStatus) { window.menuEtapaAdicionarStatus(); } }); }
    // Título sem ícone, no padrão das outras telas.
    var tit = $("tituloModalMenuEtapa");
    if (tit) { new MutationObserver(function () {
      var t = tit.textContent.trim(); var novo = /editar/i.test(t) ? "Editar menu" : "Novo menu";
      if (tit.innerHTML !== novo) { tit.textContent = novo; }
    }).observe(tit, { childList: true }); }
    enfeitar();
  }

  // ============================================================ início
  document.addEventListener("DOMContentLoaded", function () {
    // Depois do DOMContentLoaded do config_usuarios.js (que é defer e vem antes).
    setTimeout(function () {
      ligarUsuarios(); ligarPerfis(); ligarProfissionais(); ligarFluxo(); ligarEtapas(); ligarMenus();
      abrirSecao((location.hash || "#usuarios").slice(1));
    }, 0);
  });
})();


/* Alternador Cirurgias / Exames da seção "Status e transições".

   Delegado no documento porque a seção é montada e remontada pelo painel. */
document.addEventListener("click", function (ev) {
  var botao = ev.target.closest(".fluxo-modo__btn");
  if (!botao) { return; }
  document.querySelectorAll(".fluxo-modo__btn").forEach(function (b) {
    b.classList.toggle("is-active", b === botao);
  });
  if (typeof window.trocarModoFluxoV2 === "function") {
    window.trocarModoFluxoV2(botao.getAttribute("data-modo"));
  }
});

/* Modo treinamento, na seção "Sistema" de Configurações.

   O botão pergunta ao servidor antes de tudo: é ele que sabe se há ambiente de
   homologação e se ele responde. Entrar num modo que não conversa com nada é o
   pior dos dois mundos — a pessoa acha que está treinando e tudo falha. */
(function () {
  var btn = document.getElementById("cfTreinoBtn");
  var base = document.getElementById("cfTreinoBase");
  if (!btn) { return; }

  function rota(u) { return window.SGA_URL ? window.SGA_URL(u) : u; }

  function pintar(d) {
    var on = !!(d && d.ativo);
    btn.textContent = on ? "Sair do modo treinamento" : "Entrar no modo treinamento";
    btn.classList.toggle("btn--primary", !on);
    btn.classList.toggle("cf-treino__sair", on);
    btn.disabled = false;
    if (base) { base.textContent = "Conectado a: " + ((d && d.base) || "—"); }
  }

  fetch(rota("/configuracoes/treinamento"))
    .then(function (r) { return r.json(); })
    .then(pintar)
    .catch(function () { if (base) { base.textContent = "Não foi possível ler o estado."; } });

  btn.addEventListener("click", function () {
    var entrando = btn.textContent.indexOf("Entrar") === 0;
    btn.disabled = true;
    btn.textContent = entrando ? "Conectando ao MV de homologação…" : "Voltando para produção…";
    fetch(rota("/configuracoes/treinamento"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ligar: entrando })
    })
      .then(function (r) { return r.json().catch(function () { return null; }); })
      .then(function (d) {
        if (!d || !d.success) {
          pintar({ ativo: !entrando });
          alert((d && d.error) || "Não foi possível trocar de ambiente.");
          return;
        }
        // Recarrega: a faixa do topo é montada no servidor, a cada página.
        window.location.reload();
      })
      .catch(function () {
        pintar({ ativo: !entrando });
        alert("Falha de comunicação ao trocar de ambiente.");
      });
  });
})();
