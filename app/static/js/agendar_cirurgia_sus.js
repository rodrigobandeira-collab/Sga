// ======================================================
// 🔹 Função para autocomplete
// ======================================================
function aplicarAutocomplete(input) {
  const tipo = input.dataset.tipo;
  let rota = '';

  if (tipo === 'medico') rota = '/buscar_medico';
  if (tipo === 'convenio') rota = '/buscar_convenio_externo';
  if (tipo === 'procedimento') rota = '/buscar_procedimento';

  const lista = document.createElement('div');
  lista.classList.add('autocomplete-list');
  input.parentNode.appendChild(lista);

  let debounceId;
  input.addEventListener('input', () => {
    clearTimeout(debounceId);
    debounceId = setTimeout(async () => {
      const termo = input.value.trim();
      lista.innerHTML = '';
      if (termo.length < 2) return;

      try {
        const res = await fetch(`${rota}?q=${encodeURIComponent(termo)}`);
        const dados = await res.json();

        dados.forEach(item => {
          const nome = item.MedicoNome || item.ConvenioNome || item.ProcedimentoNome;
          const cod = item.MedicoCod || item.ConvenioCod || item.ProcedimentoID;
          const div = document.createElement('div');
          div.classList.add('autocomplete-item');
          div.textContent = `${cod} - ${nome}`;
          div.onclick = () => {
            input.value = `${cod} - ${nome}`;
            lista.innerHTML = '';
          };
          lista.appendChild(div);
        });
      } catch (err) {
        console.error("Erro ao buscar autocomplete:", err);
      }
    }, 350);
  });

  document.addEventListener('click', e => {
    if (!input.parentNode.contains(e.target)) lista.innerHTML = '';
  });
}

// ======================================================
// 🔹 Toast de feedback (sucesso / erro)
// ======================================================
function exibirToast(msg, tipo = "sucesso") {
  const toast = document.createElement("div");
  toast.className = `toast ${tipo}`;
  toast.textContent = msg;
  document.body.appendChild(toast);
  setTimeout(() => toast.classList.add("show"), 50);
  setTimeout(() => {
    toast.classList.remove("show");
    setTimeout(() => toast.remove(), 300);
  }, 3000);
}

// ======================================================
// 🔹 Inicialização da página SUS
// ======================================================
function initAgendarCirurgiaSus() {
  if (document.body?.dataset?.agendarCirurgiaSusInit === "1") return;
  if (document.body) document.body.dataset.agendarCirurgiaSusInit = "1";

  const container = document.getElementById('procedimentosContainer');
  const btnAdd = document.getElementById('btnAddProcedimento');
  const btnCancelar = document.getElementById('btnCancelarCirurgia');
  const form = document.getElementById('formCirurgia');
  const solicitacaoId = form?.dataset?.solicitacao || "";
  const telefoneInput = document.getElementById("telefonePaciente");

  const modal = document.getElementById("modalComentariosAgendamento");
  const btnAbrir = document.getElementById("btnSelecionarComentarios");
  const btnCancelarComentarios = document.getElementById("btnCancelarComentariosAgendamento");
  const btnConfirmar = document.getElementById("btnConfirmarComentariosAgendamento");
  const contador = document.getElementById("contadorComentarios");

  // Aplica autocomplete aos campos existentes
  document.querySelectorAll('.autocomplete').forEach(aplicarAutocomplete);

  // Limita telefone carregado a 11 dígitos
  if (telefoneInput) {
    const apenasNumeros = telefoneInput.value.replace(/\D/g, "").slice(0, 11);
    telefoneInput.value = apenasNumeros;
  }

  // ======================================================
  // 🔹 Modal de comentários
  // ======================================================
  if (modal && btnAbrir && btnCancelarComentarios && btnConfirmar && contador) {
    const atualizarContador = () => {
      const qtd = document.querySelectorAll(".chkComentarioAgendamento:checked").length;
      contador.textContent = qtd === 0 ? "Nenhum comentário selecionado (pode enviar sem anotação)" : `${qtd} comentário(s) selecionado(s)`;
      contador.style.color = qtd === 0 ? "#666" : "#28a745";
    };

    btnAbrir.addEventListener("click", () => modal.style.display = "flex");
    btnCancelarComentarios.addEventListener("click", () => modal.style.display = "none");
    btnConfirmar.addEventListener("click", () => {
      atualizarContador();
      modal.style.display = "none";
    });
  }

  // ======================================================
  // 🔹 Botão Voltar — retorna para Autorização SUS
  // ======================================================
  if (btnCancelar) {
    btnCancelar.addEventListener('click', (e) => {
      e.preventDefault();
      window.location.href = SGA_URL('/autorizacao_sus_orientador?status_id=12');
    });
  }

  // ======================================================
  // 🔹 Adicionar novas linhas de procedimento
  // ======================================================
  if (btnAdd) {
    btnAdd.addEventListener('click', () => {
      const linha = document.createElement('div');
      linha.className = 'procedimento-row';
      linha.dataset.tipo = 'novo';
      linha.innerHTML = `
        <input type="text" name="procedimentoSolicitado" value="(Novo procedimento)" readonly>
        <div class="campo-busca">
          <input type="text" class="autocomplete" data-tipo="procedimento" 
                 name="procedimentoVinculado" placeholder="Buscar procedimento para vincular...">
          <button type="button" class="btn-clear" onclick="this.previousElementSibling.value=''">×</button>
        </div>
        <div class="procedimento-actions">
          <div class="nao-enviar">
            <input type="checkbox" name="naoEnviar" value="1">
            <label>Não enviar para agendamento</label>
          </div>
          <button type="button" class="btn-remove" 
                  onclick="this.closest('.procedimento-row').remove()">🗑️ Remover</button>
        </div>
      `;
      container.appendChild(linha);
      linha.querySelectorAll('.autocomplete').forEach(aplicarAutocomplete);
    });
  }

  // ======================================================
  // 🔹 Submeter formulário via fetch (com toasts)
  // ======================================================
  form?.addEventListener('submit', async (e) => {
    e.preventDefault();

    const comentariosSelecionados = Array.from(
      document.querySelectorAll('.chkComentarioAgendamento:checked')
    ).map(cb => {
      const label = cb.closest('.comentario-item');
      if (!label) return null;
      return {
        UsuarioNome: label.dataset.usuario || 'Usuário',
        DataRegistro: label.dataset.data || '',
        ComentarioTexto: label.dataset.texto || ''
      };
    }).filter(Boolean);

    const telefonePacienteRaw = form.telefonePaciente?.value || "";
    const telefonePaciente = telefonePacienteRaw.replace(/\D/g, "").slice(0, 11);

    // Origem fixa para SUS
    const origemValue = '/autorizacao_sus_orientador';
    console.log(`[AGENDAR_CIRURGIA_SUS] Origem fixa: ${origemValue}`);
    
    const data = {
      solicitacaoId,
      pacienteCodigo: form.pacienteCodigo.value,
      pacienteNome: form.pacienteNome.value,
      telefonePaciente,
      convenioCodigo: (form.convenio?.value || '').split(' - ')[0].trim() || '',
      dataCirurgia: form.dataCirurgia.value,
      horaInicio: form.horaInicio.value,
      horaFim: form.horaFim.value,
      salaCodigo: form.salaCodigo?.value || "01",
      anestesiaCodigo: form.anestesiaCodigo.value,
      lateralidade: form.lateralidade?.value || "",
      cirurgiao: form.cirurgiao?.value || "",
      anestesista: form.anestesista?.value || "",
      observacao: form.observacao.value,
      origem: origemValue, // Origem fixa para SUS
      procedimentos: [],
      comentariosSelecionados
    };

    document.querySelectorAll('.procedimento-row').forEach(row => {
      const solicitado = row.querySelector('[name="procedimentoSolicitado"]').value;
      const vinculado = row.querySelector('[name="procedimentoVinculado"]').value;
      const naoEnviar = row.querySelector('[name="naoEnviar"]')?.checked || false;
      data.procedimentos.push({ solicitado, vinculado, naoEnviar });
    });

    console.log("📦 Enviando dados:", data);

    try {
      const res = await fetch('/cirurgia/inserir', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data)
      });

      let resposta;
      try {
        resposta = await res.json();
      } catch {
        throw new Error("Resposta inválida do servidor");
      }

      console.log("📥 Resposta:", resposta);

      if (resposta.status === 'ok') {
        const match = resposta.msg && resposta.msg.match(/n[º°]?\s*(\d+)/i);
        const toastMsg = match
          ? `✅ Cirurgia nº ${match[1]} agendada.`
          : "✅ Cirurgia agendada.";
        exibirToast(toastMsg, "sucesso");

        // Redirect fixo para Autorização SUS
        const redirectUrl = "/autorizacao_sus_orientador?status_id=14";
        console.log(`[AGENDAR_CIRURGIA_SUS] 🎯 Redirecionando para: ${redirectUrl}`);
        
        setTimeout(() => {
          window.location.href = redirectUrl;
        }, 5000);
      } else {
        exibirToast(`❌ Erro: ${resposta.msg || 'Falha ao registrar cirurgia.'}`, "erro");
      }

    } catch (err) {
      console.error("❌ Erro no envio:", err);
      let msgErro = "Erro ao enviar os dados da cirurgia.";
      if (err.message && err.message.includes("JSON")) {
        msgErro = "Servidor retornou resposta inválida. Verifique se tem permissão para agendar.";
      }
      exibirToast(`❌ ${msgErro}`, "erro");
    }
  });
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initAgendarCirurgiaSus);
} else {
  initAgendarCirurgiaSus();
}
