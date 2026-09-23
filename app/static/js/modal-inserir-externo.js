/* ============================================================================
   Modal — Nova solicitação externa
   Dados de paciente/médico/convênio/procedimento vêm do MV (Oracle), ao vivo.
   CPF é o primeiro campo: confirma o paciente e evita cadastro duplicado.
   Quando o CPF não existe no MV, oferece cadastrar o paciente (a gravação no
   MV pode estar desligada — o backend avisa e nada é gravado nesse caso).
   ========================================================================== */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const avisar = (msg) => (window.avisar ? window.avisar(msg) : alert(msg));
  const soDigitos = (t) => (t || "").replace(/\D/g, "");

  // ---------------------------------------------------------------- máscaras
  const mascaraCPF = (v) => {
    const d = soDigitos(v).slice(0, 11);
    return d
      .replace(/^(\d{3})(\d)/, "$1.$2")
      .replace(/^(\d{3})\.(\d{3})(\d)/, "$1.$2.$3")
      .replace(/\.(\d{3})(\d)/, ".$1-$2");
  };
  const mascaraData = (v) => {
    const d = soDigitos(v).slice(0, 8);
    return d
      .replace(/^(\d{2})(\d)/, "$1/$2")
      .replace(/^(\d{2})\/(\d{2})(\d)/, "$1/$2/$3");
  };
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
  window.abrirModalInserirExterno = async function () {
    const modal = $("modal-inserir-externo");
    resetar();
    modal.classList.add("aberto");

    const agora = new Date();
    const p = (n) => String(n).padStart(2, "0");
    $("ext_data").textContent =
      `${p(agora.getDate())}/${p(agora.getMonth() + 1)}/${agora.getFullYear()} ` +
      `${p(agora.getHours())}:${p(agora.getMinutes())}`;

    $("ext_codigo").textContent = "…";
    try {
      const r = await fetch("/prox_solicitacao_id", { credentials: "include" });
      const d = await r.json();
      $("ext_codigo").textContent = d.proximo_id || "novo";
    } catch { $("ext_codigo").textContent = "novo"; }

    // marca é fixa (MAX DAY OFTALMO), definida no HTML; garante o valor:
    if ($("ext_marca")) $("ext_marca").value = "MAX DAY OFTALMO";
    $("ext_cpf").focus();
  };

  window.fecharModalInserirExterno = function () {
    $("modal-inserir-externo").classList.remove("aberto");
  };

  function resetar() {
    paciente = null;
    ["ext_cpf", "ext_paciente_busca", "ext_paciente_tel",
     "ext_medico_busca", "ext_medico_cod", "ext_medico_nome",
     "ext_convenio_busca", "ext_convenio_cod", "ext_convenio_nome",
     "ext_lateralidade"].forEach((id) => { if ($(id)) $(id).value = ""; });
    $("ext_cpf_estado").textContent = "";
    $("ext_cpf_estado").className = "ext-hint";
    $("ext_paciente_dados").hidden = true;
    $("ext_paciente_naoexiste").hidden = true;
    $("ext_cadastro").hidden = true;
    fecharTodasListas();
    $("ext_procedimentos").innerHTML = "";
    adicionarProcedimento();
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
    $("ext_paciente_naoexiste").hidden = true;
    $("ext_cadastro").hidden = true;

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
        estado.textContent = "";
        $("ext_paciente_naoexiste").hidden = false;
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
    $("ext_paciente_cpf_lbl").textContent = p.PacienteCPF ? "CPF " + p.PacienteCPF : "";
    $("ext_paciente_nasc_lbl").textContent = p.PacienteNascimento ? "Nasc. " + p.PacienteNascimento : "";
    $("ext_paciente_tel").value = (p.PacienteTelefone || "").replace(/\s{2,}/g, " ").replace(/\/\s*$/, "");
    $("ext_paciente_dados").hidden = false;
    $("ext_paciente_naoexiste").hidden = true;
    $("ext_cadastro").hidden = true;
    fecharLista("ext_paciente_lista");
    $("ext_paciente_busca").value = "";
  }

  $("ext_btn_cpf").addEventListener("click", buscarPorCpf);
  $("ext_cpf").addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); buscarPorCpf(); }
  });
  $("ext_paciente_trocar").addEventListener("click", () => {
    paciente = null;
    $("ext_paciente_dados").hidden = true;
    $("ext_paciente_detalhe").hidden = true;
    $("ext_cpf").value = ""; $("ext_cpf").focus();
    $("ext_cpf_estado").textContent = "";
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
      sub: [it.PacienteCPF && "CPF " + it.PacienteCPF, it.PacienteNascimento].filter(Boolean).join(" · "),
    }),
    onEscolher: escolherPaciente,
  });

  // ---------------------------------------------------------------- cadastro
  $("ext_btn_cadastrar").addEventListener("click", () => {
    $("ext_cad_cpf").value = mascaraCPF($("ext_cpf").value);
    $("ext_cad_nome").value = "";
    $("ext_cad_nasc").value = "";
    $("ext_cad_sexo").value = "";
    $("ext_cad_mae").value = "";
    $("ext_cad_ddd").value = "";
    $("ext_cad_cel").value = "";
    ["ext_cad_cep","ext_cad_endereco","ext_cad_numero","ext_cad_bairro",
     "ext_cad_cidade","ext_cad_uf","ext_cad_ibge"].forEach((id)=>{ if($(id)) $(id).value=""; });
    $("ext_cad_cep_estado").textContent = "";
    $("ext_cad_estado").textContent = "";
    $("ext_cadastro").hidden = false;
    $("ext_cad_nome").focus();
  });
  $("ext_cad_cancelar").addEventListener("click", () => { $("ext_cadastro").hidden = true; });

  $("ext_cad_salvar").addEventListener("click", async () => {
    const estado = $("ext_cad_estado");
    const btn = $("ext_cad_salvar");
    const payload = {
      cpf: $("ext_cad_cpf").value,
      nome: $("ext_cad_nome").value.trim(),
      nascimento: $("ext_cad_nasc").value.trim(),
      sexo: $("ext_cad_sexo").value,
      mae: $("ext_cad_mae").value.trim(),
      ddd: $("ext_cad_ddd").value.trim(),
      celular: $("ext_cad_cel").value.trim(),
      cep: $("ext_cad_cep").value.trim(),
      endereco: $("ext_cad_endereco").value.trim(),
      numero: $("ext_cad_numero").value.trim(),
      bairro: $("ext_cad_bairro").value.trim(),
      ibge: $("ext_cad_ibge").value.trim(),
    };
    // validação local antes de ir ao servidor
    if (payload.nome.length < 5 || !payload.nome.includes(" ")) {
      estado.textContent = "Informe o nome completo."; estado.className = "ext-hint erro"; return;
    }
    if (soDigitos(payload.nascimento).length !== 8) {
      estado.textContent = "Data de nascimento incompleta (dd/mm/aaaa)."; estado.className = "ext-hint erro"; return;
    }
    if (!payload.sexo) {
      estado.textContent = "Informe o sexo."; estado.className = "ext-hint erro"; return;
    }
    if (soDigitos(payload.ddd).length !== 2 || soDigitos(payload.celular).length < 8) {
      estado.textContent = "Telefone é obrigatório (DDD + número)."; estado.className = "ext-hint erro"; return;
    }
    if (payload.mae.length < 5 || !payload.mae.includes(" ")) {
      estado.textContent = "Informe o nome completo da mãe."; estado.className = "ext-hint erro"; return;
    }
    if (soDigitos(payload.cep).length !== 8) {
      estado.textContent = "CEP é obrigatório (8 dígitos)."; estado.className = "ext-hint erro"; return;
    }
    if (payload.endereco.length < 3) {
      estado.textContent = "Endereço é obrigatório (busque pelo CEP)."; estado.className = "ext-hint erro"; return;
    }
    estado.textContent = "Salvando…"; estado.className = "ext-hint"; btn.disabled = true;
    try {
      const r = await fetch("/cadastrar_paciente_mv", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const j = await r.json();
      if (r.status === 409 && j.duplicado) {
        estado.textContent = j.mensagem;
        estado.className = "ext-hint erro";
        if (j.pacientes && j.pacientes.length) {
          $("ext_cadastro").hidden = true;
          if (j.pacientes.length === 1) escolherPaciente(j.pacientes[0]);
          else mostrarLista("ext_paciente_lista", j.pacientes, escolherPaciente);
        }
      } else if (j.sucesso) {
        if (j.gravado && j.PacienteID) {
          estado.textContent = "";
          escolherPaciente({
            PacienteID: j.PacienteID, PacienteNome: payload.nome.toUpperCase(),
            PacienteCPF: payload.cpf, PacienteNascimento: payload.nascimento,
            PacienteTelefone: payload.ddd && payload.celular ? `(${payload.ddd}) ${payload.celular}` : "",
          });
        } else {
          // gravação no MV desligada — informa e não seleciona (sem ID real)
          estado.textContent = j.mensagem;
          estado.className = "ext-hint";
          avisar(j.mensagem);
        }
      } else {
        estado.textContent = j.mensagem || "Não foi possível cadastrar.";
        estado.className = "ext-hint erro";
      }
    } catch {
      estado.textContent = "Erro de comunicação com o servidor.";
      estado.className = "ext-hint erro";
    } finally {
      btn.disabled = false;
    }
  });

  // ---------------------------------------------------------------- médico / convênio
  autocomplete({
    input: "ext_medico_busca", lista: "ext_medico_lista", url: "/buscar_medico",
    render: (it) => ({ texto: it.MedicoNome, sub: it.MedicoConselho ? "CRM " + it.MedicoConselho : "" }),
    onEscolher: (it) => {
      $("ext_medico_busca").value = it.MedicoNome;
      $("ext_medico_cod").value = it.MedicoCod || "";
      $("ext_medico_nome").value = it.MedicoNome || "";
    },
  });
  autocomplete({
    input: "ext_convenio_busca", lista: "ext_convenio_lista", url: "/buscar_convenio_externo",
    render: (it) => ({ texto: it.ConvenioNome, sub: "cód. " + it.ConvenioCod }),
    onEscolher: (it) => {
      $("ext_convenio_busca").value = it.ConvenioNome;
      $("ext_convenio_cod").value = it.ConvenioCod || "";
      $("ext_convenio_nome").value = it.ConvenioNome || "";
    },
  });

  // ---------------------------------------------------------------- procedimentos
  let procSeq = 0;
  function adicionarProcedimento() {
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
       <button type="button" class="ext-proc-remover" title="Remover">&times;</button>`;
    linha.querySelector(".ext-proc-remover").addEventListener("click", () => linha.remove());
    $("ext_procedimentos").appendChild(linha);
    autocomplete({
      input: `proc_${i}_busca`, lista: `proc_${i}_lista`, url: "/buscar_procedimento",
      render: (it) => ({ texto: it.ProcedimentoNome, sub: "cód. " + it.ProcedimentoID }),
      onEscolher: (it) => {
        $(`proc_${i}_busca`).value = `${it.ProcedimentoID} - ${it.ProcedimentoNome}`;
        $(`proc_${i}_id`).value = it.ProcedimentoID || "";
        $(`proc_${i}_nome`).value = it.ProcedimentoNome || "";
      },
    });
  }
  $("ext_add_proc").addEventListener("click", adicionarProcedimento);

  // ---------------------------------------------------------------- submit
  $("form-inserir-externo").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!paciente || !paciente.id) { avisar("Confirme o paciente pelo CPF ou pelo nome."); return; }
    if (soDigitos($("ext_paciente_tel").value).length < 8) {
      avisar("Telefone do paciente é obrigatório.");
      $("ext_paciente_tel").focus();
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
  function autocomplete({ input, lista, url, render, onEscolher }) {
    const el = $(input);
    const ul = $(lista);
    if (!el || !ul) return;
    let timer;
    el.addEventListener("input", () => {
      clearTimeout(timer);
      const termo = el.value.trim();
      if (termo.length < 2) { fecharLista(lista); return; }
      timer = setTimeout(async () => {
        try {
          const r = await fetch(`${url}?q=${encodeURIComponent(termo)}`);
          const dados = await r.json();
          mostrarLista(lista, dados, onEscolher, render);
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

  function mostrarLista(listaId, dados, onEscolher, render) {
    const ul = $(listaId);
    ul.innerHTML = "";
    if (!dados || !dados.length) { fecharLista(listaId); return; }
    dados.forEach((it) => {
      const info = render ? render(it) : { texto: it.PacienteNome, sub: it.PacienteCPF ? "CPF " + it.PacienteCPF : "" };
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

  // ---------------------------------------------------------------- ligar máscaras
  ligarMascara("ext_cpf", mascaraCPF, true);
  ligarMascara("ext_cad_nasc", mascaraData, true);
  ligarMascara("ext_cad_cel", mascaraCelular, true);

  // ---------------------------------------------------------------- CEP / ViaCEP
  const mascaraCEP = (v) => soDigitos(v).slice(0, 8).replace(/^(\d{5})(\d)/, "$1-$2");
  ligarMascara("ext_cad_cep", mascaraCEP, true);

  async function buscarCep() {
    const cep = soDigitos($("ext_cad_cep").value);
    const estado = $("ext_cad_cep_estado");
    if (cep.length !== 8) {
      estado.textContent = "CEP deve ter 8 dígitos."; estado.className = "ext-hint erro"; return;
    }
    estado.textContent = "Buscando no ViaCEP…"; estado.className = "ext-hint";
    try {
      const r = await fetch(`https://viacep.com.br/ws/${cep}/json/`);
      const d = await r.json();
      if (d.erro) {
        estado.textContent = "CEP não encontrado."; estado.className = "ext-hint erro"; return;
      }
      $("ext_cad_endereco").value = (d.logradouro || "").toUpperCase();
      $("ext_cad_bairro").value = (d.bairro || "").toUpperCase();
      $("ext_cad_cidade").value = d.localidade || "";
      $("ext_cad_uf").value = d.uf || "";
      $("ext_cad_ibge").value = d.ibge || "";
      estado.textContent = "Endereço preenchido pelo CEP."; estado.className = "ext-hint ok";
      // foca o número, que o ViaCEP não traz
      $("ext_cad_numero").focus();
    } catch {
      estado.textContent = "Não foi possível consultar o ViaCEP.";
      estado.className = "ext-hint erro";
    }
  }
  $("ext_cad_cep_buscar").addEventListener("click", buscarCep);
  $("ext_cad_cep").addEventListener("blur", () => {
    if (soDigitos($("ext_cad_cep").value).length === 8) buscarCep();
  });
  $("ext_cad_cep").addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); buscarCep(); }
  });
  ligarMascara("ext_paciente_tel", mascaraCelular, true);
  const dddEl = $("ext_cad_ddd");
  if (dddEl) {
    dddEl.setAttribute("inputmode", "numeric");
    dddEl.addEventListener("input", () => { dddEl.value = soDigitos(dddEl.value).slice(0, 2); });
  }
})();
