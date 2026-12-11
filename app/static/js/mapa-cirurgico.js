/* Mapa cirúrgico — recursos portados do mapa do Intelectah.

   - Ferramentas da cirurgia na gaveta (rastrear, imprimir, pré-internação,
     etapa, pendência, nota, anexos e, para quem tem o módulo "Ações no mapa
     cirúrgico", trocar horário/sala, alterar duração, suspender e cancelar).
   - Clique em horário vazio: agendar ali uma solicitação Liberada.
   - Arrastar um bloco para outro horário/sala: transferência.
   - Horário livre: busca de janelas para uma duração.
   - Linha do "agora" na visão linha do tempo.

   As ações que gravam no MV passam por /central/cirurgia/aviso/<n>/<ação>,
   que respeita a trava SGC_MAPA_ESCRITA_MV: desligada, só valida. */
(function () {
  "use strict";
  var CFG = window.MAPA_CIR || {};
  var modal = document.getElementById("mcModal");
  var corpo = document.getElementById("mcModalCorpo");
  var titulo = document.getElementById("mcModalTit");
  var faixaModo = document.getElementById("mcModo");
  if (!modal) return;

  var opcoes = null;           // motivos, salas, etapas (carregadas uma vez)
  var atual = null;            // JSON da cirurgia aberta na gaveta
  var modo = null;             // {tipo:'transferir', info} enquanto marca no mapa

  var ESC = function (t) {
    return String(t == null ? "" : t).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  };
  var avisar = function (t, tipo) {
    var tom = { sucesso: "ok", erro: "erro", aviso: "atencao" }[tipo] || "info";
    if (window.notificar) { window.notificar({ titulo: t, tom: tom }); }
    else if (window.avisar) { window.avisar(t); } else { alert(t); }
  };
  function carregarOpcoes() {
    if (opcoes) return Promise.resolve(opcoes);
    return fetch("/central/cirurgia/opcoes", { headers: { "X-Requested-With": "fetch" } })
      .then(function (r) { return r.json(); })
      .then(function (j) { opcoes = j; return j; });
  }

  // ------------------------------------------------------------- diálogo
  function abrirModal(tit, html) {
    titulo.textContent = tit;
    corpo.innerHTML = html;
    modal.hidden = false;
    var f = corpo.querySelector("input:not([type=hidden]), select, textarea, button");
    if (f) f.focus();
  }
  function fecharModal() { modal.hidden = true; corpo.innerHTML = ""; }
  modal.addEventListener("click", function (ev) { if (ev.target.closest("[data-fechar]")) fecharModal(); });
  document.addEventListener("keydown", function (ev) {
    if (ev.key !== "Escape") return;
    if (!modal.hidden) { ev.stopImmediatePropagation(); fecharModal(); }
    else if (modo) { sairModo(); }
  }, true);

  function opts(lista, sel, vazio) {
    return (vazio ? '<option value="">' + ESC(vazio) + "</option>" : "") + lista.map(function (o) {
      return '<option value="' + ESC(o.cod) + '"' + (String(o.cod) === String(sel) ? " selected" : "") + ">" + ESC(o.nome) + "</option>";
    }).join("");
  }
  function duracoes(sel) {
    var h = "";
    for (var m = 15; m <= 12 * 60; m += 15) {
      var t = (m >= 60 ? Math.floor(m / 60) + "h" + (m % 60 ? String(m % 60).padStart(2, "0") : "") : m + " min");
      h += '<option value="' + m + '"' + (m === Number(sel) ? " selected" : "") + ">" + t + "</option>";
    }
    return h;
  }
  function enviarJSON(url, dados) {
    return fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(dados) })
      .then(function (r) { return r.json().catch(function () { return { ok: false, erro: "Resposta inválida do servidor." }; }); });
  }
  function resultadoMV(j, recarregar) {
    if (!j.ok) { avisar(j.erro || "Não foi possível concluir.", "erro"); return false; }
    if (j.conflito) return "conflito";
    avisar(j.aviso, j.gravado ? "sucesso" : "aviso");
    fecharModal();
    if (j.gravado && recarregar !== false) setTimeout(function () { location.reload(); }, 900);
    return true;
  }

  // ---------------------------------------------------------- ferramentas
  function botao(acao, icone, rotulo, opc) {
    opc = opc || {};
    return '<button type="button" class="btn btn--sm btn--block' + (opc.perigo ? " mc-btn--perigo" : "") +
      '" data-ferr="' + acao + '"><i class="fa-solid ' + icone + '" aria-hidden="true"></i> ' + ESC(rotulo) + "</button>";
  }
  // Cirurgia Agendada e Realizada não se movem à mão (app/utils/fluxo.py, TRAVADAS_MANUAL).
  function travadaNoSGI(fase) {
    var f = String(fase || "").trim().toUpperCase();
    return ["CIRURGIA AGENDADA", "CIRURGIA REALIZADA", "AGENDADO", "REALIZADO"].indexOf(f) >= 0;
  }
  function grupo(titulo, html) {
    return '<div class="mc-ferr__grupo"><h4 class="mc-ferr__tit">' + titulo + "</h4>" + html + "</div>";
  }
  function montarFerramentas(x) {
    var alvo = document.querySelector('[data-r="ferramentas"]');
    if (!alvo) return;
    var h = grupo("Cirurgia",
      botao("imprimir", "fa-file-lines", "Resumo para impressão") +
      botao("pre", "fa-bed", "Pré-internação"));
    if (x.sid) {
      h += grupo("Solicitação " + ESC(x.sid) + (x.sidVia ? ' <span class="mc-ferr__via">' + ESC(x.sidVia) + "</span>" : ""),
        botao("rastrear", "fa-route", "Rastrear pedido") +
        (CFG.pode_sga ? (travadaNoSGI(x.fase) ? '<p class="mc-ferr__nota">Em ' + ESC(x.fase) + ": a etapa só muda pelas ações do MV abaixo.</p>"
                                              : botao("fase", "fa-right-left", "Alterar etapa") +
                                                botao("pendencia", "fa-circle-exclamation", "Registrar pendência")) +
                        botao("nota", "fa-note-sticky", "Tomar nota") : "") +
        (CFG.pode_historico ? '<a class="btn btn--sm btn--block" href="/historico/' + encodeURIComponent(x.sid) +
        '"><i class="fa-solid fa-paperclip" aria-hidden="true"></i> Anexos e comentários</a>' : ""));
    }
    if (CFG.pode_mv) {
      if (x.sit === "C" || x.sit === "R") {
        h += grupo("No MV", '<p class="mc-ferr__nota">Cirurgia ' + (x.sit === "C" ? "cancelada" : "realizada") +
                            ": não pode mais ser alterada no MV.</p>");
      } else if (x.sit === "S") {
        // Suspensa: a guia está em Cirurgia Suspensa no SGI e reagenda por lá (aviso novo).
        h += grupo("No MV", '<p class="mc-ferr__nota">Cirurgia suspensa. Para reagendar, use “Reagendar cirurgia” ' +
                            "na guia (etapa Cirurgia Suspensa): o SGI cria um aviso novo.</p>" +
          botao("cancelar", "fa-ban", "Cancelar cirurgia", { perigo: true }));
      } else {
        h += grupo("No MV",
          botao("transferir", "fa-right-left", "Transferir (horário / sala)") +
          botao("duracao", "fa-hourglass-half", "Alterar duração") +
          botao("observacao", "fa-pen-to-square", "Alterar observação") +
          botao("suspender", "fa-pause", "Suspender cirurgia", { perigo: true }) +
          botao("cancelar", "fa-ban", "Cancelar cirurgia", { perigo: true }));
      }
    }
    alvo.innerHTML = h;
    var atalhos = document.querySelector('[data-r="atalhos"]');
    if (atalhos) {
      atalhos.innerHTML = (CFG.pode_mv && x.sit !== "C" && x.sit !== "R")
        ? '<button type="button" class="btn btn--primary btn--sm" data-ferr="transferir">' +
          '<i class="fa-solid fa-right-left" aria-hidden="true"></i> Transferir</button>'
        : "";
    }
  }
  document.addEventListener("click", function (ev) {
    var b = ev.target.closest(".cir-bloco[data-info]");
    if (b && !modo) { atual = JSON.parse(b.dataset.info); montarFerramentas(atual); }
  });
  // Achada a solicitação do SGC (pelo aviso ou pelo atendimento), liga
  // as ações dela. Preferência: a ligada pelo aviso, depois pelo atendimento.
  document.addEventListener("mc:relacoes", function (ev) {
    if (!atual || String(ev.detail.aviso) !== String(atual.aviso)) return;
    var s = (ev.detail.solicitacoes || [])[0];
    if (s && !atual.sid) { atual.sid = s.SolicitacaoID; }
    if (s) { atual.sidVia = s.VinculoNome; if (!atual.fase) atual.fase = s.Status; }
    montarFerramentas(atual);
  });
  document.addEventListener("click", function (ev) {
    var f = ev.target.closest("[data-ferr]");
    if (!f || !atual) return;
    var acao = f.dataset.ferr;
    ({ rastrear: rastrear, imprimir: imprimir, pre: preInternacao, fase: alterarFase, pendencia: pendencia,
       nota: nota, transferir: function (x) { transferir(x); }, duracao: alterarDuracao, suspender: suspender,
       observacao: alterarObservacao,
       cancelar: cancelar })[acao](atual);
  });

  function cabecalho(x) {
    return '<p class="mc-modal__sub"><strong>' + ESC(x.paciente) + "</strong> · " + ESC(x.sala) + " · " +
           ESC(x.faixa) + " · aviso nº " + ESC(x.aviso) + "</p>";
  }

  function rastrear(x) {
    abrirModal("Acompanhamento do pedido", cabecalho(x) + '<p class="mc-modal__carregando">Carregando…</p>');
    fetch("/central/cirurgia/rastreio/" + encodeURIComponent(x.sid)).then(function (r) { return r.json(); })
      .then(function (j) {
        var h = cabecalho(x) + '<ol class="mc-trilha">' + j.etapas.map(function (e, i) {
          var ult = i === j.etapas.length - 1;
          return '<li class="' + (ult ? "is-atual" : "is-feito") + '"><strong>' + ESC(e.status) + "</strong>" +
                 '<span class="mc-trilha__data">' + ESC(e.data) + "</span>" +
                 (e.comentario ? '<span class="mc-trilha__obs">' + ESC(e.comentario) + "</span>" : "") + "</li>";
        }).join("") + "</ol>" +
          (CFG.pode_historico ? '<p class="mc-modal__acoes"><a class="btn" href="/historico/' + encodeURIComponent(x.sid) + '">Abrir solicitação</a></p>' : "");
        corpo.innerHTML = h;
      }).catch(function () { corpo.innerHTML = cabecalho(x) + "<p>Não foi possível carregar o histórico.</p>"; });
  }

  function imprimir(x) {
    window.open((window.SGA_URL||String)("/central/cirurgia/aviso/" + x.aviso + "/resumo?dia=" + encodeURIComponent(x.dia)), "_blank");
  }

  var CAMPOS_PRE = [["Anestesista", "Anestesista"], ["Instrumentador", "Instrumentador"],
    ["FornecedorOpme", "Fornecedor OPME"], ["Circulante", "Circulante"], ["Quarto", "Nº do quarto"],
    ["TipoLeito", "Tipo de leito (retorno)"], ["Observacoes", "Observações"]];
  function preInternacao(x) {
    abrirModal("Pré-internação", cabecalho(x) + '<p class="mc-modal__carregando">Carregando…</p>');
    fetch("/central/cirurgia/aviso/" + x.aviso + "/pre_internacao").then(function (r) { return r.json(); })
      .then(function (j) {
        var d = j.dados || {};
        corpo.innerHTML = cabecalho(x) + '<form class="mc-form" id="mcPre"><fieldset' + (CFG.pode_sga ? "" : " disabled") + ' style="border:0;padding:0;margin:0;display:contents">' + CAMPOS_PRE.map(function (c) {
          var v = d[c[0]] || (c[0] === "Anestesista" ? x.anestesista : "") || "";
          return '<label>' + ESC(c[1]) + (c[0] === "Observacoes"
            ? '<textarea name="' + c[0] + '" rows="3" maxlength="500">' + ESC(v) + "</textarea>"
            : '<input name="' + c[0] + '" value="' + ESC(v) + '" maxlength="120">') + "</label>";
        }).join("") + "</fieldset>" + (d.AtualizadoEm ? '<p class="mc-modal__nota">Atualizado por ' + ESC(d.AtualizadoPor || "") + " em " + ESC(d.AtualizadoEm) + "</p>" : "") +
          '<p class="mc-modal__acoes"><button type="button" class="btn" data-fechar>Fechar</button>' +
          (CFG.pode_sga ? '<button type="submit" class="btn btn--primary">Salvar</button>' : "") + "</p></form>";
        corpo.querySelector("#mcPre").addEventListener("submit", function (ev) {
          ev.preventDefault();
          var dados = {}; new FormData(ev.target).forEach(function (v, k) { dados[k] = v; });
          enviarJSON("/central/cirurgia/aviso/" + x.aviso + "/pre_internacao", dados).then(function (r) {
            if (r.ok) { avisar("Pré-internação salva.", "sucesso"); fecharModal(); } else avisar("Não foi possível salvar.", "erro");
          });
        });
      });
  }

  function alterarFase(x) {
    carregarOpcoes().then(function (o) {
      abrirModal("Alterar etapa no SGI", cabecalho(x) +
        '<form class="mc-form" id="mcFase"><label>Etapa atual<input value="' + ESC(x.fase || "—") + '" disabled></label>' +
        '<label>Nova etapa *<select name="StatusID" required>' +
        opts(o.etapas.map(function (e) { return { cod: e.StatusID, nome: e.StatusNome }; }), "", "Selecione…") + "</select></label>" +
        '<label class="mc-form__largo" id="mcMotivoNR" hidden><span>Motivo *</span><textarea name="motivo" rows="3" maxlength="240"></textarea></label>' +
        '<p class="mc-modal__acoes"><button type="button" class="btn" data-fechar>Fechar</button>' +
        '<button type="submit" class="btn btn--primary">Mover</button></p></form>');
      var formFase = corpo.querySelector("#mcFase");
      // "Não Realizará" (17) pede o motivo, obrigatório.
      // "Não Realizará" (17) e "Pendente" (7) pedem o motivo, obrigatório.
      formFase.StatusID.addEventListener("change", function () {
        var v = formFase.StatusID.value, bloco = corpo.querySelector("#mcMotivoNR");
        bloco.hidden = v !== "17" && v !== "7";
        bloco.querySelector("span").textContent = v === "7" ? "Motivo da pendência *" : "Motivo de não realizar *";
      });
      formFase.addEventListener("submit", function (ev) {
        ev.preventDefault();
        var motivo = (ev.target.motivo.value || "").trim();
        if ((ev.target.StatusID.value === "17" || ev.target.StatusID.value === "7") && !motivo) { avisar("Informe o motivo.", "erro"); ev.target.motivo.focus(); return; }
        var fd = new FormData(); fd.append("SolicitacaoID", x.sid); fd.append("StatusID", ev.target.StatusID.value);
        if (motivo) fd.append("MotivoEtapa", motivo);
        fetch("/mover_status", { method: "POST", body: fd }).then(function (r) {
          return r.text().then(function (t) {
            if (r.ok) { avisar("Etapa alterada.", "sucesso"); fecharModal(); setTimeout(function () { location.reload(); }, 800); }
            else avisar(t.slice(0, 300) || "Não foi possível mover a etapa.", "erro");
          });
        });
      });
    });
  }

  function pendencia(x) {
    abrirModal("Registrar pendência", cabecalho(x) +
      '<form class="mc-form" id="mcPend"><label>Descrição *<textarea name="Descricao" rows="4" required maxlength="1000"></textarea></label>' +
      '<p class="mc-modal__nota">A solicitação vai para a etapa Pendente.</p>' +
      '<p class="mc-modal__acoes"><button type="button" class="btn" data-fechar>Fechar</button>' +
      '<button type="submit" class="btn btn--primary">Registrar</button></p></form>');
    corpo.querySelector("#mcPend").addEventListener("submit", function (ev) {
      ev.preventDefault();
      var fd = new FormData(); fd.append("SolicitacaoID", x.sid); fd.append("Descricao", ev.target.Descricao.value.trim());
      fetch("/pendencia/registrar", { method: "POST", body: fd }).then(function (r) { return r.json(); }).then(function (j) {
        if (j.success) { avisar("Pendência registrada.", "sucesso"); fecharModal(); } else avisar(j.error || "Não foi possível registrar.", "erro");
      });
    });
  }

  function nota(x) {
    abrirModal("Tomar nota", cabecalho(x) + '<p class="mc-modal__carregando">Carregando…</p>');
    fetch("/central/cirurgia/rastreio/" + encodeURIComponent(x.sid)).then(function (r) { return r.json(); }).then(function (j) {
      var etapa = j.etapas[j.etapas.length - 1];
      if (!etapa) { corpo.innerHTML = cabecalho(x) + "<p>A solicitação não tem etapa para comentar.</p>"; return; }
      corpo.innerHTML = cabecalho(x) + '<form class="mc-form" id="mcNota"><p class="mc-modal__nota">Vai como comentário da etapa atual (' +
        ESC(etapa.status) + ').</p><label>Anotação *<textarea name="t" rows="4" required maxlength="500"></textarea></label>' +
        '<p class="mc-modal__acoes"><button type="button" class="btn" data-fechar>Fechar</button>' +
        '<button type="submit" class="btn btn--primary">Salvar</button></p></form>';
      corpo.querySelector("#mcNota").addEventListener("submit", function (ev) {
        ev.preventDefault();
        var fd = new FormData(); fd.append("status_historico_id", etapa.id); fd.append("comentario_texto", ev.target.t.value.trim());
        fetch("/comentarios/salvar", { method: "POST", body: fd }).then(function (r) { return r.json(); }).then(function (k) {
          if (k.success) { avisar("Nota salva.", "sucesso"); fecharModal(); } else avisar(k.error || "Não foi possível salvar.", "erro");
        });
      });
    });
  }

  // --------------------------------------------------------- ações no MV
  function transferir(x, destino) {
    destino = destino || {};
    carregarOpcoes().then(function (o) {
      var mot = o.motivos;
      abrirModal("Trocar horário / sala", cabecalho(x) +
        (o.gravacao_mv ? "" : '<p class="mc-modal__alerta">A gravação do mapa no MV está desligada: a troca será só validada.</p>') +
        '<form class="mc-form mc-form--2" id="mcTransf">' +
        '<label>Data *<input type="date" name="data" required value="' + ESC(destino.dia || x.dia) + '"></label>' +
        '<label>Hora *<input type="time" name="hora" required step="900" value="' + ESC(destino.hora || x.hora) + '"></label>' +
        '<label>Sala *<select name="sala" required>' + opts(o.salas, destino.sala || x.sala_cod) + "</select></label>" +
        '<label>Duração *<select name="minutos">' + duracoes(x.min) + "</select></label>" +
        '<label class="mc-form__largo">Motivo *<select name="motivo">' + opts(mot.transferencia, mot.transferencia_padrao) + "</select></label>" +
        '<p class="mc-modal__acoes mc-form__largo"><button type="button" class="btn" id="mcMarcar">' +
        '<i class="fa-solid fa-hand-pointer"></i> Marcar no mapa</button><span class="mc-espaco"></span>' +
        '<button type="button" class="btn" data-fechar>Fechar</button>' +
        '<button type="submit" class="btn btn--primary">Transferir</button></p></form>');
      corpo.querySelector("#mcMarcar").addEventListener("click", function () {
        fecharModal(); entrarModo({ tipo: "transferir", info: x });
      });
      corpo.querySelector("#mcTransf").addEventListener("submit", function (ev) {
        ev.preventDefault();
        var f = ev.target, dados = { data: f.data.value, hora: f.hora.value, sala: f.sala.value,
                                     minutos: f.minutos.value, motivo: f.motivo.value };
        var mandar = function (confirmado) {
          dados.confirmado = !!confirmado;
          enviarJSON("/central/cirurgia/aviso/" + x.aviso + "/transferir", dados).then(function (j) {
            if (resultadoMV(j) !== "conflito") return;
            var pergunta = { titulo: "Horário ocupado", texto: j.aviso, ok: "Transferir assim mesmo" };
            (window.confirmar ? window.confirmar(pergunta) : Promise.resolve(confirm(j.aviso)))
              .then(function (sim) { if (sim) mandar(true); });
          });
        };
        mandar(false);
      });
    });
  }

  function alterarDuracao(x) {
    carregarOpcoes().then(function (o) {
      abrirModal("Alterar duração", cabecalho(x) +
        (o.gravacao_mv ? "" : '<p class="mc-modal__alerta">A gravação do mapa no MV está desligada: será só validado.</p>') +
        '<form class="mc-form" id="mcDur"><label>Nova duração *<select name="minutos">' + duracoes(x.min) + "</select></label>" +
        '<label>Motivo *<select name="motivo">' + opts(o.motivos.transferencia, o.motivos.transferencia_padrao) + "</select></label>" +
        '<p class="mc-modal__acoes"><button type="button" class="btn" data-fechar>Fechar</button>' +
        '<button type="submit" class="btn btn--primary">Confirmar</button></p></form>');
      corpo.querySelector("#mcDur").addEventListener("submit", function (ev) {
        ev.preventDefault();
        enviarJSON("/central/cirurgia/aviso/" + x.aviso + "/duracao",
                   { minutos: ev.target.minutos.value, motivo: ev.target.motivo.value }).then(function (j) {
          if (resultadoMV(j) === "conflito") avisar(j.aviso, "aviso");
        });
      });
    });
  }

  // A observação vem do MV na hora (a do bloco pode estar desatualizada) e o
  // servidor recusa se a cirurgia já foi realizada.
  function alterarObservacao(x) {
    abrirModal("Alterar observação", cabecalho(x) + '<p class="mc-modal__carregando">Carregando…</p>');
    Promise.all([carregarOpcoes(), fetch("/central/cirurgia/aviso/" + x.aviso + "/observacao")
      .then(function (r) { return r.json(); })]).then(function (res) {
      var o = res[0], j = res[1];
      if (!j.ok) { corpo.innerHTML = cabecalho(x) + "<p>" + ESC(j.erro || "Não foi possível ler o aviso.") + "</p>"; return; }
      if (j.realizada || j.cancelada) {
        corpo.innerHTML = cabecalho(x) + "<p>Cirurgia " + (j.realizada ? "realizada" : "cancelada") +
          ": a observação não pode mais ser alterada.</p>" +
          '<p class="mc-modal__acoes"><button type="button" class="btn" data-fechar>Fechar</button></p>';
        return;
      }
      corpo.innerHTML = cabecalho(x) +
        (o.gravacao_mv ? "" : '<p class="mc-modal__alerta">A gravação do mapa no MV está desligada: será só validado.</p>') +
        '<form class="mc-form" id="mcObs"><label>Observação do aviso no MV' +
        '<textarea name="obs" rows="7" maxlength="1980">' + ESC(j.texto) + "</textarea></label>" +
        '<p class="mc-modal__nota">É o texto que aparece no aviso do MV e no mapa impresso.</p>' +
        '<p class="mc-modal__acoes"><button type="button" class="btn" data-fechar>Fechar</button>' +
        '<button type="submit" class="btn btn--primary">Salvar no MV</button></p></form>';
      var campo = corpo.querySelector("textarea");
      campo.focus();
      campo.setSelectionRange(campo.value.length, campo.value.length);
      corpo.querySelector("#mcObs").addEventListener("submit", function (ev) {
        ev.preventDefault();
        enviarJSON("/central/cirurgia/aviso/" + x.aviso + "/observacao", { observacao: campo.value.trim() })
          .then(resultadoMV);
      });
    }).catch(function () { corpo.innerHTML = cabecalho(x) + "<p>Não foi possível ler o aviso no MV.</p>"; });
  }

  function formMotivo(x, acao, tit, lista, rotuloBtn, obsObrig) {
    carregarOpcoes().then(function (o) {
      abrirModal(tit, cabecalho(x) +
        (o.gravacao_mv ? "" : '<p class="mc-modal__alerta">A gravação do mapa no MV está desligada: será só validado.</p>') +
        '<form class="mc-form" id="mcMot"><label>Motivo *<select name="motivo" required>' + opts(o.motivos[lista], "", "Selecione…") + "</select></label>" +
        '<label>' + (obsObrig ? "Descrição do motivo *" : "Justificativa") + '<textarea name="obs" rows="3" maxlength="255"' + (obsObrig ? " required" : "") + "></textarea></label>" +
        '<p class="mc-modal__acoes"><button type="button" class="btn" data-fechar>Fechar</button>' +
        '<button type="submit" class="btn btn--perigo">' + ESC(rotuloBtn) + "</button></p></form>");
      corpo.querySelector("#mcMot").addEventListener("submit", function (ev) {
        ev.preventDefault();
        enviarJSON("/central/cirurgia/aviso/" + x.aviso + "/" + acao,
                   { motivo: ev.target.motivo.value, observacao: ev.target.obs.value.trim() }).then(resultadoMV);
      });
    });
  }
  function suspender(x) { formMotivo(x, "suspender", "Suspender cirurgia", "suspensao", "Suspender", false); }
  function cancelar(x) { formMotivo(x, "cancelar", "Cancelar cirurgia", "cancelamento", "Confirmar cancelamento", true); }

  // ------------------------------------------- horário vazio: onde caiu?
  function slotDoEvento(ev) {
    var g = ev.target.closest(".cir, .cirl");
    if (!g) return null;
    var linha = g.classList.contains("cirl");
    var x = ev.clientX, y = ev.clientY, hora = null, sala = null;
    g.querySelectorAll(linha ? ".cirl__hora" : ".cir__hora").forEach(function (h) {
      var r = h.getBoundingClientRect();
      if (linha ? (x >= r.left && x < r.right) : (y >= r.top && y < r.bottom)) hora = h.dataset.h;
    });
    g.querySelectorAll(linha ? ".cirl__sala" : ".cir__sala").forEach(function (s) {
      var r = s.getBoundingClientRect();
      if (linha ? (y >= r.top && y < r.bottom) : (x >= r.left && x < r.right)) sala = { cod: s.dataset.cod, nome: s.dataset.nome };
    });
    if (!hora || !sala) return null;
    // Arredonda para a meia hora de baixo — é a grade que o agendamento usa.
    var p = hora.split(":"), m = Number(p[0]) * 60 + Number(p[1]);
    m = Math.floor(m / 30) * 30;
    hora = String(Math.floor(m / 60)).padStart(2, "0") + ":" + String(m % 60).padStart(2, "0");
    return { dia: g.dataset.dia, hora: hora, sala: sala.cod, sala_nome: sala.nome };
  }

  document.addEventListener("click", function (ev) {
    if (ev.target.closest(".cir-bloco, .cir__sala, .cirl__sala, .cir__hora, .cirl__hora, .mc-det, .mc-modal")) return;
    if (!ev.target.closest(".cir, .cirl")) return;
    var bl = ev.target.closest(".cir-bloq");
    var slot = slotDoEvento(ev);
    if (!slot) return;
    if (bl && !modo) { avisar("Horário bloqueado: " + bl.title, "aviso"); return; }
    if (modo && modo.tipo === "transferir") { var info = modo.info; sairModo(); transferir(info, slot); return; }
    agendarNoSlot(slot);
  });

  function agendarNoSlot(slot) {
    if (!CFG.pode_sga) return;   // perfil de consulta não agenda pelo mapa
    var dataBR = slot.dia.split("-").reverse().join("/");
    abrirModal("Agendar cirurgia", '<p class="mc-modal__sub"><strong>' + ESC(slot.sala_nome) + "</strong> · " + dataBR + " às " + ESC(slot.hora) + "</p>" +
      '<p class="mc-modal__nota">Escolha uma solicitação Liberada (ou Cirurgia Suspensa, para reagendar) para abrir o agendamento já com este horário e sala.</p>' +
      '<input class="field" type="search" id="mcLibBusca" placeholder="Buscar paciente, médico ou nº">' +
      '<ul class="mc-lib" id="mcLib"><li class="mc-modal__carregando">Carregando…</li></ul>' +
      '<p class="mc-modal__acoes"><a class="btn" href="/solicitacao/nova">Nova solicitação</a><span class="mc-espaco"></span>' +
      '<button type="button" class="btn" data-fechar>Fechar</button></p>');
    var lista = corpo.querySelector("#mcLib"), t = null;
    function buscar(q) {
      fetch("/central/cirurgia/liberadas?q=" + encodeURIComponent(q || "")).then(function (r) { return r.json(); }).then(function (j) {
        lista.innerHTML = j.itens.length ? j.itens.map(function (s) {
          var url = "/cirurgia/agendar/" + encodeURIComponent(s.SolicitacaoID) + "?data=" + slot.dia + "&hora=" + slot.hora +
                    "&sala=" + slot.sala + "&origem=" + encodeURIComponent(location.pathname + location.search);
          return '<li><a href="' + url + '"><strong>' + ESC(s.Paciente) + "</strong><span>" + ESC(s.Procedimentos || "") +
                 "</span><small>" + ESC(s.Medico || "") + " · " + ESC(s.Convenio || "") + " · nº " + ESC(s.SolicitacaoID) + "</small></a></li>";
        }).join("") : '<li class="mc-modal__nota">Nenhuma solicitação Liberada' + (q ? " com essa busca" : "") + ".</li>";
      });
    }
    buscar("");
    corpo.querySelector("#mcLibBusca").addEventListener("input", function (ev) {
      clearTimeout(t); var v = ev.target.value; t = setTimeout(function () { buscar(v); }, 300);
    });
  }

  // ------------------------------------------------ modo "marcar no mapa"
  function entrarModo(m) {
    modo = m;
    document.getElementById("mcModoTexto").textContent =
      "Aviso " + m.info.aviso + " (" + m.info.paciente + ") selecionado — clique no novo horário/sala no mapa.";
    faixaModo.hidden = false;
    document.body.classList.add("mc-marcando");
  }
  function sairModo() { modo = null; faixaModo.hidden = true; document.body.classList.remove("mc-marcando"); }
  document.getElementById("mcModoCancelar").addEventListener("click", sairModo);

  // ------------------------------------------------- arrastar para mover
  if (CFG.pode_mv) {
    var arrastado = null;
    document.addEventListener("dragstart", function (ev) {
      var b = ev.target.closest && ev.target.closest('.cir-bloco[draggable="true"]');
      if (!b) return;
      arrastado = JSON.parse(b.dataset.info);
      ev.dataTransfer.effectAllowed = "move";
      ev.dataTransfer.setData("text/plain", arrastado.aviso);
      document.body.classList.add("mc-arrastando");
    });
    document.addEventListener("dragend", function () { document.body.classList.remove("mc-arrastando"); });
    document.addEventListener("dragover", function (ev) {
      if (arrastado && ev.target.closest(".cir, .cirl")) ev.preventDefault();
    });
    document.addEventListener("drop", function (ev) {
      if (!arrastado || !ev.target.closest(".cir, .cirl")) return;
      ev.preventDefault();
      var slot = slotDoEvento(ev), info = arrastado;
      arrastado = null; document.body.classList.remove("mc-arrastando");
      if (slot) transferir(info, slot);
    });
  }

  // ---------------------------------------------------------- horário livre
  var livresBtn = document.getElementById("mcLivresBtn");
  if (livresBtn) livresBtn.addEventListener("click", function () {
    var f = CFG.filtros || {};
    var ate = new Date(f.de + "T12:00:00"); ate.setDate(ate.getDate() + 6);
    var ateIso = ate.toISOString().slice(0, 10);
    var dias = [["2", "Seg"], ["3", "Ter"], ["4", "Qua"], ["5", "Qui"], ["6", "Sex"], ["7", "Sáb"], ["1", "Dom"]];
    abrirModal("Horário livre", '<form class="mc-form mc-form--2" id="mcLivres">' +
      '<label>Duração *<select name="duracao">' + duracoes(60) + "</select></label>" +
      '<label>Sala<select name="sala"><option value="">Todas</option></select></label>' +
      '<label>De *<input type="date" name="de" required value="' + ESC(f.de) + '"></label>' +
      '<label>Até<input type="date" name="ate" value="' + ateIso + '"></label>' +
      '<fieldset class="mc-form__largo"><legend>Período</legend>' +
      [["primeiro", "Primeiro horário"], ["manha", "Manhã"], ["tarde", "Tarde"], ["noite", "Noite"]].map(function (p) {
        return '<label class="mc-check"><input type="checkbox" name="periodo" value="' + p[0] + '">' + p[1] + "</label>";
      }).join("") + "</fieldset>" +
      '<fieldset class="mc-form__largo"><legend>Dias da semana</legend>' + dias.map(function (d) {
        return '<label class="mc-check"><input type="checkbox" name="dia" value="' + d[0] + '">' + d[1] + "</label>";
      }).join("") + "</fieldset>" +
      '<p class="mc-modal__acoes mc-form__largo"><button type="button" class="btn" data-fechar>Fechar</button>' +
      '<button type="submit" class="btn btn--primary">Buscar</button></p></form><div id="mcLivresRes"></div>');
    carregarOpcoes().then(function (o) {
      var sel = corpo.querySelector('select[name="sala"]');
      if (sel) sel.insertAdjacentHTML("beforeend", opts(o.salas, ""));
    });
    corpo.querySelector("#mcLivres").addEventListener("submit", function (ev) {
      ev.preventDefault();
      var q = new URLSearchParams(new FormData(ev.target));
      // Centro escolhido no mapa (pode ser mais de um): o horário livre procura em um só.
      var cen = Array.isArray(f.centro) ? (f.centro.length === 1 ? f.centro[0] : "") : f.centro;
      if (cen) q.set("centro", cen);
      var res = corpo.querySelector("#mcLivresRes");
      res.innerHTML = '<p class="mc-modal__carregando">Procurando…</p>';
      fetch("/central/cirurgia/livres?" + q.toString()).then(function (r) { return r.json(); }).then(function (j) {
        if (!j.dias.length) { res.innerHTML = '<p class="mc-modal__nota">Nenhum horário livre com esses filtros.</p>'; return; }
        res.innerHTML = '<h3 class="mc-rel__tit">Horários disponíveis</h3>' + j.dias.map(function (d) {
          var dt = new Date(d.dia + "T12:00:00");
          var rot = dt.toLocaleDateString("pt-BR", { weekday: "short", day: "2-digit", month: "2-digit" });
          return '<details class="mc-livre"><summary><strong>' + ESC(rot) + "</strong> · " + d.opcoes.length + " vão" +
            (d.opcoes.length === 1 ? "" : "s") + " livre" + (d.opcoes.length === 1 ? "" : "s") + ' <a href="/central/cirurgia?de=' + d.dia + "&visao=" + ESC(CFG.visao || "grade") +
            '">ver no mapa</a></summary><div class="mc-livre__lista">' + d.opcoes.map(function (op) {
              return '<button type="button" class="mc-livre__op" data-slot=\'' + ESC(JSON.stringify({ dia: d.dia, hora: op.hora, sala: op.sala, sala_nome: op.sala_nome })) +
                "'>" + ESC(op.sala_nome) + " · de " + ESC(op.hora) + " até " + ESC(op.fim) + "</button>";
            }).join("") + "</div></details>";
        }).join("");
      });
    });
  });
  corpo.addEventListener("click", function (ev) {
    var b = ev.target.closest(".mc-livre__op");
    if (!b) return;
    var slot = JSON.parse(b.dataset.slot);
    if (modo && modo.tipo === "transferir") { var info = modo.info; sairModo(); transferir(info, slot); return; }
    agendarNoSlot(slot);
  });

  // --------------------------------------- linha do "agora" (linha do tempo)
  function agoraLinha() {
    document.querySelectorAll(".cirl[data-hoje]").forEach(function (g) {
      var linha = g.querySelector(".cirl__agora"), horas = g.querySelectorAll(".cirl__hora");
      var d = new Date(), min = d.getHours() * 60 + d.getMinutes() - Number(g.dataset.ini), i = Math.floor(min / 15);
      if (min < 0 || i >= horas.length) { linha.hidden = true; return; }
      var h = horas[i];
      linha.style.left = (h.offsetLeft + (min % 15) / 15 * h.offsetWidth) + "px";
      linha.querySelector("span").textContent = String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
      linha.hidden = false;
    });
  }
  agoraLinha(); setInterval(agoraLinha, 60000); window.addEventListener("resize", agoraLinha);
})();
