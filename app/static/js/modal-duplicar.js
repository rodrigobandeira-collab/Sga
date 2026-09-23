// ======================================================
// 🔹 Eventos de filtro e busca
// ======================================================
document.addEventListener("DOMContentLoaded", () => {
    const buscaInput = document.getElementById("buscaInput");
    if (buscaInput) buscaInput.addEventListener("input", aplicarFiltros);

    document.querySelectorAll("#empresaDropdown input, #medicoDropdown input, #marcaDropdown input")
        .forEach(chk => chk.addEventListener("change", aplicarFiltros));

    if (typeof atualizarContadores === "function") atualizarContadores(); // só chama se existir
});

let solicitacaoSelecionada = null;

// ======================================================
// 🔹 Abrir modal de duplicação
// ======================================================
function abrirModalDuplicar(solicitacaoId) {
    solicitacaoSelecionada = solicitacaoId;
    const modal = document.getElementById("modalDuplicar");
    
    // **Ajuste para garantir que o modal feche corretamente na primeira vez**
    if (modal) {
        modal.style.display = "flex"; // Usa 'flex' para centralizar (como ajustado no CSS)
    }
}

// ======================================================
// 🔹 Fechar modal
// ======================================================
function fecharModalDuplicar() {
    const modal = document.getElementById("modalDuplicar");
    if (modal) modal.style.display = "none";
    solicitacaoSelecionada = null;
}

// ======================================================
// 🔹 Função utilitária de toast (mantida)
// ======================================================
function showToast(mensagem, tipo = "success", duracao = 4000) {
    // Remove toasts anteriores
    document.querySelectorAll(".toast").forEach(t => t.remove());

    const toast = document.createElement("div");
    toast.className = `toast ${tipo}`;
    toast.textContent = mensagem;
    document.body.appendChild(toast);

    setTimeout(() => toast.classList.add("show"), 100);
    setTimeout(() => {
        toast.classList.remove("show");
        setTimeout(() => toast.remove(), 400);
    }, duracao);
}

// ======================================================
// 🔹 Confirmar duplicação (envia para o backend Flask)
// ======================================================
async function confirmarDuplicacao() {
    const qtdInput = document.getElementById("qtdDuplicar");
    const lateralidadeInput = document.getElementById("lateralidadeUnica"); // 👈 NOVO CAMPO
    
    // 1. Coletar valores
    const qtd = parseInt(qtdInput?.value || "1");
    const lateralidade = lateralidadeInput?.value; // Captura "OD" ou "OE"
    
    // 2. Validações
    if (!solicitacaoSelecionada) {
        showToast("Nenhuma solicitação selecionada.", "error");
        return;
    }

    if (isNaN(qtd) || qtd < 1) {
        showToast("Informe uma quantidade válida para duplicação.", "error");
        return;
    }
    
    if (!lateralidade) {
        showToast("Selecione a Lateralidade (OD ou OE).", "error");
        return;
    }
    
    const btn = document.getElementById("btnDuplicarConfirmar");

    try {
        // 🔹 Mostra loading temporário no botão
        if (btn) {
            btn.disabled = true;
            btn.textContent = "Duplicando...";
        }

        // 🔹 DADOS A SEREM ENVIADOS
        const dadosDuplicacao = { 
            quantidade: qtd, 
            lateralidade_unica: lateralidade // 👈 NOVO DADO ENVIADO
        };

        // 🔹 Chamada para rota correta Flask
        const resp = await fetch(`/duplicar/${solicitacaoSelecionada}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(dadosDuplicacao) // 👈 ENVIA OS DADOS COMPLETOS
        });

        if (!resp.ok) {
            const errorData = await resp.json().catch(() => ({}));
            const errorMessage = errorData.error || `Erro ao duplicar (HTTP ${resp.status})`;
            
            console.error("Erro HTTP:", resp.status, errorMessage);
            showToast(errorMessage, "error");
            return;
        }

        let result = await resp.json();

        if (result.status === "ok") {
            showToast(result.message, "success");
            fecharModalDuplicar();
            // Recarrega a página após a confirmação para mostrar os novos registros
            setTimeout(() => location.reload(), 1500); 
        } else {
            showToast(result.error || "Erro ao duplicar registro.", "error");
        }

    } catch (e) {
        console.error("❌ Erro geral na duplicação:", e);
        showToast("Erro ao enviar solicitação de duplicação.", "error");
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.textContent = "Confirmar";
        }
    }
}