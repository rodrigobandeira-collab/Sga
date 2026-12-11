/* =============================================================================
   Ajustar dados do paciente (modal-edicao.html)
   Abre pelo lápis do card: abrirModalEdicao(solicitacaoID). Lê de
   /obter_solicitacao/<id> e grava em /editar_solicitacao — os mesmos de antes.
   O convênio só vale se escolhido na lista (é o código que o MV usa); a
   lateralidade são três botões que escrevem no <select id="lateralidade">.
============================================================================= */
(function () {
  "use strict";
  // O parcial modal-edicao.html já inclui este arquivo e algumas telas o
  // incluem de novo: sem esta trava, cada cópia enviava o salvar uma vez.
  if (window.__modalEdicaoCarregado) { return; }
  window.__modalEdicaoCarregado = true;

  var $ = function (id) { return document.getElementById(id); };
  var original = null;          // valores ao abrir, para saber o que mudou
  var focoAnterior = null;

  function soDigitos(v) { return String(v || "").replace(/\D/g, ""); }

  // (81) 9 9999-9999 · (81) 3333-4444 — formata enquanto digita.
  function formatarFone(v) {
    var d = soDigitos(v).slice(0, 11);
    if (d.length <= 2) { return d ? "(" + d : ""; }
    if (d.length <= 6) { return "(" + d.slice(0, 2) + ") " + d.slice(2); }
    if (d.length <= 10) { return "(" + d.slice(0, 2) + ") " + d.slice(2, 6) + "-" + d.slice(6); }
    return "(" + d.slice(0, 2) + ") " + d.slice(2, 3) + " " + d.slice(3, 7) + "-" + d.slice(7);
  }

  // Cirurgia geral (guia MAX DAY HOSPITAL): lado do corpo. Oftalmologia: olho.
  var LADOS_GERAL = ["DIREITO", "ESQUERDO", "BILATERAL", "NAO SE APLICA"];
  var ROT_GERAL = { "DIREITO": "Dir.", "ESQUERDO": "Esq.", "BILATERAL": "Bilat.", "NAO SE APLICA": "N/A" };
  var geral = false;
  function lados() { return geral ? LADOS_GERAL : ["OD", "OE"].concat(divisao.quimio ? [] : ["AO"]); }

  function marcarLado(v) {
    var sel = $("lateralidade");
    // Valor gravado que a tela não conhece (guia antiga, outro sistema): entra
    // como opção para não virar "" e ser apagado no salvar.
    if (v && ![].some.call(sel.options, function (o) { return o.value === v; })) {
      sel.appendChild(new Option(v, v));
    }
    sel.value = v || "";
    // Só o seletor geral: as linhas (dividir por olho) têm botões próprios.
    document.querySelectorAll("#modal-edicao .me-seg:not(.me-seg--mini) [data-lado]").forEach(function (b) {
      b.setAttribute("aria-checked", b.dataset.lado === (v || "") ? "true" : "false");
    });
    atualizarMudancas();
  }

  function atuais() {
    return {
      convenio: $("convenio_nome").value,
      // Guia com 2+ linhas: o olho é por linha (seção "Um olho por
      // procedimento"); o geral não vale e não é enviado.
      lado: divisao.multi ? null : $("lateralidade").value,
      fone: soDigitos($("telefone").value),
      orientador: $("me-orientador") ? $("me-orientador").value : "",
      cid: $("me-cid") ? codigoCid($("me-cid").value) : "",
      // Olho de cada linha (guia com 2+ procedimentos, fora da quimio, que
      // grava o olho pelo próprio botão porque reorganiza os blocos).
      lados: divisao.multi && !divisao.quimio ? textoLados() : "",
    };
  }
  function textoLados() {
    return Object.keys(divisao.lados).sort().map(function (k) { return k + "=" + divisao.lados[k]; }).join(",");
  }

  // AO (ambos os olhos) só vale para Unimed e Saúde Recife (lista em
  // app/utils/lateralidade.py): o botão acompanha o convênio, e trocar para
  // outro convênio com AO marcado limpa o olho.
  // Desde 16/11/2026 o AO vale para todos os convênios (app/utils/lateralidade.py, LIBERA_AO_TODOS).
  function ehUnimed() { return true; }
  function ajustarAO() {
    var ao = $("me-lado-ao");
    if (!ao) { return; }
    ao.hidden = !ehUnimed();
    if (ao.hidden && $("lateralidade").value === "AO") { marcarLado(""); }
    // Linhas da guia: o AO acompanha o convênio; trocado para um que não
    // aceita, a linha com AO fica sem olho.
    document.querySelectorAll("#me-linhas .me-linha-ao").forEach(function (b) {
      b.hidden = ao.hidden;
      if (ao.hidden && b.getAttribute("aria-checked") === "true") {
        b.setAttribute("aria-checked", "false");
        Object.keys(divisao.lados).forEach(function (k) { if (divisao.lados[k] === "AO") { delete divisao.lados[k]; } });
      }
    });
  }

  function atualizarMudancas() {
    ajustarAO();
    if (!original) { return; }
    var a = atuais(), m = [];
    if (a.convenio !== original.convenio) { m.push("convênio"); }
    if (a.lado !== original.lado) { m.push("lateralidade"); }
    if (a.fone !== original.fone) { m.push("telefone"); }
    if (a.orientador !== original.orientador) { m.push("orientador"); }
    if (a.cid !== original.cid) { m.push("CID"); }
    if (a.lados !== original.lados) { m.push("olho dos procedimentos"); }
    var el = $("me-mudancas");
    el.hidden = !m.length;
    el.textContent = m.length ? "Vai alterar: " + m.join(", ") + "." : "";
  }

  function erroCampo(id, dicaId, msg) {
    var campo = $(id), dica = $(dicaId);
    campo.classList.toggle("is-erro", !!msg);
    campo.setAttribute("aria-invalid", msg ? "true" : "false");
    if (!dica.dataset.padrao) { dica.dataset.padrao = dica.textContent; }
    dica.textContent = msg || dica.dataset.padrao;
    dica.classList.toggle("is-erro", !!msg);
  }

  // --------------------------------------------------------------- abrir
  window.abrirModalEdicao = async function (solicitacaoID) {
    var modal = $("modal-edicao");
    focoAnterior = document.activeElement;
    original = null;
    $("solicitacao_id").value = solicitacaoID;
    $("me-sol").textContent = solicitacaoID;
    $("nome_paciente_txt").textContent = "Carregando…";
    ["convenio_busca", "convenio_cod", "convenio_nome", "telefone", "nome_paciente", "me-cid"].forEach(function (id) { if ($(id)) { $(id).value = ""; } });
    if ($("me-info-guia")) { $("me-info-guia").textContent = ""; }
    marcarLado("");
    erroCampo("convenio_busca", "me-dica-convenio", "");
    erroCampo("telefone", "me-dica-fone", "");
    $("btn-limpar-convenio").classList.remove("visivel");

    try {
      var resp = await fetch("/obter_solicitacao/" + encodeURIComponent(solicitacaoID));
      if (/\/login/.test(resp.url)) { alert("Sua sessão expirou. Entre novamente."); return; }
      var d = await resp.json();
      if (!d.sucesso) { alert("Não foi possível carregar os dados da solicitação."); return; }

      $("nome_paciente").value = d.PacienteNome || "";
      $("nome_paciente_txt").textContent = d.PacienteNome || "Paciente sem nome";
      if (d.ConvenioNome) {
        var temCod = d.ConvenioCod && !isNaN(d.ConvenioCod);
        $("convenio_busca").value = temCod ? d.ConvenioCod + " - " + d.ConvenioNome : d.ConvenioNome;
        $("convenio_cod").value = temCod ? d.ConvenioCod : "";
        $("convenio_nome").value = d.ConvenioNome;
        $("btn-limpar-convenio").classList.add("visivel");
      }
      $("telefone").value = formatarFone(d.PacienteTelefone || "");
      if ($("me-cid")) { $("me-cid").value = d.CID || ""; }
      if ($("me-info-guia")) {
        var tuss = (d.Linhas || []).map(function (l) { return l.CodigoTUSS; }).filter(Boolean);
        var info = [];
        if (d.MedicoNome) { info.push("Médico: " + d.MedicoNome + (d.MedicoCRM ? " (" + d.MedicoCRM + ")" : "")); }
        info.push("TUSS: " + (tuss.length ? tuss.filter(function (t, i) { return tuss.indexOf(t) === i; }).join(", ") : "não encontrado"));
        $("me-info-guia").textContent = info.join(" · ");
      }
      geral = String(d.Marca || "").toUpperCase() === "MAX DAY HOSPITAL";
      $("me-lados-geral").hidden = !geral;
      $("me-lados-olho").hidden = geral;
      marcarLado(String(d.Lateralidade || "").toUpperCase());
      var selO = $("me-orientador");
      if (selO) {
        selO.replaceChildren(new Option("Sem orientador", ""));
        (d.Orientadores || []).forEach(function (o) { selO.appendChild(new Option(o.OrientadorNome, o.OrientadorID)); });
        selO.value = d.OrientadorID ? String(d.OrientadorID) : "";
      }
      montarDivisao(solicitacaoID, d.Linhas || [], !!d.Quimio);
      montarProcedimentos(solicitacaoID, d);
      montarDuplicar(solicitacaoID, d.Duplicar || {});
      original = atuais();
      atualizarMudancas();

      modal.hidden = false;
      modal.style.display = "flex";
      document.body.style.overflow = "hidden";
      $("convenio_busca").focus();
    } catch (err) {
      console.error(err);
      alert("Erro ao buscar dados da solicitação.");
    }
  };

  // Atalho do rodapé da guia (tela do tratamento): abre o Ajustar dados já
  // na seção de separar olhos ou sessões.
  window.abrirSeparacaoGuia = async function (solicitacaoID) {
    await window.abrirModalEdicao(solicitacaoID);
    var sec = $("me-dividir");
    if (sec && !sec.hidden) {
      sec.scrollIntoView({ behavior: "smooth", block: "start" });
      var primeiro = sec.querySelector("#me-modo:not([hidden]) [data-modo]");
      if (primeiro) { primeiro.focus(); }
    }
  };

  // ------------------------------------------------ dividir por olho
  /* Guia com 2+ linhas de procedimento: cada linha ganha OD/OE e o botão
     separa o TRATAMENTO por olho — cada olho vira o próprio bloco de 3 sessões.
     A guia continua uma só (é a que o convênio autorizou); nada em
     `solicitacoes` muda de lugar, então o sincronizador do MV não tem o que
     desfazer. Texto vindo do servidor entra por textContent. */
  var divisao = { id: null, lados: {} };
  function montarDivisao(id, linhas, quimio) {
    var sec = $("me-dividir");
    if (!sec) { return; }
    divisao = { id: id, lados: {}, multi: linhas.length >= 2, quimio: !!quimio, modo: null, olho: null, n: linhas.length };
    // Quimio separa o BLOCO por olho (a guia fica uma); o resto separa a guia
    // em dois cards. Cada guia vê só o botão que vale para ela.
    $("me-dividir-btn").hidden = !divisao.quimio;
    var rot = $("me-rot-lado"), campo = rot && rot.closest(".me-campo");
    if (campo) { campo.hidden = divisao.multi; }
    var ol = $("me-linhas"); ol.replaceChildren();
    $("me-dividir-status").textContent = "";
    sec.hidden = linhas.length < 2;
    if (sec.hidden) { return; }
    linhas.forEach(function (l, i) {
      var li = document.createElement("li"); li.className = "me-linha";
      var nome = document.createElement("span"); nome.className = "me-linha__nome";
      nome.textContent = (i + 1) + ". " + (l.ProcedimentoNome || l.ProcedimentoID || "Procedimento");
      var cod = document.createElement("span"); cod.className = "me-mono me-linha__cod"; cod.textContent = l.SolicitacaoProcedID;
      var seg = document.createElement("span"); seg.className = "me-seg me-seg--mini"; seg.setAttribute("role", "radiogroup");
      seg.setAttribute("aria-label", (geral ? "Lado da linha " : "Olho da linha ") + (i + 1));
      // OD/OE: dois olhos tratados são duas linhas, uma em cada bloco. AO só
      // fora da quimio e nos convênios que autorizam os dois olhos numa linha
      // (Unimed, Saúde Recife) — ajustarAO mostra/esconde conforme o convênio.
      lados().forEach(function (lado) {
        var b = document.createElement("button"); b.type = "button"; b.setAttribute("role", "radio");
        b.textContent = geral ? ROT_GERAL[lado] : lado; b.dataset.lado = lado;
        if (geral) { b.title = lado === "NAO SE APLICA" ? "Não se aplica" : lado.charAt(0) + lado.slice(1).toLowerCase(); }
        if (lado === "AO") { b.className = "me-linha-ao"; b.hidden = !ehUnimed(); }
        b.setAttribute("aria-checked", l.Lateralidade === lado ? "true" : "false");
        b.addEventListener("click", function () {
          divisao.lados[l.SolicitacaoProcedID] = lado;
          seg.querySelectorAll("button").forEach(function (x) { x.setAttribute("aria-checked", x === b ? "true" : "false"); });
          avaliarDivisao(linhas.length);
          atualizarMudancas();
        });
        seg.appendChild(b);
      });
      if (lados().indexOf(l.Lateralidade) >= 0) { divisao.lados[l.SolicitacaoProcedID] = l.Lateralidade; }
      var txt = document.createElement("span"); txt.className = "me-linha__txt"; txt.append(nome, cod);
      li.append(txt, seg);
      ol.appendChild(li);
    });
    avaliarDivisao(linhas.length);
    montarModo();
  }
  /* Quimio com 2+ procedimentos: primeiro a pergunta "o que são?". Um em cada
     olho → a lista de linhas com OD/OE e "Separar por olho". Sessões do mesmo
     olho → só a escolha do olho e "Separar em N sessões". */
  function montarModo() {
    var box = $("me-modo");
    if (!box) { return; }
    var usa = divisao.quimio && divisao.multi;
    box.hidden = !usa;
    var rot = document.querySelector("#me-dividir .me-dividir__topo .me-rotulo");
    if (rot) { rot.textContent = usa ? divisao.n + " procedimentos nesta guia" : (geral ? "Lado de cada procedimento" : "Um olho por procedimento"); }
    box.querySelectorAll("[data-modo],[data-olho]").forEach(function (b) { b.setAttribute("aria-checked", "false"); });
    $("me-sessoes-olho").hidden = true;
    if (usa) { aplicarModo(null); }
  }
  function aplicarModo(modo) {
    divisao.modo = modo;
    var olhos = modo === "olhos", sessoes = modo === "sessoes";
    $("me-linhas").hidden = !olhos;
    $("me-dividir-btn").hidden = !olhos;
    $("me-sessoes-olho").hidden = !sessoes;
    var ses = $("me-sessoes-btn");
    ses.hidden = !sessoes;
    ses.disabled = !divisao.olho;
    ses.textContent = "Separar em " + divisao.n + " sessões (um card cada)";
    $("me-dividir-dica").textContent = !modo ? "Escolha o que são estes " + divisao.n + " procedimentos."
      : olhos ? "Marque OD numa linha e OE na outra. Cada olho vira o próprio bloco de 3 sessões; a guia continua uma só."
      : (divisao.olho ? "Cada sessão vira um card e anda sozinha no fluxo." : "Escolha o olho das sessões.");
    if (olhos) { avaliarDivisao(divisao.n); }
  }
  document.addEventListener("click", function (ev) {
    var bm = ev.target.closest && ev.target.closest("#me-modo [data-modo]");
    var bo = ev.target.closest && ev.target.closest("#me-modo [data-olho]");
    if (bm) {
      bm.parentNode.querySelectorAll("[data-modo]").forEach(function (x) { x.setAttribute("aria-checked", x === bm ? "true" : "false"); });
      aplicarModo(bm.dataset.modo);
    } else if (bo) {
      bo.parentNode.querySelectorAll("[data-olho]").forEach(function (x) { x.setAttribute("aria-checked", x === bo ? "true" : "false"); });
      divisao.olho = bo.dataset.olho;
      aplicarModo("sessoes");
    }
  });
  function avaliarDivisao(n) {
    if (geral) {
      // Cirurgia geral: só o lado de cada procedimento, gravado no Salvar.
      // Separar por olho / em dois cards é coisa da oftalmologia.
      $("me-dividir-btn").hidden = true;
      if ($("me-desmembrar-btn")) { $("me-desmembrar-btn").hidden = true; }
      $("me-dividir-dica").textContent = "Marque o lado de cada procedimento; vale ao salvar.";
      return;
    }
    var lados = Object.keys(divisao.lados).map(function (k) { return divisao.lados[k]; });
    // Todas as linhas precisam de olho; olhos iguais também valem: gravar o
    // olho certo é o que faz as próximas guias caírem no bloco daquele olho.
    var todas = lados.length === n, diferentes = lados.indexOf("OD") >= 0 && lados.indexOf("OE") >= 0;
    var bt = $("me-dividir-btn");
    bt.disabled = !todas;
    var des = $("me-desmembrar-btn");
    if (des) { des.hidden = divisao.quimio || !(todas && diferentes); }
    // Na quimio o "Separar em sessões" é do modo "sessões" (aplicarModo).
    bt.textContent = diferentes ? "Separar por olho" : "Só salvar o olho";
    $("me-dividir-dica").textContent = !todas ? "Dois olhos? Marque OD numa linha e OE na outra. Sessões do mesmo olho? Marque o mesmo olho nas duas."
      : !diferentes ? (divisao.quimio ? "Mesmo olho: são " + n + " sessões. \u201cSeparar em sessões\u201d deixa cada uma com o próprio card, andando sozinha no fluxo."
                                      : "Marque OD numa linha e OE na outra para separar em dois cards.")
      : divisao.quimio ? "Cada olho vira o próprio bloco de 3 sessões. A guia continua uma só, como o convênio autorizou."
      : "Cada olho vira um card e anda sozinho no fluxo.";
  }
  document.addEventListener("click", async function (ev) {
    if (!ev.target.closest || !ev.target.closest("#me-sessoes-btn") || !divisao.id) { return; }
    var bt = $("me-sessoes-btn"), st = $("me-dividir-status");
    var olho = divisao.olho;
    if (!olho) { st.textContent = "Escolha o olho das sessões."; return; }
    var msg = "Separar a guia " + divisao.id + " em sessões do olho " + olho + "? A 1ª continua com o número "
            + divisao.id + "; as outras ganham número próprio, na mesma etapa e com os mesmos anexos.";
    var ok = window.confirmar ? await window.confirmar(msg) : confirm(msg);
    if (!ok) { return; }
    bt.disabled = true; st.textContent = "Separando…";
    try {
      var r = await fetch("/quimio/solicitacao/" + encodeURIComponent(divisao.id) + "/sessoes", {
        method: "POST", headers: { "Content-Type": "application/json", "X-Requested-With": "fetch" },
        body: JSON.stringify({ olho: olho })
      });
      var d = await r.json().catch(function () { return {}; });
      if (!r.ok || !d.ok) { throw new Error(d.erro || "Não foi possível separar."); }
      if (window.notificar) { window.notificar({ tom: "ok", titulo: "Sessões separadas", texto: divisao.id + " + " + (d.novas || []).join(", ") }); }
      window.fecharModalEdicao();
      setTimeout(function () { window.location.reload(); }, 500);
    } catch (e) {
      st.textContent = e.message;
      bt.disabled = false;
    }
  });
  document.addEventListener("click", async function (ev) {
    if (!ev.target.closest || !ev.target.closest("#me-desmembrar-btn") || !divisao.id) { return; }
    var bt = $("me-desmembrar-btn"), st = $("me-dividir-status");
    var msg = "Separar a guia " + divisao.id + " em dois cards, um por olho? O olho da 1ª linha fica com o número "
            + divisao.id + "; o outro ganha número novo, na mesma etapa e com os mesmos anexos.";
    var ok = window.confirmar ? await window.confirmar(msg) : confirm(msg);
    if (!ok) { return; }
    bt.disabled = true; st.textContent = "Separando…";
    try {
      var r = await fetch("/solicitacao/" + encodeURIComponent(divisao.id) + "/desmembrar", {
        method: "POST", headers: { "Content-Type": "application/json", "X-Requested-With": "fetch" },
        body: JSON.stringify({ lados: divisao.lados })
      });
      var d = await r.json().catch(function () { return {}; });
      if (!r.ok || !d.ok) { throw new Error(d.erro || "Não foi possível separar."); }
      var txt = d.fica + " fica em " + divisao.id + " · " + d.sai + " vai para " + d.nova;
      if (window.notificar) { window.notificar({ tom: "ok", titulo: "Guia separada em dois cards", texto: txt }); }
      window.fecharModalEdicao();
      setTimeout(function () { window.location.reload(); }, 500);
    } catch (e) {
      st.textContent = e.message;
      bt.disabled = false;
    }
  });
  document.addEventListener("click", async function (ev) {
    if (!ev.target.closest || !ev.target.closest("#me-dividir-btn") || !divisao.id) { return; }
    var bt = $("me-dividir-btn"), st = $("me-dividir-status");
    var ok = window.confirmar ? await window.confirmar("Separar o tratamento por olho? Cada olho passa a ter o próprio bloco de 3 sessões; a guia " + divisao.id + " continua uma só.")
                              : confirm("Separar o tratamento por olho?");
    if (!ok) { return; }
    bt.disabled = true; st.textContent = "Separando…";
    try {
      var r = await fetch("/quimio/solicitacao/" + encodeURIComponent(divisao.id) + "/lateralidade", {
        method: "POST", headers: { "Content-Type": "application/json", "X-Requested-With": "fetch" },
        body: JSON.stringify({ lados: divisao.lados })
      });
      if (r.status === 404) { throw new Error("A separação por olho ainda não está disponível neste servidor."); }
      var d = await r.json();
      if (!d.ok) { throw new Error(d.erro || "Não foi possível separar."); }
      var blocos = (d.blocos || []).map(function (b) { return b.olho + " → " + b.codigo + " · " + b.pedidas + " de " + b.previstas; }).join(" · ");
      if (window.notificar) { window.notificar({ tom: "ok", titulo: "Tratamento separado por olho", texto: blocos }); }
      window.fecharModalEdicao();
      setTimeout(function () { window.location.reload(); }, 500);
    } catch (e) {
      st.textContent = e.message;
      bt.disabled = false;
    }
  });

  // ------------------------------------------------ adicionar procedimento
  /* Até a Documentação: busca no MV e acrescenta uma linha à guia. A tela de
     trás recarrega ao fechar o modal, para o card mostrar o procedimento novo. */
  var procs = { id: null, escolhido: null, timer: null, pedido: 0, mudou: false };
  function itemProc(nome, cod, novo) {
    var li = document.createElement("li"); li.className = "me-proc" + (novo ? " is-novo" : "");
    var n = document.createElement("span"); n.textContent = nome || "Procedimento";
    var c = document.createElement("span"); c.className = "me-mono me-dica"; c.textContent = cod || "";
    li.append(n, c); return li;
  }
  function montarProcedimentos(id, d) {
    var sec = $("me-procs");
    if (!sec) { return; }
    procs.id = id; procs.escolhido = null;
    var lista = $("me-procs-lista"); lista.replaceChildren();
    (d.Linhas || []).forEach(function (l) { lista.appendChild(itemProc(l.ProcedimentoNome, l.ProcedimentoID)); });
    var pode = !!d.PodeAdicionarProcedimento;
    $("me-procs-add").hidden = !pode;
    $("me-procs-dica").textContent = pode ? "Dá para adicionar até a Documentação."
      : "Guia em " + (d.EtapaNome || "outra etapa") + ": só até a Documentação dá para adicionar.";
    $("me-proc-busca").value = ""; $("me-proc-add-btn").disabled = true;
    $("me-procs-status").textContent = "";
    fecharOpcoesProc();
    sec.hidden = false;
  }
  function fecharOpcoesProc() {
    var ul = $("me-proc-opcoes"); if (!ul) { return; }
    ul.replaceChildren(); ul.style.display = "none";
    $("me-proc-busca").setAttribute("aria-expanded", "false");
  }
  function buscarProc() {
    var termo = $("me-proc-busca").value.trim(), meu = ++procs.pedido;
    if (termo.length < 2) { fecharOpcoesProc(); return; }
    fetch("/buscar_procedimento?q=" + encodeURIComponent(termo))
      .then(function (r) { return r.ok ? r.json() : []; })
      .catch(function () { return []; })
      .then(function (itens) {
        if (meu !== procs.pedido) { return; }
        var ul = $("me-proc-opcoes"); ul.replaceChildren();
        if (!itens.length) {
          var vazio = document.createElement("li"); vazio.className = "me-proc-vazio";
          vazio.textContent = "Nenhum procedimento encontrado no MV."; ul.appendChild(vazio);
        }
        itens.forEach(function (p) {
          var li = document.createElement("li"); li.setAttribute("role", "option"); li.tabIndex = -1;
          li.textContent = p.ProcedimentoID + " - " + p.ProcedimentoNome;
          li.addEventListener("mousedown", function (ev) {
            ev.preventDefault();
            procs.escolhido = p;
            $("me-proc-busca").value = li.textContent;
            $("me-proc-add-btn").disabled = false;
            fecharOpcoesProc();
          });
          ul.appendChild(li);
        });
        ul.style.display = "block";
        $("me-proc-busca").setAttribute("aria-expanded", "true");
      });
  }
  document.addEventListener("input", function (ev) {
    if (ev.target.id !== "me-proc-busca") { return; }
    procs.escolhido = null; $("me-proc-add-btn").disabled = true;
    clearTimeout(procs.timer); procs.timer = setTimeout(buscarProc, 250);
  });
  document.addEventListener("focusout", function (ev) {
    if (ev.target.id === "me-proc-busca") { setTimeout(fecharOpcoesProc, 150); }
  });
  document.addEventListener("click", function (ev) {
    if (!ev.target.closest || !ev.target.closest("#me-proc-add-btn")) { return; }
    var p = procs.escolhido, bt = $("me-proc-add-btn"), st = $("me-procs-status");
    if (!p || !procs.id) { return; }
    bt.disabled = true; st.textContent = "Adicionando…";
    fetch("/solicitacao/" + encodeURIComponent(procs.id) + "/procedimento", {
      method: "POST", headers: { "Content-Type": "application/json", "X-Requested-With": "fetch" },
      body: JSON.stringify({ ProcedimentoID: p.ProcedimentoID, ProcedimentoNome: p.ProcedimentoNome })
    })
      .then(function (r) { return r.json().catch(function () { return {}; }); })
      .then(function (res) {
        if (!res.ok) { throw new Error(res.erro || "Não foi possível adicionar."); }
        $("me-procs-lista").appendChild(itemProc(res.ProcedimentoNome, res.ProcedimentoID, true));
        $("me-proc-busca").value = ""; procs.escolhido = null; procs.mudou = true;
        st.textContent = "Procedimento adicionado à guia.";
      })
      .catch(function (err) { st.textContent = err.message; bt.disabled = false; });
  });

  // ------------------------------------------------ duplicar card (só SGI)
  var dup = { id: null, olho: "" };
  function montarDuplicar(id, info) {
    var sec = $("me-dup");
    if (!sec) { return; }
    dup = { id: id, olho: info.olho || "" };
    var bt = $("me-dup-btn");
    bt.disabled = !info.pode;
    $("me-dup-rot").textContent = info.olho ? "Duplicar para " + info.olho : "Duplicar";
    $("me-dup-dica").textContent = info.pode
      ? "Cria outro card desta guia só no SGI (não vai ao MV)" + (info.olho ? ", com o olho " + info.olho : "") +
        ", na mesma etapa e com os anexos. Máximo de 2 por paciente e procedimento."
      : (info.motivo || "Não dá para duplicar esta guia.");
    sec.hidden = false;
  }
  document.addEventListener("click", async function (ev) {
    if (!ev.target.closest || !ev.target.closest("#me-dup-btn")) { return; }
    var bt = $("me-dup-btn"), dica = $("me-dup-dica");
    if (!dup.id || bt.disabled) { return; }
    var msg = "Criar outro card da guia " + dup.id + (dup.olho ? " para o olho " + dup.olho : "") + "? Fica só no SGI.";
    var ok = window.confirmar ? await window.confirmar(msg) : confirm(msg);
    if (!ok) { return; }
    bt.disabled = true; dica.textContent = "Duplicando…";
    try {
      var r = await fetch("/solicitacao/" + encodeURIComponent(dup.id) + "/duplicar",
                          { method: "POST", headers: { "X-Requested-With": "fetch" } });
      var res = await r.json().catch(function () { return {}; });
      if (!res.ok) { throw new Error(res.erro || "Não foi possível duplicar."); }
      dica.textContent = "Card " + res.SolicitacaoID + " criado" + (res.Olho ? " (" + res.Olho + ")" : "") + ". Fecha para ver na lista.";
      procs.mudou = true;
    } catch (err) {
      dica.textContent = err.message; bt.disabled = false;
    }
  });

  window.fecharModalEdicao = function () {
    var modal = $("modal-edicao");
    if (!modal || modal.hidden) { return; }
    // Procedimento novo: o card de trás precisa mostrar.
    if (procs.mudou) { procs.mudou = false; window.location.reload(); return; }
    modal.hidden = true;
    modal.style.display = "none";
    document.body.style.overflow = "";
    $("lista_convenios").style.display = "none";
    if (focoAnterior && focoAnterior.focus) { try { focoAnterior.focus(); } catch (e) { /* saiu do DOM */ } }
  };

  // ---------------------------------------------------------------- ligar
  document.addEventListener("DOMContentLoaded", function () {
    var modal = $("modal-edicao"), form = $("form-edicao");
    if (!modal || !form) { return; }

    modal.addEventListener("click", function (ev) { if (ev.target === modal) { window.fecharModalEdicao(); } });
    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && !modal.hidden && $("lista_convenios").style.display !== "block") { window.fecharModalEdicao(); }
    });

    modal.querySelectorAll("[data-lado]").forEach(function (b) {
      b.addEventListener("click", function () { marcarLado(b.dataset.lado); });
    });

    $("telefone").addEventListener("input", function (ev) {
      ev.target.value = formatarFone(ev.target.value);
      erroCampo("telefone", "me-dica-fone", "");
      atualizarMudancas();
    });

    form.addEventListener("submit", async function (ev) {
      ev.preventDefault();
      var ok = true;
      var fone = soDigitos($("telefone").value);
      if (fone && (fone.length < 10 || fone.length > 11)) {
        erroCampo("telefone", "me-dica-fone", "Telefone com DDD: 10 ou 11 dígitos.");
        ok = false;
      }
      if ($("convenio_busca").value.trim() && !$("convenio_nome").value) {
        erroCampo("convenio_busca", "me-dica-convenio", "Escolha o convênio na lista.");
        ok = false;
      }
      if (!ok) { return; }
      var a = atuais();
      if (original && a.convenio === original.convenio && a.lado === original.lado && a.fone === original.fone
          && a.orientador === original.orientador && a.cid === original.cid && a.lados === original.lados) {
        window.fecharModalEdicao();
        return;
      }

      var corpo = {
        SolicitacaoID: $("solicitacao_id").value,
        ConvenioCod: $("convenio_cod").value,
        ConvenioNome: $("convenio_nome").value,
        PacienteTelefone: $("telefone").value,
      };
      if ($("me-orientador")) { corpo.OrientadorID = $("me-orientador").value || null; }
      if ($("me-cid")) { corpo.CID = codigoCid($("me-cid").value); }
      // Sem a chave, o servidor não mexe no olho (as linhas guardam o seu).
      if (!divisao.multi) { corpo.Lateralidade = $("lateralidade").value; }
      // Antes o olho marcado em cada linha só valia para "Separar em dois
      // cards": salvar descartava. Agora vai junto, linha a linha.
      else if (a.lados !== original.lados) { corpo.Lados = divisao.lados; }
      var botao = $("me-salvar");
      botao.disabled = true; botao.textContent = "Salvando…";
      try {
        var resp = await fetch("/editar_solicitacao", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(corpo),
        });
        var r = await resp.json();
        if (r.sucesso) {
          // Guia agendada: diz se o aviso no MV acompanhou a troca de convênio.
          alert("Dados do paciente atualizados." + (r.aviso_mv ? "\n\n" + r.aviso_mv : ""));
          window.fecharModalEdicao();
          location.reload();
          return;
        }
        alert("Erro ao salvar: " + (r.mensagem || "verifique o servidor."));
      } catch (err) {
        console.error(err);
        alert("Erro de comunicação com o servidor.");
      }
      botao.disabled = false; botao.textContent = "Salvar alterações";
    });

    iniciarConvenio();
    iniciarCid();
  });

  // ------------------------------------------------------------ CID (combobox)
  // Guarda só o código ("H251"); a lista mostra código e descrição.
  function codigoCid(v) {
    return ((v || "").trim().split(/[\s-]/)[0] || "").replace(/\./g, "").toUpperCase();
  }

  function iniciarCid() {
    var campo = $("me-cid"), lista = $("me-cid-lista");
    if (!campo || !lista) { return; }
    var espera = null, pedido = 0;
    function fechar() { lista.style.display = "none"; campo.setAttribute("aria-expanded", "false"); }
    campo.addEventListener("input", function () {
      atualizarMudancas();
      clearTimeout(espera);
      var q = campo.value.trim();
      if (q.length < 2) { fechar(); return; }
      espera = setTimeout(async function () {
        var meu = ++pedido;
        try {
          var r = await fetch("/buscar_cid?q=" + encodeURIComponent(q));
          var itens = await r.json();
          if (meu !== pedido) { return; }
          lista.replaceChildren();
          (itens || []).forEach(function (it) {
            var li = document.createElement("li");
            li.setAttribute("role", "option");
            li.textContent = it.CidCodigo + " - " + (it.CidNome || "");
            li.addEventListener("mousedown", function (ev) {
              ev.preventDefault();
              campo.value = it.CidCodigo + " - " + (it.CidNome || "");
              fechar();
              atualizarMudancas();
            });
            lista.appendChild(li);
          });
          lista.style.display = itens && itens.length ? "block" : "none";
          campo.setAttribute("aria-expanded", itens && itens.length ? "true" : "false");
        } catch (e) { fechar(); }
      }, 250);
    });
    campo.addEventListener("blur", function () { setTimeout(fechar, 150); });
  }

  // ---------------------------------------------------- convênio (combobox)
  function iniciarConvenio() {
    var busca = $("convenio_busca"), lista = $("lista_convenios");
    var cod = $("convenio_cod"), nome = $("convenio_nome"), limpar = $("btn-limpar-convenio");
    var espera = null, ativo = -1, pedido = 0;

    function abrirLista(aberta) {
      lista.style.display = aberta ? "block" : "none";
      busca.setAttribute("aria-expanded", aberta ? "true" : "false");
      if (!aberta) { ativo = -1; }
    }
    function escolher(c) {
      busca.value = c.ConvenioCod + " - " + c.ConvenioNome;
      cod.value = c.ConvenioCod; nome.value = c.ConvenioNome;
      limpar.classList.add("visivel");
      abrirLista(false);
      erroCampo("convenio_busca", "me-dica-convenio", "");
      atualizarMudancas();
    }
    function destacar(i) {
      var itens = lista.querySelectorAll("[role=option]");
      if (!itens.length) { return; }
      ativo = (i + itens.length) % itens.length;
      itens.forEach(function (li, j) { li.classList.toggle("is-ativo", j === ativo); li.setAttribute("aria-selected", j === ativo ? "true" : "false"); });
      itens[ativo].scrollIntoView({ block: "nearest" });
    }

    busca.addEventListener("input", function () {
      // Mexeu no texto: o convênio escolhido deixa de valer até escolher de novo.
      cod.value = ""; nome.value = "";
      limpar.classList.toggle("visivel", !!busca.value.trim());
      atualizarMudancas();
      clearTimeout(espera);
      var termo = busca.value.trim();
      if (termo.length < 2 && !/^\d+$/.test(termo)) { abrirLista(false); return; }
      espera = setTimeout(async function () {
        var meu = ++pedido;
        try {
          var r = await fetch("/buscar_convenio?q=" + encodeURIComponent(termo));
          var convs = await r.json();
          if (meu !== pedido) { return; }
          lista.replaceChildren();
          if (!convs.length) {
            var vazio = document.createElement("li");
            vazio.className = "me-combo__vazio"; vazio.textContent = "Nenhum convênio encontrado.";
            lista.appendChild(vazio);
          }
          convs.slice(0, 50).forEach(function (c) {
            var li = document.createElement("li");
            li.setAttribute("role", "option");
            var b = document.createElement("span"); b.className = "me-mono"; b.textContent = c.ConvenioCod;
            li.appendChild(b); li.appendChild(document.createTextNode(" " + c.ConvenioNome));
            li.addEventListener("mousedown", function (e) { e.preventDefault(); escolher(c); });
            lista.appendChild(li);
          });
          abrirLista(true);
        } catch (err) { console.error("Busca de convênio:", err); abrirLista(false); }
      }, 250);
    });

    busca.addEventListener("keydown", function (ev) {
      if (lista.style.display !== "block") { return; }
      if (ev.key === "ArrowDown") { ev.preventDefault(); destacar(ativo + 1); }
      else if (ev.key === "ArrowUp") { ev.preventDefault(); destacar(ativo - 1); }
      else if (ev.key === "Enter" && ativo >= 0) {
        ev.preventDefault();
        lista.querySelectorAll("[role=option]")[ativo].dispatchEvent(new MouseEvent("mousedown"));
      } else if (ev.key === "Escape") { ev.stopPropagation(); abrirLista(false); }
    });
    busca.addEventListener("blur", function () { setTimeout(function () { abrirLista(false); }, 120); });

    limpar.addEventListener("click", function () {
      busca.value = ""; cod.value = ""; nome.value = "";
      limpar.classList.remove("visivel");
      abrirLista(false); atualizarMudancas(); busca.focus();
    });
  }
})();
