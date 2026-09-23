// ===========================================================
// 🔹 util.js — Funções auxiliares: loading e tooltips
// ===========================================================

export function initLoadingOverlay() {
    document.body.classList.add("loading");

    window.addEventListener("DOMContentLoaded", () => {
        const overlay = document.getElementById("loadingOverlay");
        const container = document.querySelector(".container-principal");
        const cardsContainer = document.querySelector(".cards-container");

        if (!overlay || !container || !cardsContainer) return;

        const observer = new MutationObserver(() => {
            const cards = cardsContainer.querySelectorAll(".card");
            if (cards.length > 0) {
                requestAnimationFrame(() => {
                    setTimeout(() => {
                        overlay.classList.add("hidden");
                        document.body.classList.remove("loading");
                        container.style.opacity = 1;
                        observer.disconnect();
                    }, 400);
                });
            }
        });

        observer.observe(cardsContainer, { childList: true, subtree: true });

        // Se já houver cards carregados
        if (cardsContainer.querySelectorAll(".card").length > 0) {
            setTimeout(() => {
                overlay.classList.add("hidden");
                overlay.style.pointerEvents = "none";
                document.body.classList.remove("loading");
                container.style.opacity = 1;
                container.style.pointerEvents = "auto";
                observer.disconnect();
            }, 800);
        }
    });
}
