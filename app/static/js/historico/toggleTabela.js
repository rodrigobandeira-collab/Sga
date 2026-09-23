export function initToggleTabela() {
    const toggleBtn = document.getElementById("toggle-tabela");
    const tabelaContainer = document.getElementById("tabela-container");
    if (!toggleBtn || !tabelaContainer) return;

    tabelaContainer.style.display = "block";
    toggleBtn.textContent = "🔽 Ocultar Etapas";

    toggleBtn.addEventListener("click", () => {
        const visivel = tabelaContainer.style.display === "block";
        tabelaContainer.style.display = visivel ? "none" : "block";
        toggleBtn.textContent = visivel ? "📋 Ver Etapas" : "🔽 Ocultar Etapas";
    });
}
