// ================================================
// 🔹 BOTÃO "ENVIAR PARA"
// ================================================
document.addEventListener("click", function (e) {

    if (!e.target.classList.contains("btn-status")) return;

    const autID = e.target.dataset.autorizacao;
    const solID = e.target.dataset.solicitacao;
    const stID  = e.target.dataset.status;

    if (typeof abrirModalStatus !== "function") {
        console.error("❌ Função abrirModalStatus não encontrada!");
        return;
    }

    abrirModalStatus(autID, solID, stID);
});


// ================================================
// 🔹 BOTÃO "ANEXOS" (versão da pesquisa)
// ================================================
window.abrirModalAnexosPesquisa = function (solID, pacID) {

    if (typeof abrirModalAnexos !== "function") {
        console.error("❌ abrirModalAnexos não encontrada!");
        return;
    }

    abrirModalAnexos(solID, pacID);
};
