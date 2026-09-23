// =========================================================
// 🔹 MODO DE TRATAMENTO DE AUTORIZAÇÕES
// =========================================================
document.addEventListener("DOMContentLoaded", () => {
  const btnModo = document.getElementById("btnModoTratamento");
  const btnConfig = document.getElementById("btnConfigTratamento");
  const modalConfig = document.getElementById("modalConfigTratamento");
  const btnSalvarConfig = document.getElementById("btnSalvarConfig");
  const btnCancelarConfig = document.getElementById("btnCancelarConfig");

  let modoAtivo = false;
  let diasLimite = 2;
  let tempoPorStatus = {};

  // =========================================================
  // 🔹 Ativar / Desativar Modo Tratamento
  // =========================================================
  btnModo.addEventListener("click", async () => {
    modoAtivo = !modoAtivo;
    document.body.classList.toggle("modo-tratamento-ativo", modoAtivo);
    btnModo.classList.toggle("ativo", modoAtivo);
    btnModo.textContent = modoAtivo ? "🔙 Sair do Modo" : "🩺 Modo de Tratamento";
    btnConfig.style.display = modoAtivo ? "inline-block" : "none";

    if (modoAtivo) await filtrarNaoTratados();
    else mostrarTodos();
  });

  // =========================================================
  // 🔹 Configuração
  // =========================================================
  btnConfig.addEventListener("click", () => (modalConfig.style.display = "flex"));
  btnCancelarConfig.addEventListener("click", () => (modalConfig.style.display = "none"));

  btnSalvarConfig.addEventListener("click", async () => {
    diasLimite = parseInt(document.getElementById("diasLimite").value) || 2;
    tempoPorStatus = {};

    document.querySelectorAll(".diasStatus").forEach((input) => {
      tempoPorStatus[input.dataset.status] = parseInt(input.value) || diasLimite;
    });

    modalConfig.style.display = "none";

    await fetch("/config_tratamento", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        dias_limite: diasLimite,
        tempos_por_status: tempoPorStatus
      })
    });

    await filtrarNaoTratados();
  });

  // =========================================================
  // 🔹 Mostrar todos os cards (sair do modo)
  // =========================================================
  function mostrarTodos() {
    document.querySelectorAll(".card").forEach((card) => {
      card.style.display = "block";
    });
  }

  // =========================================================
  // 🔹 Filtro: Mostrar apenas não tratados ou tratados com check
  // =========================================================
  async function filtrarNaoTratados() {
    try {
      const resp = await fetch("/autorizacoes/pendentes_tratamento", { cache: "no-store" });
      const data = await resp.json();

      // Normalização robusta
      let pendentes = [];
      let tratados = [];

      if (Array.isArray(data)) {
        pendentes = data;
      } else if (data && typeof data === "object") {
        if (Array.isArray(data.pendentes) || Array.isArray(data.tratados)) {
          pendentes = Array.isArray(data.pendentes) ? data.pendentes : [];
          tratados = Array.isArray(data.tratados) ? data.tratados : [];
        } else if (data.status && data.data && (Array.isArray(data.data.pendentes) || Array.isArray(data.data.tratados))) {
          pendentes = Array.isArray(data.data.pendentes) ? data.data.pendentes : [];
          tratados = Array.isArray(data.data.tratados) ? data.data.tratados : [];
        } else if (data.result && (Array.isArray(data.result.pendentes) || Array.isArray(data.result.tratados))) {
          pendentes = Array.isArray(data.result.pendentes) ? data.result.pendentes : [];
          tratados = Array.isArray(data.result.tratados) ? data.result.tratados : [];
        }
      }

      pendentes = Array.isArray(pendentes) ? pendentes : [];
      tratados = Array.isArray(tratados) ? tratados : [];

      const idsPendentes = new Set(pendentes.map(p => String(p.AutorizacaoID ?? p.autorizacao_id ?? p.id)));
      const idsTratados = new Set(tratados.map(t => String(t.AutorizacaoID ?? t.autorizacao_id ?? t.id)));

      // Atualiza a UI
      document.querySelectorAll(".card").forEach(card => {
        const id = card.dataset.autorizacao || card.dataset.solicitacao;
        if (idsPendentes.has(String(id))) {
          card.style.display = "block";
          card.classList.remove("tratado");
          const check = card.querySelector(".check-tratado");
          if (check) check.remove();
          return;
        }
        if (idsTratados.has(String(id))) {
          // Pode trocar "block" por "none" se quiser ocultar tratados
          card.style.display = "block";
          card.classList.add("tratado");
          if (!card.querySelector(".check-tratado")) {
            const check = document.createElement("div");
            check.className = "check-tratado";
            check.textContent = "✔️";
            card.appendChild(check);
          }
          return;
        }
        card.style.display = "none";
      });
    } catch (err) {
      console.error("Erro ao filtrar cards:", err);
    }
  }

  // =========================================================
  // 🔹 MODAL DE TRATAMENTO (Histórico + novo tratamento)
  // =========================================================
  window.abrirModalTratamento = async function (autorizacaoID, statusID) {
    const modal = document.getElementById("modalTratamento");
    modal.style.display = "flex";
    document.getElementById("tratamentoAutorizacaoID").value = autorizacaoID;
    document.getElementById("mensagemTratamento").value = "";
    document.getElementById("feedbackTratamento").innerText = "";

    const historicoDiv = document.getElementById("historicoTratamento");
    historicoDiv.innerHTML = `<p style="text-align:center;color:#888;">Carregando histórico...</p>`;

    try {
      const resp = await fetch(`/tratamentos/historico/${autorizacaoID}`);
      const data = await resp.json();

      if (data.status === "ok" && Array.isArray(data.historico) && data.historico.length > 0) {
        historicoDiv.innerHTML = data.historico.map(h => `
          <div class="mensagem-item">
            <strong>${h.UsuarioNome}</strong><br>
            ${h.Mensagem}<br>
            <span class="data">${h.DataTratamento}</span>
          </div>
        `).join("");
      } else {
        historicoDiv.innerHTML = `<p style="text-align:center;color:#aaa;">Sem histórico de tratamento.</p>`;
      }
    } catch (err) {
      historicoDiv.innerHTML = `<p style="text-align:center;color:red;">Erro ao carregar histórico.</p>`;
      console.warn("Erro ao buscar histórico:", err);
    }

    document.getElementById("btnSalvarTratamento").onclick = () => salvarTratamento(statusID);
  };

  window.fecharModalTratamento = function () {
    document.getElementById("modalTratamento").style.display = "none";
  };

  // =========================================================
  // 🔹 SALVAR TRATAMENTO
  // =========================================================
  window.salvarTratamento = async function (statusID) {
    const autorizacaoID = document.getElementById("tratamentoAutorizacaoID").value;
    const mensagem = document.getElementById("mensagemTratamento").value.trim();
    const feedback = document.getElementById("feedbackTratamento");

    if (!mensagem) {
      feedback.style.color = "red";
      feedback.textContent = "Digite uma mensagem de tratamento.";
      return;
    }

    feedback.style.color = "gray";
    feedback.textContent = "Salvando...";

    try {
      const res = await fetch("/autorizacoes/tratar", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          autorizacao_id: autorizacaoID,
          mensagem,
          status_id: statusID
        })
      });

      const data = await res.json();

      if (data.status === "ok") {
        feedback.style.color = "green";
        feedback.textContent = "Tratamento salvo com sucesso!";

        setTimeout(async () => {
          fecharModalTratamento();
          if (document.body.classList.contains("modo-tratamento-ativo")) {
            await filtrarNaoTratados();
          }
        }, 800);
      } else {
        feedback.style.color = "red";
        feedback.textContent = "Erro: " + (data.msg || "Falha ao salvar");
      }
    } catch (err) {
      feedback.style.color = "red";
      feedback.textContent = "Erro ao enviar: " + err.message;
    }
  };
});
