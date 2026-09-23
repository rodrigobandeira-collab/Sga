// desfazer.js
export function initDesfazer() {
    const perfilUsuario = window.perfilUsuario || 0;
    const LIMITE_HORAS = 2;

    let solicitacaoSelecionada = null;

    document.addEventListener("click", (e) => {
        if (!e.target.classList.contains("btn-desfazer")) return;

        solicitacaoSelecionada = e.target.dataset.solicitacao;
        if (![1, 2].includes(perfilUsuario)) {
            alert("Ação não permitida para o usuário.");
            return;
        }

        const duracaoHoras = (parseInt(e.target.dataset.duracao || "0") / 3600);
        if (duracaoHoras > LIMITE_HORAS) {
            alert(`⏱️ Alterações permitidas até ${LIMITE_HORAS}h.`);
            return;
        }

        document.getElementById("modalDesfazer").style.display = "flex";
    });

    document.getElementById("cancelarDesfazer")?.addEventListener("click", () => {
        document.getElementById("modalDesfazer").style.display = "none";
    });
}
