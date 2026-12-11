/* Tratamento quimio ocular — as duas ações da tela do paciente. */
(function () {
  "use strict";

  function avisar(tom, titulo, texto) {
    if (window.notificar) { window.notificar({ tom: tom, titulo: titulo, texto: texto || "" }); return; }
    alert(titulo + (texto ? "\n\n" + texto : ""));
  }

  function enviar(url, corpo) {
    return fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Requested-With": "fetch" },
      body: JSON.stringify(corpo || {})
    }).then(function (r) { return r.json(); });
  }

  /* Quantas aplicações o médico indicou. É este número que faz o painel acusar
     o que falta pedir — sem ele o tratamento parece completo com o que já foi
     solicitado, que é justamente o engano que o módulo existe para desfazer. */
  var form = document.getElementById("qmPrevistas");
  if (form) {
    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      var campo = document.getElementById("qmQtd");
      enviar("/quimio/" + encodeURIComponent(form.dataset.codigo) + "/previstas",
             { qtd_prevista: parseInt(campo.value, 10) })
        .then(function (res) {
          if (res && res.ok) { window.location.reload(); return; }
          avisar("erro", "Não foi possível salvar", (res && res.error) || "");
        })
        .catch(function () { avisar("erro", "Falha de comunicação", "Tente novamente."); });
    });
  }

  /* ---------------------------------------------------- novo tratamento */
  /* Busca de paciente no MV, igual à do agendamento avulso: o paciente NUNCA é
     digitado à mão aqui (regra 9 — não duplicar paciente). O que se guarda é o
     código do MV; o nome é só para ler. */
  var pacienteEscolhido = null;
  var procedimentoEscolhido = null;
  var convenioEscolhido = null;
  var medicoEscolhido = null;

  /* Como cada tipo se apresenta na lista. O procedimento vem do catálogo
     cirúrgico do MV (CD_CIRURGIA), que é o mesmo que o aviso de cirurgia usa —
     assim o tratamento nasce falando o código que o MV entende. */
  var FORMATOS = {
    paciente: function (it) {
      return [it.PacienteNome || "",
              "pront. " + (it.PacienteID || "")
                + (it.PacienteCPF ? " · CPF " + it.PacienteCPF : "")];
    },
    procedimento: function (it) {
      return [it.ProcedimentoNome || "",
              "cód. " + (it.ProcedimentoID || "")
                + (it.CodigoFaturamento ? " · fat. " + it.CodigoFaturamento : "")];
    },
    convenio: function (it) {
      return [it.ConvenioNome || "", "cód. " + (it.ConvenioCod || "")];
    },
    medico: function (it) {
      return [it.MedicoNome || "",
              "cód. " + (it.MedicoCod || "")
                + (it.MedicoConselho ? " · CRM " + it.MedicoConselho : "")];
    }
  };

  function montarBusca(caixa, aoEscolher) {
    var campo = caixa.querySelector("input");
    var lista = caixa.querySelector(".qm-ac__lista");
    var espera = null;
    campo.addEventListener("input", function () {
      // Digitou de novo: a escolha anterior deixou de valer. Sem isto, corrigir
      // o texto e não reescolher mandaria o código antigo com o nome novo.
      aoEscolher(null);
      clearTimeout(espera);
      var q = campo.value.trim();
      if (q.length < 3) { lista.hidden = true; return; }
      // Espera a digitação parar: uma consulta por tecla bate no MV sem motivo.
      espera = setTimeout(function () {
        fetch(caixa.dataset.url + "?q=" + encodeURIComponent(q))
          .then(function (r) { return r.json(); })
          .then(function (itens) {
            if (!itens || !itens.length) {
              // Paciente não encontrado não é fim de linha: quando é busca de
              // paciente, oferece cadastrar. O CPF que a pessoa acabou de
              // digitar já vai preenchido — ela não redigita o que já disse.
              if ((caixa.dataset.tipo || "paciente") === "paciente") {
                lista.innerHTML = '<li class="qm-ac__vazio">Nada encontrado · '
                  + '<button type="button" class="link-btn qm-ac__cadastrar">'
                  + 'cadastrar paciente no MV</button></li>';
                lista.querySelector(".qm-ac__cadastrar")
                     .addEventListener("click", function () {
                  lista.hidden = true;
                  // O formulário é o MESMO da Nova solicitação externa
                  // (cadastro-paciente-mv.js). Era uma cópia dele aqui dentro.
                  window.abrirCadastroPacienteMV({
                    valor: campo.value,
                    aoCadastrar: function (novo) {
                      aoEscolher(novo);
                      campo.value = novo.PacienteNome || "";
                    }
                  });
                });
              } else {
                lista.innerHTML = '<li class="qm-ac__vazio">Nada encontrado</li>';
              }
              lista.hidden = false; return;
            }
            lista.innerHTML = "";
            itens.slice(0, 8).forEach(function (it) {
              var li = document.createElement("li");
              li.className = "qm-ac__item";
              // As chaves vêm do servidor já renomeadas (PacienteNome,
              // ProcedimentoNome...). Antes eu procurava `nome`/`codigo`, que
              // não existem: a lista saía com as linhas vazias, só o separador.
              var fmt = FORMATOS[caixa.dataset.tipo || "paciente"];
              var par = fmt(it);
              li.innerHTML = '<span class="qm-ac__nome"></span>'
                + '<span class="qm-ac__sub"></span>';
              li.querySelector(".qm-ac__nome").textContent = par[0];
              // A segunda linha é o que distingue homônimos — CPF no paciente,
              // código no procedimento. Escolher o errado aqui abre tratamento
              // no prontuário de outra pessoa.
              li.querySelector(".qm-ac__sub").textContent = par[1];
              li.addEventListener("click", function () {
                aoEscolher(it);
                campo.value = par[0];
                lista.hidden = true;
              });
              lista.appendChild(li);
            });
            lista.hidden = false;
          })
          .catch(function () { lista.hidden = true; });
      }, 300);
    });
    document.addEventListener("click", function (ev) {
      if (!caixa.contains(ev.target)) { lista.hidden = true; }
    });
  }

  var modal = document.getElementById("qmNovo");
  if (modal) {
    var abrir = document.getElementById("qmNovoBtn");
    var erroBox = document.getElementById("qmNovoErro");
    function fechar() { modal.hidden = true; }
    if (abrir) { abrir.addEventListener("click", function () { modal.hidden = false; }); }
    modal.addEventListener("click", function (ev) {
      if (ev.target.closest("[data-fechar]")) { ev.preventDefault(); fechar(); }
    });
    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && !modal.hidden) { fechar(); }
    });

    /* Total de sessões × sessão atual: a lista de "sessão atual" vai até o
       total, e a nota diz o que acontece com as anteriores. */
    var qtdCampo = document.getElementById("qmNovoQtd");
    var sessaoCampo = document.getElementById("qmSessaoAtual");
    var sessoesNota = document.getElementById("qmSessoesNota");
    function montarSessoes() {
      var total = Math.max(1, Math.min(60, parseInt(qtdCampo.value, 10) || 1));
      var atual = parseInt(sessaoCampo.value, 10) || 1;
      sessaoCampo.innerHTML = "";
      for (var n = 1; n <= total; n++) {
        var op = document.createElement("option");
        op.value = n; op.textContent = n + "/" + total;
        sessaoCampo.appendChild(op);
      }
      sessaoCampo.value = Math.min(atual, total);
      notaSessoes();
    }
    function notaSessoes() {
      var atual = parseInt(sessaoCampo.value, 10) || 1;
      sessoesNota.textContent = atual > 1
        ? "As " + (atual - 1 === 1 ? "sessão 1 entra" : (atual - 1) + " primeiras sessões entram")
          + " como realizadas antes do sistema; a guia criada agora é a da " + atual + "ª."
        : "";
      sessoesNota.hidden = atual <= 1;
    }
    if (qtdCampo && sessaoCampo) {
      qtdCampo.addEventListener("input", montarSessoes);
      sessaoCampo.addEventListener("change", notaSessoes);
      montarSessoes();
    }

    var telefone = document.getElementById("qmTelefone");
    modal.querySelectorAll(".qm-ac").forEach(function (caixa) {
      var tipo = caixa.dataset.tipo || "paciente";
      montarBusca(caixa, function (it) {
        if (tipo === "procedimento") { procedimentoEscolhido = it; return; }
        if (tipo === "convenio") { convenioEscolhido = it; return; }
        if (tipo === "medico") { medicoEscolhido = it; return; }
        pacienteEscolhido = it;
        // O telefone vem do cadastro do MV, já preenchido: é o mesmo número
        // que a central usaria, e redigitá-lo só cria chance de errar. Quem
        // tiver um melhor corrige por cima.
        if (telefone && it) {
          telefone.value = (it.PacienteTelefone || "")
            .replace(/\s{2,}/g, " ").replace(/\/\s*$/, "").trim();
        }
      });
    });

    document.getElementById("qmNovoForm").addEventListener("submit", function (ev) {
      ev.preventDefault();
      erroBox.hidden = true;
      if (!pacienteEscolhido) {
        erroBox.textContent = "Escolha o paciente na lista — o cadastro vem do MV.";
        erroBox.hidden = false; return;
      }
      if (!medicoEscolhido) {
        erroBox.textContent = "Escolha o médico na lista — ele vai na guia de cada sessão.";
        erroBox.hidden = false; return;
      }
      if (!procedimentoEscolhido) {
        erroBox.textContent = "Escolha o procedimento na lista — a 1ª sessão já sai pedida com ele.";
        erroBox.hidden = false; return;
      }
      var corpoNovo = {
        paciente_id: pacienteEscolhido.PacienteID,
        paciente_nome: pacienteEscolhido.PacienteNome,
        paciente_telefone: document.getElementById("qmTelefone").value,
        // Código do convênio, não o texto: é ele que a guia leva para a
        // operadora. Sem escolher na lista, vai vazio de propósito — meio
        // convênio digitado é pior que nenhum.
        convenio_cod: convenioEscolhido ? convenioEscolhido.ConvenioCod : "",
        convenio_nome: convenioEscolhido ? convenioEscolhido.ConvenioNome : "",
        medico_cod: medicoEscolhido.MedicoCod,
        medico_nome: medicoEscolhido.MedicoNome,
        olho: document.getElementById("qmOlho").value,
        qtd_prevista: parseInt(document.getElementById("qmNovoQtd").value, 10),
        sessao_atual: parseInt(document.getElementById("qmSessaoAtual").value, 10),
        // O código do MV, não o texto digitado: é ele que liga o tratamento
        // às solicitações que vierem depois.
        procedimento_id: procedimentoEscolhido ? procedimentoEscolhido.ProcedimentoID : "",
        procedimento_nome: procedimentoEscolhido ? procedimentoEscolhido.ProcedimentoNome : "",
        diagnostico: document.getElementById("qmDiagnostico").value,
        data_inicio: document.getElementById("qmDataInicio").value
      };
      function criarNovo(corpo) { return enviar("/quimio/novo", corpo).then(async function (res) {
        if (res && res.ok) { window.location.href = (window.SGA_URL||String)("/quimio/" + res.codigo); return; }
        // Já há um bloco em andamento do paciente no mesmo olho: pergunta antes
        // de criar o segundo (era assim que nasciam os tratamentos em dobro).
        if (res && res.duplicado) {
          var sim = window.confirmar ? await window.confirmar({
            titulo: "Paciente já tem tratamento em andamento",
            texto: res.error + " Criar outro mesmo assim? (Para continuar o mesmo bloco, abra " + res.duplicado + ".)",
            ok: "Criar mesmo assim", cancelar: "Abrir " + res.duplicado, perigo: false })
            : window.confirm(res.error + "\n\nCriar outro mesmo assim?");
          if (sim) { corpo.forcar = true; return criarNovo(corpo); }
          window.location.href = (window.SGA_URL||String)("/quimio/" + encodeURIComponent(res.duplicado));
          return;
        }
        erroBox.textContent = (res && res.error) || "Não foi possível criar.";
        erroBox.hidden = false;
      }); }
      criarNovo(corpoNovo).catch(function () {
        erroBox.textContent = "Falha de comunicação. Tente novamente.";
        erroBox.hidden = false;
      });
    });
  }

  /* Cancelar não apaga: a aplicação existiu, foi pedida, talvez autorizada, e
     alguém decidiu que não acontece. Isso é informação e fica no histórico. */
  document.addEventListener("click", async function (ev) {
    var b = ev.target.closest(".js-qm-cancelar");
    if (!b) { return; }
    ev.preventDefault();
    var pergunta = { titulo: "Cancelar a " + (b.textContent.replace(/^\s*Cancelar a\s*/i, "").trim() || "aplicação") + " aplicação?",
                     texto: "Ela continua no histórico, marcada como cancelada. Por que esta aplicação não vai acontecer?",
                     placeholder: "Ex.: paciente desistiu, médico suspendeu, convênio negou…",
                     ok: "Cancelar aplicação", perigo: true };
    var motivo = window.perguntar ? await window.perguntar(pergunta)
                                  : window.prompt(pergunta.titulo + "\n\n" + pergunta.texto);
    if (motivo === null) { return; }
    enviar("/quimio/aplicacao/" + b.dataset.id + "/cancelar", { motivo: motivo })
      .then(function (res) {
        if (res && res.ok) { window.location.reload(); return; }
        avisar("erro", "Não foi possível cancelar", (res && res.error) || "");
      })
      .catch(function () { avisar("erro", "Falha de comunicação", "Tente novamente."); });
  });
})();
