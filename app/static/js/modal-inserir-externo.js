/* ============================================================================
   Modal — Nova solicitação externa
   Dados de paciente/médico/convênio/procedimento vêm do MV (Oracle), ao vivo.
   Um campo de busca só: o servidor decide se o que foi digitado é CPF, começo
   de CPF, prontuário ou nome. Quando o CPF de 11 dígitos existe, a lista mostra
   TODOS os pacientes com ele — é a checagem de cadastro duplicado.
   Nada encontrado abre o cadastro no MV, que é o modal compartilhado com o Novo
   tratamento da quimio (cadastro-paciente-mv.js).
   ========================================================================== */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const avisar = (msg) => (window.avisar ? window.avisar(msg) : alert(msg));
  const soDigitos = (t) => (t || "").replace(/\D/g, "");

  // ---------------------------------------------------------------- máscaras
  const mascaraCelular = (v) => {
    const d = soDigitos(v).slice(0, 9);
    // 9 dígitos: 00000-0000 · 8 dígitos: 0000-0000
    if (d.length > 8) return d.replace(/^(\d{5})(\d{4}).*/, "$1-$2");
    return d.replace(/^(\d{4})(\d)/, "$1-$2");
  };
  // Liga uma máscara a um input, preservando a posição no fim (digitação normal).
  function ligarMascara(id, fn, maxDigitos) {
    const el = $(id);
    if (!el) return;
    el.addEventListener("input", () => {
      const antes = el.value;
      el.value = fn(el.value);
      // se o usuário está apagando, não força
      if (el.value.length < antes.length) return;
    });
    if (maxDigitos) el.setAttribute("inputmode", "numeric");
  }

  // paciente escolhido para a solicitação
  let paciente = null; // { id, nome, cpf, telefone }

  // ---------------------------------------------------------------- abrir/fechar
  // tipo "interna": pedida dentro do hospital, sem passar pelo consultório.
  // Mesmo formulário; muda o título, a numeração (I00001) e a origem.
  let tipo = "externa";
  window.abrirModalInserirInterna = function () { return window.abrirModalInserirExterno("interna"); };
  const AREAS_USUARIO = () => (Array.isArray(window.SGI_AREAS_USUARIO) && window.SGI_AREAS_USUARIO.length
    ? window.SGI_AREAS_USUARIO : ["oftalmo"]);
  window.abrirModalInserirExterno = async function (qual) {
    tipo = qual === "interna" ? "interna" : "externa";
    // Só Cirurgia geral: o cadastro é a tela completa, não este modal (que é da oftalmologia).
    if (!AREAS_USUARIO().includes("oftalmo")) { location.href = (window.SGA_URL||String)("/solicitacao/nova?tipo=" + tipo); return; }
    const modal = $("modal-inserir-externo");
    resetar();
    $("ext-titulo").textContent = tipo === "interna" ? "Nova solicitação interna" : "Nova solicitação externa";
    modal.classList.add("aberto");

    const agora = new Date();
    const p = (n) => String(n).padStart(2, "0");
    $("ext_data").textContent =
      `${p(agora.getDate())}/${p(agora.getMonth() + 1)}/${agora.getFullYear()} ` +
      `${p(agora.getHours())}:${p(agora.getMinutes())}`;

    $("ext_codigo").textContent = "…";
    try {
      const r = await fetch("/prox_solicitacao_id" + (tipo === "interna" ? "?tipo=interna" : ""),
                            { credentials: "include" });
      const d = await r.json();
      $("ext_codigo").textContent = d.proximo_id || "novo";
    } catch { $("ext_codigo").textContent = "novo"; }

    // Abre na primeira área do usuário (Configurações › Usuários › Áreas de
    // cirurgia); com as duas, o seletor aparece e começa em Oftalmologia.
    const areas = Array.isArray(window.SGA_AREAS) && window.SGA_AREAS.length ? window.SGA_AREAS : ["oftalmo"];
    escolherArea(areas[0], true);
    $("ext_paciente_busca").focus();
  };

  // Na tela de nova solicitação o formulário fica aberto na página: troca externa/interna sem apagar o
  // que foi preenchido (o número sai do servidor ao salvar, pela sequência do tipo).
  let tipoEscolhido = true;   // no modal o botão já diz o tipo; na tela nova o usuário escolhe
  window.definirTipoInserirExterno = function (qual) {
    tipoEscolhido = qual === "interna" || qual === "externa";
    tipo = qual === "interna" ? "interna" : "externa";
    atualizarFalta();
  };

  window.fecharModalInserirExterno = function () {
    $("modal-inserir-externo").classList.remove("aberto");
  };

  // Secretária de médico: a solicitação é sempre de um dos médicos dela.
  // window.SGA_MEDICOS_FIXOS = [{MedicoCod, MedicoNome}] (autorizacao/index.html).
  // Um só: vem preenchido e travado. Vários: um select só com os dela.
  function aplicarMedicosFixos() {
    const fixos = window.SGA_MEDICOS_FIXOS;
    if (!Array.isArray(fixos)) return;
    const busca = $("ext_medico_busca"), sel = $("ext_medico_sel"), hint = $("ext_medico_hint");
    const usar = (m) => {
      $("ext_medico_cod").value = m ? String(m.MedicoCod) : "";
      $("ext_medico_nome").value = m ? m.MedicoNome : "";
      busca.value = m ? m.MedicoNome : "";
    };
    if (fixos.length > 1 && sel) {
      busca.hidden = true;
      sel.hidden = false;
      sel.innerHTML = '<option value="">Escolha o médico</option>' + fixos.map((m, i) =>
        `<option value="${i}">${escapar(m.MedicoNome)}</option>`).join("");
      sel.onchange = () => { usar(fixos[sel.value] || null); atualizarFalta(); };
      usar(null);
    } else {
      if (sel) sel.hidden = true;
      busca.hidden = false;
      busca.readOnly = true;
      usar(fixos[0] || null);
    }
    if (hint) {
      hint.hidden = false;
      hint.textContent = fixos.length ? "Médico do seu vínculo." :
        "Seu usuário não tem médico vinculado com código do MV. Peça o vínculo em Configurações.";
    }
  }

  function resetar() {
    paciente = null;
    ["ext_cpf", "ext_paciente_busca", "ext_paciente_tel",
     "ext_medico_busca", "ext_medico_cod", "ext_medico_nome",
     "ext_convenio_busca", "ext_convenio_cod", "ext_convenio_nome",
     "ext_lateralidade"].forEach((id) => { if ($(id)) $(id).value = ""; });
    $("ext_cpf_estado").textContent = "";
    $("ext_cpf_estado").className = "ext-hint";
    $("ext_paciente_dados").hidden = true;
    $("ext_paciente_guias").hidden = true;
    $("ext_paciente_busca_bloco").hidden = false;
    marcarLado("");
    ajustarAO();
    fecharTodasListas();
    $("ext_procedimentos").innerHTML = "";
    adicionarProcedimento();
    aplicarMedicosFixos();
    atualizarFalta();
  }

  // ---------------------------------------------------------------- marcas
  async function carregarMarcas() {
    const sel = $("ext_marca");
    try {
      const r = await fetch("/listar_marcas_usuario");
      const data = await r.json();
      // o endpoint devolve {marcas: [...]}; aceita também um array direto
      const marcas = Array.isArray(data) ? data : (data.marcas || []);
      sel.innerHTML = '<option value="">Selecione</option>';
      marcas.forEach((m) => {
        const nome = typeof m === "string" ? m : (m.Marca || m.nome || m);
        const o = document.createElement("option");
        o.value = nome; o.textContent = nome;
        sel.appendChild(o);
      });
      // Marca automática: prefere MAX DAY OFTALMO; se o usuário só tem uma, usa
      // ela. Assim o campo já vem preenchido sem o usuário escolher.
      const preferida = marcas.map((m) => (typeof m === "string" ? m : (m.Marca || m.nome || m)))
        .find((n) => (n || "").toUpperCase().includes("MAX DAY OFTALMO"));
      if (preferida) sel.value = preferida;
      else if (marcas.length === 1) sel.value = sel.options[1].value;
    } catch {
      sel.innerHTML = '<option value="">Selecione</option>';
    }
  }

  // ---------------------------------------------------------------- paciente: CPF
  async function buscarPorCpf() {
    const cpf = soDigitos($("ext_cpf").value);
    const estado = $("ext_cpf_estado");

    if (cpf.length !== 11) {
      estado.textContent = "Digite os 11 dígitos do CPF.";
      estado.className = "ext-hint erro";
      return;
    }
    estado.textContent = "Consultando o MV…";
    estado.className = "ext-hint";

    try {
      const r = await fetch(`/paciente_por_cpf?cpf=${cpf}`);
      const lista = await r.json();
      if (lista && lista.length) {
        estado.textContent = lista.length > 1
          ? `${lista.length} pacientes com esse CPF — escolha:` : "Paciente encontrado.";
        estado.className = "ext-hint ok";
        if (lista.length === 1) {
          escolherPaciente(lista[0]);
        } else {
          mostrarLista("ext_paciente_lista", lista, escolherPaciente);
        }
      } else {
        // Nada encontrado é um item discreto DENTRO da lista, no lugar onde a
        // pessoa já está olhando — não um aviso que empurra o formulário.
        estado.textContent = "";
        mostrarLista("ext_paciente_lista", [], escolherPaciente, null,
                     () => abrirCadastro($("ext_paciente_busca").value));
      }
    } catch {
      estado.textContent = "Não foi possível consultar o MV agora.";
      estado.className = "ext-hint erro";
    }
  }

  function escolherPaciente(p) {
    paciente = {
      id: p.PacienteID, nome: p.PacienteNome,
      cpf: p.PacienteCPF || "", telefone: p.PacienteTelefone || "",
    };
    $("ext_paciente_id").value = p.PacienteID;
    $("ext_paciente_nome_lbl").textContent = p.PacienteNome;
    $("ext_paciente_cod_lbl").textContent = "Cód. MV " + p.PacienteID;
    $("ext_paciente_cpf_lbl").textContent = p.PacienteCPF ? "CPF " + p.PacienteCPF : "";
    $("ext_paciente_nasc_lbl").textContent = p.PacienteNascimento ? "Nasc. " + p.PacienteNascimento : "";
    $("ext_paciente_tel").value = (p.PacienteTelefone || "").replace(/\s{2,}/g, " ").replace(/\/\s*$/, "");
    $("ext_paciente_dados").hidden = false;
    // Escolhido, a busca sai de cena: o cartão do paciente ocupa o lugar.
    $("ext_paciente_busca_bloco").hidden = true;
    fecharLista("ext_paciente_lista");
    $("ext_paciente_busca").value = "";
    avisarGuiasAbertas(p.PacienteID);
    atualizarFalta();
    $("ext_paciente_tel").value ? focarProximo() : $("ext_paciente_tel").focus();
  }

  // Depois do paciente, o cursor vai para o primeiro campo ainda vazio.
  function focarProximo() {
    const alvo = !$("ext_medico_cod").value
      ? (($("ext_medico_sel") && !$("ext_medico_sel").hidden) ? $("ext_medico_sel") : $("ext_medico_busca"))
      : !$("ext_convenio_cod").value ? $("ext_convenio_busca")
      : document.querySelector("#ext_procedimentos .ext-proc-linha:not(.escolhido) input[type=text]");
    if (alvo && !alvo.readOnly) alvo.focus();
  }

  /* O paciente já tem guia em andamento? Avisa ANTES de lançar outra. Era
     assim que nasciam as duplicadas: a guia do MV existia, o orientador não a
     achava e lançava por dentro. Não bloqueia — pode ser outro procedimento
     ou o outro olho —, mas mostra o que já existe. */
  async function avisarGuiasAbertas(pacienteId) {
    const box = $("ext_paciente_guias");
    box.hidden = true;
    box.innerHTML = "";
    if (!pacienteId) return;
    try {
      const r = await fetch(`/solicitacao/guias_do_paciente?paciente=${encodeURIComponent(pacienteId)}`);
      const guias = await r.json();
      if (!paciente || String(paciente.id) !== String(pacienteId)) return;  // trocou no meio
      if (!Array.isArray(guias) || !guias.length) return;
      box.innerHTML =
        `<strong>Este paciente já tem ${guias.length === 1 ? "uma guia" : guias.length + " guias"} em andamento.</strong>` +
        " Confira se não é a mesma cirurgia antes de lançar outra:" +
        "<ul>" + guias.map((g) =>
          `<li><b>${escapar(g.id)}</b> · ${escapar(g.origem === "MV" ? "veio do MV" : g.origem)} · ` +
          `${escapar(g.etapa)} · ${escapar(g.procedimentos)} <small>(${escapar(g.data)})</small></li>`).join("") +
        "</ul>";
      box.hidden = false;
    } catch { /* sem aviso não impede o lançamento */ }
  }

  /* O botão "Buscar" sumiu com o campo separado. O caminho do CPF continua
     valendo — ele mostra TODOS os pacientes com aquele CPF, que é a checagem
     de duplicidade — e agora dispara sozinho quando o que foi digitado tem 11
     dígitos, sem a pessoa precisar decidir por qual campo entrar. */
  $("ext_paciente_busca").addEventListener("input", () => {
    const digitos = soDigitos($("ext_paciente_busca").value);
    if (digitos.length === 11) {
      $("ext_cpf").value = digitos;
      buscarPorCpf();
    } else {
      $("ext_cpf").value = "";
      $("ext_cpf_estado").textContent = "";
    }
  });
  $("ext_cpf").addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); buscarPorCpf(); }
  });
  $("ext_paciente_trocar").addEventListener("click", () => {
    paciente = null;
    $("ext_paciente_dados").hidden = true;
    $("ext_paciente_detalhe").hidden = true;
    $("ext_paciente_guias").hidden = true;
    $("ext_paciente_busca_bloco").hidden = false;
    $("ext_cpf").value = ""; $("ext_paciente_busca").focus();
    $("ext_cpf_estado").textContent = "";
    atualizarFalta();
  });

  // Ver cadastro completo do paciente no MV (só leitura)
  $("ext_paciente_ver").addEventListener("click", async () => {
    const box = $("ext_paciente_detalhe");
    if (!paciente || !paciente.id) return;
    if (!box.hidden) { box.hidden = true; return; }
    box.hidden = false;
    box.innerHTML = "<span class='ext-detalhe-load'>Carregando cadastro do MV…</span>";
    try {
      const r = await fetch(`/paciente_mv/${paciente.id}`);
      const j = await r.json();
      if (!j.encontrado) { box.innerHTML = "<span class='ext-detalhe-load'>Cadastro não encontrado.</span>"; return; }
      const p = j.paciente;
      const linha = (rot, val) => val ? `<div class="ext-det-item"><span>${rot}</span><b>${escapar(val)}</b></div>` : "";
      box.innerHTML =
        linha("Código MV", p.PacienteID) +
        linha("Nome", p.Nome) +
        linha("CPF", p.CPF) +
        linha("Nascimento", p.Nascimento) +
        linha("Sexo", p.Sexo) +
        linha("Nome da mãe", p.Mae) +
        linha("Telefone", p.Telefone || p.TelefoneFixo) +
        linha("Endereço", [p.Endereco, p.Bairro].filter(Boolean).join(", ")) +
        linha("CEP", p.CEP) +
        linha("Cadastrado em", p.Cadastro);
    } catch {
      box.innerHTML = "<span class='ext-detalhe-load'>Não foi possível consultar o MV.</span>";
    }
  });

  // busca de paciente por nome (autocomplete)
  autocomplete({
    input: "ext_paciente_busca",
    lista: "ext_paciente_lista",
    url: "/buscar_paciente",
    render: (it) => ({
      texto: it.PacienteNome,
      sub: ["cód. MV " + it.PacienteID, it.PacienteCPF && "CPF " + it.PacienteCPF, it.PacienteNascimento].filter(Boolean).join(" · "),
    }),
    onEscolher: escolherPaciente,
    // Nada encontrado: o cadastro abre com o que já foi digitado dentro —
    // CPF no campo de CPF, qualquer outra coisa no de nome.
    aoVazio: (termo) => abrirCadastro(termo),
  });

  // ---------------------------------------------------------------- cadastro
  /* O formulário de cadastro é o MESMO do Novo tratamento da quimio
     (cadastro-paciente-mv.js). Era uma cópia daqui: dois formulários pedindo os
     mesmos campos ao mesmo endpoint, e só um deles validando antes de mandar.
     Quando o MV passar a exigir um campo novo, há um lugar só para mexer. */
  function abrirCadastro(digitado) {
    window.abrirCadastroPacienteMV({
      valor: digitado || $("ext_paciente_busca").value,
      aoCadastrar: escolherPaciente,
      // CPF que já existia: mostra quem são em vez de escolher por conta
      // própria — é o mesmo cuidado da busca por CPF, que lista todos.
      aoDuplicado: (lista) => {
        if (lista.length === 1) { escolherPaciente(lista[0]); return; }
        $("ext_cpf_estado").textContent =
          `${lista.length} pacientes com esse CPF — escolha:`;
        $("ext_cpf_estado").className = "ext-hint ok";
        mostrarLista("ext_paciente_lista", lista, escolherPaciente);
      },
    });
  }

  // ---------------------------------------------------------------- médico / convênio
  autocomplete({
    input: "ext_medico_busca", lista: "ext_medico_lista", url: "/buscar_medico",
    desligado: () => Array.isArray(window.SGA_MEDICOS_FIXOS),
    render: (it) => ({ texto: it.MedicoNome, sub: it.MedicoConselho ? "CRM " + it.MedicoConselho : "" }),
    onEscolher: (it) => {
      $("ext_medico_busca").value = it.MedicoNome;
      $("ext_medico_cod").value = it.MedicoCod || "";
      $("ext_medico_nome").value = it.MedicoNome || "";
      atualizarFalta();
    },
  });
  autocomplete({
    input: "ext_convenio_busca", lista: "ext_convenio_lista", url: "/buscar_convenio_externo",
    render: (it) => ({ texto: it.ConvenioNome, sub: "cód. " + it.ConvenioCod }),
    onEscolher: (it) => {
      $("ext_convenio_busca").value = it.ConvenioNome;
      $("ext_convenio_cod").value = it.ConvenioCod || "";
      $("ext_convenio_nome").value = it.ConvenioNome || "";
      ajustarAO();
      atualizarFalta();
    },
  });
  // Mexeu no texto depois de escolher: a escolha deixa de valer, senão o
  // código antigo seguiria com um nome que já não é o dele.
  [["ext_medico_busca", "ext_medico_cod", "ext_medico_nome"],
   ["ext_convenio_busca", "ext_convenio_cod", "ext_convenio_nome"]].forEach(([busca, cod, nome]) => {
    $(busca).addEventListener("input", () => { $(cod).value = ""; $(nome).value = ""; ajustarAO(); });
  });

  // ---------------------------------------------------------------- lateralidade
  // ---------------------------------------------------------------- área
  // Oftalmologia: MAX DAY OFTALMO, OD/OE/AO, procedimentos de olho.
  // Cirurgia geral: MAX DAY HOSPITAL, Direito/Esquerdo/Bilateral/Não se aplica,
  // procedimentos das outras especialidades (/buscar_procedimento?area=geral).
  let area = "oftalmo";
  const MARCA_AREA = { oftalmo: "MAX DAY OFTALMO", geral: "MAX DAY HOSPITAL" };
  function escolherArea(nova, forcar) {
    const permitidas = Array.isArray(window.SGA_AREAS) && window.SGA_AREAS.length ? window.SGA_AREAS : ["oftalmo"];
    if (!permitidas.includes(nova)) nova = permitidas[0];
    const mudou = forcar || nova !== area;
    area = nova === "geral" ? "geral" : "oftalmo";
    document.querySelectorAll("#modal-inserir-externo [data-area]").forEach((b) => {
      b.setAttribute("aria-checked", b.dataset.area === area ? "true" : "false");
    });
    if ($("ext_marca")) $("ext_marca").value = MARCA_AREA[area];
    if ($("ext_marca_lbl")) $("ext_marca_lbl").textContent = MARCA_AREA[area];
    $("ext_lados_olho").hidden = area !== "oftalmo";
    $("ext_lados_geral").hidden = area !== "geral";
    // Oftalmologia pergunta o olho; cirurgia geral, o lado do corpo.
    $("ext_lat_rot").textContent = area === "geral" ? "Lado da cirurgia *" : "Olho *";
    if (mudou) {
      marcarLado("");
      // O procedimento escolhido era da outra área: recomeça a lista.
      $("ext_procedimentos").innerHTML = "";
      adicionarProcedimento();
    }
  }
  document.querySelectorAll("#modal-inserir-externo [data-area]").forEach((b) => {
    b.addEventListener("click", () => {
      // Cirurgia geral tem a tela completa própria: quem tem as duas áreas troca para ela.
      if (b.dataset.area === "geral" && AREAS_USUARIO().includes("geral")) {
        location.href = (window.SGA_URL||String)("/solicitacao/nova?tipo=" + tipo);
        return;
      }
      escolherArea(b.dataset.area);
    });
  });

  // Os botões OD/OE só escrevem no <select id="ext_lateralidade">, que é o
  // valor que o salvar lê.
  const DICA_LADO = {
    DIREITO: "Vai ao aviso do MV como lado D.",
    ESQUERDO: "Vai ao aviso do MV como lado E.",
    BILATERAL: "Os dois lados na mesma cirurgia (aviso do MV: B).",
    "NAO SE APLICA": "Cirurgia sem lado (ex.: umbilical, linha média). Conta como informado.",
  };
  function marcarLado(v) {
    $("ext_lateralidade").value = v || "";
    document.querySelectorAll("#modal-inserir-externo .ext-seg [data-lado]").forEach((b) => {
      b.setAttribute("aria-checked", b.dataset.lado === v ? "true" : "false");
    });
    if ($("ext_lado_dica")) $("ext_lado_dica").textContent = DICA_LADO[v] || "";
    atualizarFalta();
  }
  document.querySelectorAll("#modal-inserir-externo .ext-seg [data-lado]").forEach((b) => {
    b.addEventListener("click", () => marcarLado(b.dataset.lado));
  });
  // AO (ambos os olhos) só vale para Unimed e Saúde Recife (lista em
  // app/utils/lateralidade.py): o botão acompanha o convênio, e trocar para
  // outro convênio com AO marcado limpa o olho.
  function ajustarAO() {
    const ao = $("ext_lado_ao");
    if (!ao) return;
    ao.hidden = false;   // AO liberado para todos os convênios desde 16/11/2026
    ao.parentElement.classList.toggle("ext-seg--3", !ao.hidden);
    if (ao.hidden && $("ext_lateralidade").value === "AO") marcarLado("");
  }

  // ---------------------------------------------------------------- procedimentos
  /* Cada linha tem dois estados: buscando (o campo) e escolhido (um cartão
     com o código e o nome inteiro, que quebra linha em vez de cortar).
     "Trocar" volta ao campo. Os hidden _id/_nome seguem sendo o que o
     salvar lê. */
  let procSeq = 0;
  function adicionarProcedimento(focar) {
    procSeq += 1;
    const i = procSeq;
    const linha = document.createElement("div");
    linha.className = "ext-proc-linha";
    linha.innerHTML =
      `<div class="ext-busca">
         <input class="ext-input" type="text" id="proc_${i}_busca" placeholder="Código ou nome do procedimento">
         <input type="hidden" id="proc_${i}_id"><input type="hidden" id="proc_${i}_nome">
         <ul id="proc_${i}_lista" class="ext-opcoes"></ul>
       </div>
       <div class="ext-proc-card" hidden>
         <span class="ext-proc-cod"></span>
         <span class="ext-proc-nome"></span>
         <button type="button" class="ext-link ext-proc-trocar">Trocar</button>
       </div>
       <button type="button" class="ext-proc-remover" title="Remover procedimento" aria-label="Remover procedimento">&times;</button>`;
    const busca = linha.querySelector(`#proc_${i}_busca`);
    const card = linha.querySelector(".ext-proc-card");
    const limpar = () => {
      $(`proc_${i}_id`).value = ""; $(`proc_${i}_nome`).value = "";
      busca.value = ""; card.hidden = true; busca.parentElement.hidden = false;
      linha.classList.remove("escolhido");
      atualizarFalta();
    };
    linha.querySelector(".ext-proc-trocar").addEventListener("click", () => { limpar(); busca.focus(); });
    linha.querySelector(".ext-proc-remover").addEventListener("click", () => {
      // A única linha não some: fica vazia, pronta para outra busca.
      if ($("ext_procedimentos").children.length > 1) { linha.remove(); atualizarFalta(); }
      else { limpar(); busca.focus(); }
    });
    $("ext_procedimentos").appendChild(linha);
    autocomplete({
      input: `proc_${i}_busca`, lista: `proc_${i}_lista`,
      url: area === "geral" ? "/buscar_procedimento?area=geral" : "/buscar_procedimento",
      render: (it) => ({ texto: it.ProcedimentoNome, sub: "cód. " + it.ProcedimentoID }),
      onEscolher: (it) => {
        const repetido = [...document.querySelectorAll("#ext_procedimentos input[id$='_id']")]
          .some((x) => x.id !== `proc_${i}_id` && x.value && x.value === String(it.ProcedimentoID));
        if (repetido) {
          avisar("Este procedimento já está na lista. Para operar os dois lados, use uma linha só com o lado " +
                 (area === "geral" ? "Bilateral." : "AO."));
          busca.value = "";
          return;
        }
        $(`proc_${i}_id`).value = it.ProcedimentoID || "";
        $(`proc_${i}_nome`).value = it.ProcedimentoNome || "";
        busca.value = `${it.ProcedimentoID} - ${it.ProcedimentoNome}`;
        card.querySelector(".ext-proc-cod").textContent = it.ProcedimentoID || "";
        card.querySelector(".ext-proc-nome").textContent = it.ProcedimentoNome || "";
        card.hidden = false; busca.parentElement.hidden = true;
        linha.classList.add("escolhido");
        atualizarFalta();
      },
    });
    if (focar === true) busca.focus();
  }
  $("ext_add_proc").addEventListener("click", () => {
    // Já existe uma linha vazia: vai para ela em vez de criar outra.
    const vazia = document.querySelector("#ext_procedimentos .ext-proc-linha:not(.escolhido) input[type=text]");
    if (vazia) { vazia.focus(); return; }
    adicionarProcedimento(true);
  });

  // ---------------------------------------------------------------- o que falta
  // O rodapé diz, ao vivo, o que ainda impede o salvar — em vez de só
  // descobrir no clique, um alerta por vez.
  function faltando() {
    const f = [];
    if (!tipoEscolhido) f.push("externa ou interna");
    if (!paciente || !paciente.id) f.push("paciente");
    else if (soDigitos($("ext_paciente_tel").value).length < 8) f.push("telefone");
    if (!$("ext_medico_cod").value) f.push("médico");
    if (!$("ext_convenio_cod").value) f.push("convênio");
    if (!document.querySelector("#ext_procedimentos .ext-proc-linha.escolhido")) f.push("procedimento");
    if (!$("ext_lateralidade").value) f.push(area === "geral" ? "lado" : "olho");
    return f;
  }
  function atualizarFalta() {
    const el = $("ext_falta");
    if (!el) return;
    const f = faltando();
    el.classList.toggle("pronto", !f.length);
    el.textContent = f.length ? "Falta: " + f.join(", ") : "✓ Pronto para salvar";
  }
  ["input", "change"].forEach((ev) => $("form-inserir-externo").addEventListener(ev, atualizarFalta));

  // ---------------------------------------------------------------- submit
  $("form-inserir-externo").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!tipoEscolhido) { avisar("Escolha se a solicitação é externa ou interna."); return; }
    if (!paciente || !paciente.id) { avisar("Confirme o paciente pelo CPF ou pelo nome."); return; }
    if (soDigitos($("ext_paciente_tel").value).length < 8) {
      avisar("Telefone do paciente é obrigatório.");
      $("ext_paciente_tel").focus();
      return;
    }

    // Todos os campos são obrigatórios ao criar. Médico e convênio valem só
    // escolhidos da lista: o texto digitado sem escolher não leva o código.
    if (!$("ext_medico_cod").value) {
      avisar("Escolha o médico na lista.");
      (($("ext_medico_sel") && !$("ext_medico_sel").hidden) ? $("ext_medico_sel") : $("ext_medico_busca")).focus();
      return;
    }
    if (!$("ext_convenio_cod").value) {
      avisar("Escolha o convênio na lista.");
      $("ext_convenio_busca").focus();
      return;
    }
    if (!$("ext_lateralidade").value) {
      avisar("Informe a lateralidade.");
      document.querySelector(`#${area === "geral" ? "ext_lados_geral" : "ext_lados_olho"} [data-lado]`).focus();
      return;
    }

    const procedimentos = [];
    document.querySelectorAll("#ext_procedimentos .ext-proc-linha").forEach((linha) => {
      const id = linha.querySelector("input[id$='_id']")?.value?.trim();
      const nome = linha.querySelector("input[id$='_nome']")?.value?.trim();
      if (id && nome) procedimentos.push({ ProcedimentoID: id, ProcedimentoNome: nome });
    });
    if (!procedimentos.length) { avisar("Adicione ao menos um procedimento."); return; }

    const payload = {
      PacienteID: paciente.id,
      PacienteNome: paciente.nome,
      PacienteTelefone: $("ext_paciente_tel").value || null,
      Lateralidade: ($("ext_lateralidade").value || "").trim(),
      ConvenioCod: $("ext_convenio_cod").value || null,
      ConvenioNome: $("ext_convenio_nome").value || null,
      EmpresaCod: $("ext_empresa_cod").value || null,
      EmpresaNome: $("ext_empresa_nome").value || null,
      Marca: $("ext_marca").value || null,
      MedicoCod: $("ext_medico_cod").value || null,
      MedicoNome: $("ext_medico_nome").value || null,
      Procedimentos: procedimentos,
      Tipo: tipo,
    };

    const btn = e.submitter || document.querySelector(".btn-ext--salvar");
    if (btn) btn.disabled = true;
    try {
      const r = await fetch("/inserir_solicitacao_externa", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const j = await r.json();
      if (j.sucesso) {
        avisar(`Solicitação ${j.SolicitacaoID || ""} inserida com sucesso!`);
        if (typeof window.SGI_APOS_INSERIR === "function") { window.SGI_APOS_INSERIR(j); return; }
        fecharModalInserirExterno();
        location.reload();
      } else {
        avisar(j.mensagem || "Falha ao inserir.");
      }
    } catch {
      avisar("Erro de comunicação com o servidor.");
    } finally {
      if (btn) btn.disabled = false;
    }
  });

  // ---------------------------------------------------------------- autocomplete genérico
  function autocomplete({ input, lista, url, render, onEscolher, aoVazio, desligado }) {
    const el = $(input);
    const ul = $(lista);
    if (!el || !ul) return;
    let timer;
    el.addEventListener("input", () => {
      clearTimeout(timer);
      if (desligado && desligado()) return;
      const termo = el.value.trim();
      if (termo.length < 2) { fecharLista(lista); return; }
      timer = setTimeout(async () => {
        try {
          const r = await fetch(`${url}${url.includes("?") ? "&" : "?"}q=${encodeURIComponent(termo)}`);
          const dados = await r.json();
          mostrarLista(lista, dados, onEscolher, render,
                       aoVazio ? () => aoVazio(termo) : null);
        } catch { fecharLista(lista); }
      }, 280);
    });
    el.addEventListener("keydown", (e) => {
      const itens = [...ul.querySelectorAll("li")];
      if (!itens.length) return;
      let i = itens.findIndex((x) => x.classList.contains("ativo"));
      if (e.key === "ArrowDown") { e.preventDefault(); i = Math.min(i + 1, itens.length - 1); }
      else if (e.key === "ArrowUp") { e.preventDefault(); i = Math.max(i - 1, 0); }
      else if (e.key === "Enter" && i >= 0) { e.preventDefault(); itens[i].click(); return; }
      else return;
      itens.forEach((x) => x.classList.remove("ativo"));
      if (itens[i]) itens[i].classList.add("ativo");
    });
  }

  function mostrarLista(listaId, dados, onEscolher, render, aoVazio) {
    const ul = $(listaId);
    ul.innerHTML = "";
    if (!dados || !dados.length) {
      // Busca sem resultado não é beco sem saída quando é paciente: o caminho
      // é cadastrar. Antes a lista só fechava, e quem buscava pelo NOME ficava
      // sem saber que havia saída — a oferta de cadastro só existia na busca
      // por CPF, logo abaixo, e ninguém a via.
      if (aoVazio) {
        const li = document.createElement("li");
        li.className = "ext-lista-vazia";
        li.innerHTML = "Paciente não encontrado · <b>cadastrar no MV</b>";
        li.addEventListener("click", () => { fecharLista(listaId); aoVazio(); });
        ul.appendChild(li);
        ul.classList.add("aberta");
        return;
      }
      fecharLista(listaId); return;
    }
    dados.forEach((it) => {
      const info = render ? render(it) : { texto: it.PacienteNome, sub: ["cód. MV " + it.PacienteID, it.PacienteCPF && "CPF " + it.PacienteCPF].filter(Boolean).join(" · ") };
      const li = document.createElement("li");
      li.innerHTML = `${escapar(info.texto)}${info.sub ? `<small>${escapar(info.sub)}</small>` : ""}`;
      li.addEventListener("click", () => { fecharLista(listaId); onEscolher(it); });
      ul.appendChild(li);
    });
    ul.classList.add("aberta");
  }

  function fecharLista(id) { const ul = $(id); if (ul) { ul.classList.remove("aberta"); ul.innerHTML = ""; } }
  function fecharTodasListas() { document.querySelectorAll(".ext-opcoes").forEach((u) => u.classList.remove("aberta")); }
  function escapar(s) { const d = document.createElement("div"); d.textContent = s == null ? "" : s; return d.innerHTML; }

  document.addEventListener("click", (e) => {
    if (!e.target.closest(".ext-busca")) fecharTodasListas();
  });

  // ---------------------------------------------------------------- máscara
  // O telefone do paciente é a única que sobrou aqui: as do cadastro (CPF,
  // nascimento, celular, CEP) foram com o formulário para o módulo
  // compartilhado, junto com a busca de endereço no ViaCEP.
  ligarMascara("ext_paciente_tel", mascaraCelular, true);
})();
