/* Portal de treinamento: busca, filtro por categoria, player e (gestor) categorias e envio de vídeo.
   O vídeo sobe em partes de 8 MB (o nginx recusa requisição acima de 32 MB). */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var raiz = $("tr");
  if (!raiz) return;
  var gestor = raiz.dataset.gestor === "1";
  var PARTE = 8 * 1024 * 1024;

  function json(url, corpo) {
    return fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(corpo || {}) })
      .then(function (r) { return r.json().catch(function () { return { ok: false, erro: "Erro " + r.status }; }); });
  }
  function abrir(d) { if (d.showModal) d.showModal(); else d.setAttribute("open", ""); }
  document.querySelectorAll(".tr-dlg").forEach(function (d) {
    d.addEventListener("click", function (ev) {
      if (ev.target === d || ev.target.closest("[data-fechar]")) { ev.preventDefault(); d.close(); }
    });
  });

  // ------------------------------------------------------------ filtro e busca
  var catAtiva = "";
  function filtrar() {
    var q = ($("trBusca").value || "").trim().toLowerCase();
    var algum = false;
    document.querySelectorAll(".tr-cat").forEach(function (sec) {
      var naCat = !catAtiva || sec.dataset.cat === catAtiva;
      var vis = 0;
      sec.querySelectorAll(".tr-video").forEach(function (v) {
        var ok = naCat && (!q || v.dataset.busca.indexOf(q) >= 0);
        v.hidden = !ok; if (ok) vis++;
      });
      sec.hidden = !naCat || (q && !vis);
      if (!sec.hidden) algum = true;
    });
    $("trSemResultado").hidden = algum || !document.querySelector(".tr-cat");
  }
  $("trBusca").addEventListener("input", filtrar);
  document.querySelectorAll(".tr-chip").forEach(function (b) {
    b.addEventListener("click", function () {
      catAtiva = b.dataset.cat;
      document.querySelectorAll(".tr-chip").forEach(function (x) { x.classList.toggle("is-ativo", x === b); });
      filtrar();
    });
  });

  // ------------------------------------------------------------ player
  var player = $("trPlayer"), video = $("trVideo"), atual = null;
  function assistir(card) {
    atual = card;
    var sec = card.closest(".tr-cat");
    $("trPlayerTitulo").textContent = card.dataset.titulo;
    $("trPlayerCat").textContent = sec.querySelector(".tr-cat__nome").textContent;
    $("trPlayerDesc").textContent = card.dataset.descricao || "";
    var lista = $("trPlayerLista");
    lista.innerHTML = "";
    sec.querySelectorAll(".tr-video").forEach(function (c) {
      var li = document.createElement("li");
      li.className = (c === card ? "is-atual " : "") + (c.classList.contains("is-visto") ? "is-visto" : "");
      var b = document.createElement("button");
      b.type = "button"; b.textContent = c.dataset.titulo;
      b.addEventListener("click", function () { assistir(c); });
      li.appendChild(b); lista.appendChild(li);
    });
    video.src = "/treinamento/video/" + card.dataset.id;
    if (!player.open) abrir(player);
    video.play().catch(function () {});
  }
  player.addEventListener("close", function () { video.pause(); video.removeAttribute("src"); video.load(); });
  // Assistido: depois de 90% do vídeo (ou no fim).
  function marcarVisto() {
    if (!atual || atual.classList.contains("is-visto")) return;
    var card = atual;
    card.classList.add("is-visto");
    var li = $("trPlayerLista").querySelector(".is-atual"); if (li) li.classList.add("is-visto");
    var n = $("trVistos"); if (n) n.textContent = String(document.querySelectorAll(".tr-video.is-visto").length);
    json("/treinamento/assistido/" + card.dataset.id);
  }
  video.addEventListener("timeupdate", function () { if (video.duration && video.currentTime / video.duration >= 0.9) marcarVisto(); });
  video.addEventListener("ended", function () {
    marcarVisto();
    var prox = atual && atual.nextElementSibling;
    while (prox && prox.hidden) prox = prox.nextElementSibling;
    if (prox) assistir(prox);
  });
  raiz.addEventListener("click", function (ev) {
    var b = ev.target.closest(".js-assistir"); if (b) assistir(b.closest(".tr-video"));
  });

  if (!gestor) return;

  // ------------------------------------------------------------ categorias
  var dlgCat = $("trDlgCat"), formCat = $("trFormCat"), catId = null;
  function erro(form, msg) { var p = form.querySelector(".tr-erro"); p.textContent = msg || ""; p.hidden = !msg; }
  function abrirCat(dados) {
    catId = dados ? dados.id : null;
    $("trCatTitulo").textContent = dados ? "Editar categoria" : "Nova categoria";
    formCat.nome.value = dados ? dados.nome : "";
    formCat.descricao.value = dados ? dados.descricao : "";
    formCat.ordem.value = dados ? dados.ordem : (document.querySelectorAll(".tr-cat").length + 1);
    erro(formCat); abrir(dlgCat); formCat.nome.focus();
  }
  $("trNovaCat").addEventListener("click", function () { abrirCat(null); });
  formCat.addEventListener("submit", function (ev) {
    ev.preventDefault();
    json("/treinamento/categoria" + (catId ? "/" + catId : ""),
         { nome: formCat.nome.value, descricao: formCat.descricao.value, ordem: formCat.ordem.value })
      .then(function (r) { if (r.ok) location.reload(); else erro(formCat, r.erro); });
  });
  raiz.addEventListener("click", function (ev) {
    var e = ev.target.closest(".js-cat-editar");
    if (e) { abrirCat({ id: e.dataset.id, nome: e.dataset.nome, descricao: e.dataset.descricao, ordem: e.dataset.ordem }); return; }
    var x = ev.target.closest(".js-cat-excluir");
    if (x && confirm('Excluir a categoria "' + x.dataset.nome + '"?')) {
      json("/treinamento/categoria/" + x.dataset.id + "/excluir").then(function (r) { if (r.ok) location.reload(); else alert(r.erro); });
      return;
    }
    var ve = ev.target.closest(".js-video-editar");
    if (ve) { abrirVideo(ve.closest(".tr-video")); return; }
    var vx = ev.target.closest(".js-video-excluir");
    if (vx) {
      var card = vx.closest(".tr-video");
      if (confirm('Excluir o vídeo "' + card.dataset.titulo + '"? O arquivo é apagado do servidor.')) {
        json("/treinamento/video/" + card.dataset.id + "/excluir").then(function (r) { if (r.ok) location.reload(); else alert(r.erro); });
      }
    }
  });

  // ------------------------------------------------------------ vídeo: enviar / editar
  var dlgVid = $("trDlgVideo"), formVid = $("trFormVideo"), previa = $("trPrevia");
  var arquivo = null, duracao = null, capa = null, editando = null, enviando = false;
  function abrirVideo(card) {
    editando = card || null;
    arquivo = null; duracao = null; capa = null;
    formVid.reset(); erro(formVid);
    $("trVideoTitulo").textContent = card ? "Editar vídeo" : "Enviar vídeo";
    $("trArquivoNome").textContent = card ? "Trocar a capa (opcional): escolha o mesmo vídeo" : "Escolher o vídeo";
    $("trArquivoBox").hidden = false;
    previa.hidden = true; previa.removeAttribute("src");
    formVid.querySelector(".tr-progresso").hidden = true;
    $("trEnviar").disabled = false; $("trEnviar").textContent = card ? "Salvar" : "Enviar";
    if (card) {
      formVid.titulo.value = card.dataset.titulo; formVid.descricao.value = card.dataset.descricao;
      formVid.categoria.value = card.dataset.cat; formVid.ordem.value = card.dataset.ordem || 0;
    } else {
      var c = catAtiva || ""; if (c) formVid.categoria.value = c;
    }
    abrir(dlgVid);
  }
  var bNovo = $("trNovoVideo"); if (bNovo) bNovo.addEventListener("click", function () { abrirVideo(null); });
  dlgVid.addEventListener("cancel", function (ev) { if (enviando) ev.preventDefault(); });
  dlgVid.addEventListener("click", function (ev) {
    if (enviando && (ev.target === dlgVid || ev.target.closest("[data-fechar]"))) { ev.stopImmediatePropagation(); ev.preventDefault(); }
  }, true);

  // Lê duração e tira a capa (quadro em ~10% do vídeo) no próprio navegador.
  function escolher(f) {
    if (!f) return;
    arquivo = f; duracao = null; capa = null;
    $("trArquivoNome").textContent = f.name + " · " + (f.size / 1048576).toFixed(0) + " MB";
    if (!formVid.titulo.value) formVid.titulo.value = f.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ");
    var url = URL.createObjectURL(f);
    previa.hidden = false; previa.src = url;
    previa.onloadedmetadata = function () {
      duracao = previa.duration && isFinite(previa.duration) ? Math.round(previa.duration) : null;
      try { previa.currentTime = Math.min(Math.max((previa.duration || 10) * 0.1, 1), 30); } catch (e) { /* sem capa */ }
    };
    previa.onseeked = function () {
      try {
        var w = 640, h = Math.round(w * (previa.videoHeight || 360) / (previa.videoWidth || 640));
        var cv = document.createElement("canvas"); cv.width = w; cv.height = h;
        cv.getContext("2d").drawImage(previa, 0, 0, w, h);
        capa = cv.toDataURL("image/jpeg", 0.8);
      } catch (e) { capa = null; }
    };
  }
  formVid.arquivo.addEventListener("change", function () { escolher(formVid.arquivo.files[0]); });
  var box = $("trArquivoBox");
  ["dragenter", "dragover"].forEach(function (t) { box.addEventListener(t, function (ev) { ev.preventDefault(); box.classList.add("is-sobre"); }); });
  ["dragleave", "drop"].forEach(function (t) { box.addEventListener(t, function () { box.classList.remove("is-sobre"); }); });
  box.addEventListener("drop", function (ev) { ev.preventDefault(); escolher(ev.dataTransfer.files[0]); });

  function progresso(feito, total, txt) {
    var p = formVid.querySelector(".tr-progresso"); p.hidden = false;
    var pct = total ? Math.floor(feito * 100 / total) : 0;
    p.querySelector("span").style.width = pct + "%";
    p.querySelector("small").textContent = txt || (pct + "% · " + (feito / 1048576).toFixed(0) + " de " + (total / 1048576).toFixed(0) + " MB");
  }
  function enviarParte(token, inicio, tentativa) {
    var fatia = arquivo.slice(inicio, inicio + PARTE);
    return fetch("/treinamento/upload/" + token + "/parte?inicio=" + inicio, { method: "POST", body: fatia,
      headers: { "Content-Type": "application/octet-stream" } })
      .then(function (r) { return r.json().catch(function () { return { ok: false, erro: "Erro " + r.status }; }); })
      .catch(function () { return { ok: false, erro: "Falha de rede", rede: true }; })
      .then(function (r) {
        if (r.ok) return r.recebido;
        if (tentativa < 3) return new Promise(function (ok) { setTimeout(ok, 1500 * (tentativa + 1)); })
          .then(function () { return enviarParte(token, r.recebido != null ? r.recebido : inicio, tentativa + 1); });
        throw new Error(r.erro || "Falha ao enviar");
      });
  }
  formVid.addEventListener("submit", function (ev) {
    ev.preventDefault();
    if (enviando) return;
    erro(formVid);
    var meta = { titulo: formVid.titulo.value, categoria: formVid.categoria.value, descricao: formVid.descricao.value,
                 ordem: formVid.ordem.value, duracao: duracao, capa: capa };
    if (editando) {
      json("/treinamento/video/" + editando.dataset.id + "/editar", meta)
        .then(function (r) { if (r.ok) location.reload(); else erro(formVid, r.erro); });
      return;
    }
    if (!arquivo) { erro(formVid, "Escolha o vídeo."); return; }
    enviando = true; $("trEnviar").disabled = true; $("trEnviar").textContent = "Enviando…";
    json("/treinamento/upload/iniciar", { nome: arquivo.name, tamanho: arquivo.size }).then(function (r) {
      if (!r.ok) throw new Error(r.erro);
      var token = r.token;
      var laco = function (inicio) {
        progresso(inicio, arquivo.size);
        if (inicio >= arquivo.size) return token;
        return enviarParte(token, inicio, 0).then(laco);
      };
      return laco(0);
    }).then(function (token) {
      progresso(arquivo.size, arquivo.size, "Concluindo…");
      return json("/treinamento/upload/" + token + "/concluir", meta);
    }).then(function (r) {
      if (!r.ok) throw new Error(r.erro);
      enviando = false; location.reload();
    }).catch(function (e) {
      enviando = false; $("trEnviar").disabled = false; $("trEnviar").textContent = "Enviar";
      erro(formVid, e.message || "Não foi possível enviar.");
    });
  });
  window.addEventListener("beforeunload", function (ev) { if (enviando) { ev.preventDefault(); ev.returnValue = ""; } });
})();
