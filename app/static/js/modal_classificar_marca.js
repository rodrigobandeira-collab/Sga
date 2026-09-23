/**
 * Modal Classificar Marca - Classifica solicitação para OFTA, VC, SEOP, IRIS ou CEOP
 */
let _classificarSolicitacaoId = null;

function abrirModalClassificarMarca(solicitacaoId, pacienteNome) {
    _classificarSolicitacaoId = solicitacaoId;
    const modal = document.getElementById("modalClassificarMarca");
    const infoEl = document.getElementById("classificarPacienteInfo");
    if (modal) {
        infoEl.textContent = pacienteNome ? `Solicitação ${solicitacaoId} — ${pacienteNome}` : `Solicitação ${solicitacaoId}`;
        modal.style.display = "flex";
    }
}

function fecharModalClassificarMarca() {
    const modal = document.getElementById("modalClassificarMarca");
    if (modal) modal.style.display = "none";
    _classificarSolicitacaoId = null;
}

async function selecionarMarca(marca) {
    if (!_classificarSolicitacaoId) return;
    if (!await confirmar(`Confirmar classificação da solicitação como ${marca}?`)) return;

    try {
        const resp = await fetch("/classificar_marca", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ SolicitacaoID: _classificarSolicitacaoId, Marca: marca })
        });
        const data = await resp.json();

        if (data.sucesso) {
            fecharModalClassificarMarca();
            if (typeof carregar === "function") carregar();
            if (typeof carregarSolicitacoes === "function") carregarSolicitacoes();
            window.location.reload();
        } else {
            alert(data.mensagem || "Erro ao classificar solicitação.");
        }
    } catch (err) {
        console.error(err);
        alert("Erro ao classificar solicitação.");
    }
}

window.abrirModalClassificarMarca = abrirModalClassificarMarca;
window.fecharModalClassificarMarca = fecharModalClassificarMarca;
window.selecionarMarca = selecionarMarca;

document.addEventListener("DOMContentLoaded", () => {
    const modal = document.getElementById("modalClassificarMarca");
    if (modal) modal.addEventListener("click", (e) => { if (e.target === modal) fecharModalClassificarMarca(); });
});
