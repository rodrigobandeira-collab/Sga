// ============ ABRIR / FECHAR ============
async function abrirModalInserirSus() {
  const modal = document.getElementById("modal-inserir-sus");

  // 🔹 limpar campos básicos
  document.getElementById("paciente_nome_sus").value = "";
  document.getElementById("paciente_telefone_sus").value = "";
  document.getElementById("lateralidade_sus").value = "";
  document.getElementById("paciente_prontuario_sus").value = "";

  // 🔹 mostrar carregando no campo do código
  const campoCodigo = document.getElementById("paciente_id_sus");
  campoCodigo.value = "⏳ Gerando código...";

  // 🔹 limpar autocompletes
  limparBuscaSus("paciente");
  limparBuscaSus("empresa");
  limparBuscaSus("medico");

  // 🔹 limpar lista de procedimentos
  const listaProc = document.getElementById("lista-procedimentos-sus");
  listaProc.innerHTML = "";
  adicionarProcedimentoLinhaSus(); // inicia com 1 linha

  // 🔹 preencher data da solicitação
  const agora = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  document.getElementById("data_solicitacao_preview_sus").value =
    `${pad(agora.getDate())}/${pad(agora.getMonth() + 1)}/${agora.getFullYear()} ${pad(agora.getHours())}:${pad(agora.getMinutes())}`;

  // 🔹 gerar código da solicitação SUS (S00001)
  try {
    const resp = await fetch("/prox_solicitacao_id_sus", { credentials: "include" });
    const data = await resp.json();

    if (data.proximo_id) {
      campoCodigo.value = data.proximo_id;
    } else {
      campoCodigo.value = "Erro ao gerar código";
      console.error("Erro:", data.erro);
    }
  } catch (err) {
    console.error("Erro ao buscar código:", err);
    campoCodigo.value = "Erro";
  }

  // 🔹 Carregar convênios SUS do banco de dados
  await carregarConveniosSus();

  // 🔹 exibir o modal
  modal.style.display = "flex";
}

function fecharModalInserirSus() {
  document.getElementById("modal-inserir-sus").style.display = "none";
}

// ============ CARREGAR CONVÊNIOS SUS ============
async function carregarConveniosSus() {
  const selectConvenio = document.getElementById("convenio_sus");
  if (!selectConvenio) return;
  
  try {
    const resp = await fetch("/buscar_convenios_sus", { credentials: "include" });
    const convenios = await resp.json();
    
    console.log(`[MODAL-INSERIR-SUS] Convênios SUS recebidos:`, convenios);
    
    // Limpa opções existentes (exceto a primeira "Selecione...")
    selectConvenio.innerHTML = '<option value="">Selecione o convênio SUS</option>';
    
    // Adiciona convênios do banco
    convenios.forEach(conv => {
      const option = document.createElement("option");
      option.value = conv.ConvenioCod;
      const nomeExibicao = conv.ConvenioNome || "SUS";
      option.textContent = `${conv.ConvenioCod} - ${nomeExibicao}`;
      option.dataset.nome = nomeExibicao; // Armazena o nome para uso posterior
      selectConvenio.appendChild(option);
      console.log(`[MODAL-INSERIR-SUS] Adicionado convênio: ${conv.ConvenioCod} - ${nomeExibicao}`);
    });
    
    // Limpa campos hidden
    document.getElementById("convenio_cod_sus").value = "";
    document.getElementById("convenio_nome_sus").value = "";
  } catch (err) {
    console.error("[MODAL-INSERIR-SUS] Erro ao carregar convênios SUS:", err);
    // Mantém valores padrão em caso de erro
  }
}

// ============ UTIL ============

function limparBuscaSus(prefix) {
  const inputBusca = document.getElementById(`${prefix}_busca_sus`);
  const inputCod = document.getElementById(`${prefix}_cod_sus`);
  const inputNome = document.getElementById(`${prefix}_nome_sus`);
  const lista = document.getElementById(`lista_${prefix}_sus`);
  const btnX = document.getElementById(`btn-limpar-${prefix}-sus`);

  if (inputBusca) inputBusca.value = "";
  if (inputCod) inputCod.value = "";
  if (inputNome) inputNome.value = "";
  if (lista) lista.style.display = "none";
  if (btnX) btnX.classList.remove("visivel");
  
  // Limpar campos específicos do paciente quando limpar a busca
  if (prefix === "paciente") {
    const pacienteNome = document.getElementById("paciente_nome_sus");
    const pacienteTelefone = document.getElementById("paciente_telefone_sus");
    const pacienteProntuario = document.getElementById("paciente_prontuario_sus");
    if (pacienteNome) pacienteNome.value = "";
    if (pacienteTelefone) pacienteTelefone.value = "";
    if (pacienteProntuario) pacienteProntuario.value = "";
  }
}

function inicializarAutocompleteGenericoSus(cfg) {
  const { prefix, url, mapCampos, onPick } = cfg;

  const inputBusca = document.getElementById(`${prefix}_busca_sus`);
  const lista = document.getElementById(`lista_${prefix}_sus`);
  const btnX = document.getElementById(`btn-limpar-${prefix}-sus`);
  if (!inputBusca) return;

  inputBusca.addEventListener("paste", (e) => e.preventDefault());
  inputBusca.addEventListener("input", () => {
    btnX?.classList.toggle("visivel", !!inputBusca.value.trim());
  });

  btnX?.addEventListener("click", () => {
    limparBuscaSus(prefix);
    inputBusca.focus();
  });

  let timer;
  inputBusca.addEventListener("input", () => {
    clearTimeout(timer);
    const termo = inputBusca.value.trim();
    if (!termo) {
      lista.style.display = "none";
      return;
    }

    timer = setTimeout(async () => {
      if (termo.length < 2) {
        lista.style.display = "none";
        return;
      }
      try {
        const resp = await fetch(`${url}?q=${encodeURIComponent(termo)}`);
        const dados = await resp.json();
        console.log(`[MODAL-INSERIR-SUS] Busca ${prefix}: termo="${termo}", resultados=${dados?.length || 0}`, dados);
        lista.innerHTML = "";
        if (dados && dados.length) {
          dados.forEach((it) => {
            const m = mapCampos(it);
            const li = document.createElement("li");
            li.textContent = `${m.cod ?? ""}${m.cod ? " - " : ""}${m.nome ?? ""}`;
            li.onclick = () => {
              onPick(m);
              lista.style.display = "none";
              btnX?.classList.add("visivel");
            };
            lista.appendChild(li);
          });
          lista.style.display = "block";
        } else {
          lista.style.display = "none";
        }
      } catch (e) {
        console.error(`[MODAL-INSERIR-SUS] Erro ao buscar ${prefix}:`, e);
        lista.style.display = "none";
      }
    }, 300);
  });

  window.addEventListener("click", (e) => {
    if (!e.target.closest(".campo-busca")) lista.style.display = "none";
  });
}

// ============ PROCEDIMENTOS ============
function adicionarProcedimentoLinhaSus() {
  const container = document.getElementById("lista-procedimentos-sus");
  const idx = container.children.length + 1;
  const div = document.createElement("div");
  div.classList.add("proced-linha");
  div.innerHTML = `
    <div class="campo-busca">
      <input type="text" id="proced_${idx}_busca_sus" placeholder="Buscar procedimento..." autocomplete="off">
      <input type="hidden" id="proced_${idx}_id_sus">
      <input type="hidden" id="proced_${idx}_nome_sus">
      <button type="button" id="btn-limpar-proced-${idx}-sus" class="btn-x">×</button>
      <ul id="lista_proced_${idx}_sus" class="lista-opcoes"></ul>
    </div>
    <button type="button" class="btn-remover" onclick="this.parentElement.remove()">🗑️</button>
  `;
  container.appendChild(div);

  inicializarAutocompleteGenericoSus({
    prefix: `proced_${idx}`,
    url: "/buscar_procedimento",
    mapCampos: (it) => ({ cod: it.ProcedimentoID, nome: it.ProcedimentoNome }),
    onPick: (m) => {
      document.getElementById(`proced_${idx}_busca_sus`).value = `${m.cod} - ${m.nome}`;
      document.getElementById(`proced_${idx}_id_sus`).value = m.cod ?? "";
      document.getElementById(`proced_${idx}_nome_sus`).value = m.nome ?? "";
    },
  });
}

// ============ INIT ============
document.addEventListener("DOMContentLoaded", () => {
  // PACIENTE
  inicializarAutocompleteGenericoSus({
    prefix: "paciente",
    url: "/buscar_paciente",
    mapCampos: (it) => ({
      cod: it.PacienteID,
      nome: it.PacienteNome,
      telefone: it.PacienteTelefone
    }),
    onPick: (m) => {
      document.getElementById("paciente_busca_sus").value = `${m.cod} - ${m.nome}`;
      document.getElementById("paciente_nome_sus").value = m.nome || "";
      document.getElementById("paciente_telefone_sus").value = (m.telefone || "")
        .replace(/ {2,}/g, " ")
        .replace(/\/\s*$/, "");
      document.getElementById("paciente_prontuario_sus").value = m.cod || "";
    },
  });

  // EMPRESA SUS (apenas códigos 38, 39, 40, 41, 42, 43, 44)
  inicializarAutocompleteGenericoSus({
    prefix: "empresa",
    url: "/buscar_empresa_sus",
    mapCampos: (it) => ({ cod: it.EmpresaCod, nome: it.EmpresaNome }),
    onPick: (m) => {
      document.getElementById("empresa_busca_sus").value = `${m.cod} - ${m.nome}`;
      document.getElementById("empresa_cod_sus").value = m.cod ?? "";
      document.getElementById("empresa_nome_sus").value = m.nome ?? "";
    },
  });

  // MÉDICO
  inicializarAutocompleteGenericoSus({
    prefix: "medico",
    url: "/buscar_medico",
    mapCampos: (it) => ({ cod: it.MedicoCod, nome: it.MedicoNome }),
    onPick: (m) => {
      document.getElementById("medico_busca_sus").value = `${m.cod} - ${m.nome}`;
      document.getElementById("medico_cod_sus").value = m.cod ?? "";
      document.getElementById("medico_nome_sus").value = m.nome ?? "";
    },
  });

  // CONVÊNIO SUS - atualizar campos hidden quando selecionar
  document.getElementById("convenio_sus")?.addEventListener("change", function() {
    const cod = this.value;
    const selectedOption = this.options[this.selectedIndex];
    // Tenta pegar do dataset primeiro, depois do textContent
    const nome = selectedOption?.dataset?.nome || 
                 (selectedOption ? selectedOption.textContent.split(" - ")[1] || "SUS" : "SUS");
    document.getElementById("convenio_cod_sus").value = cod || "";
    document.getElementById("convenio_nome_sus").value = cod ? nome.trim() : "";
    console.log(`[MODAL-INSERIR-SUS] Convênio selecionado: ${cod} - ${nome}`);
  });

  // BOTÃO ADICIONAR PROCEDIMENTO
  document.getElementById("btn-adicionar-proced-sus")?.addEventListener("click", adicionarProcedimentoLinhaSus);

  // SUBMIT
  const form = document.getElementById("form-inserir-sus");
  form?.addEventListener("submit", async (e) => {
    e.preventDefault();

    const procedimentos = [];
    document.querySelectorAll("#lista-procedimentos-sus .proced-linha").forEach((div) => {
      const id = div.querySelector("input[id*='_id_sus']")?.value?.trim();
      const nome = div.querySelector("input[id*='_nome_sus']")?.value?.trim();
      if (id && nome) procedimentos.push({ ProcedimentoID: id, ProcedimentoNome: nome });
    });

    const convenioCod = document.getElementById("convenio_sus").value;
    const convenioNome = document.getElementById("convenio_nome_sus").value || "SUS";
    if (!convenioCod) {
      alert("Selecione um convênio SUS.");
      return;
    }

    const payload = {
      PacienteID: document.getElementById("paciente_prontuario_sus").value,
      PacienteNome: document.getElementById("paciente_nome_sus").value,
      PacienteTelefone: document.getElementById("paciente_telefone_sus").value || null,
      Lateralidade: (document.getElementById("lateralidade_sus").value || "").trim(),
      ConvenioCod: convenioCod,
      ConvenioNome: convenioNome, // Usa o nome real do convênio do banco
      EmpresaCod: document.getElementById("empresa_cod_sus").value || null,
      EmpresaNome: document.getElementById("empresa_nome_sus").value || null,
      Marca: "SUS", // Fixo como SUS
      MedicoCod: document.getElementById("medico_cod_sus").value || null,
      MedicoNome: document.getElementById("medico_nome_sus").value || null,
      Procedimentos: procedimentos,
    };

    if (!payload.PacienteNome || !payload.PacienteID) {
      alert("Selecione um paciente válido (com prontuário).");
      return;
    }

    if (!payload.EmpresaCod || !payload.EmpresaNome) {
      alert("Selecione uma empresa.");
      return;
    }

    if (procedimentos.length === 0) {
      alert("Adicione ao menos um procedimento válido.");
      return;
    }

    try {
      const r = await fetch("/inserir_solicitacao_sus", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const j = await r.json();
      if (j.sucesso) {
        alert(`Solicitação SUS ${j.SolicitacaoID} inserida com sucesso!`);
        fecharModalInserirSus();
        // Redireciona para a página de autorização SUS com o status_id do primeiro status
        window.location.href = SGA_URL("/autorizacao_sus_orientador?status_id=1");
      } else {
        alert(j.mensagem || "Falha ao inserir.");
      }
    } catch (e) {
      console.error(e);
      alert("Erro de comunicação com o servidor.");
    }
  });
});
