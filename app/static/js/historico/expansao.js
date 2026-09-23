export function initExpansao() {
    document.querySelectorAll(".ver-mais").forEach(btn => {
        btn.addEventListener("click", () => {
            const list = btn.previousElementSibling;
            if (!list) return;
            const expandido = list.classList.toggle("expandido");
            btn.textContent = expandido ? "⬆️ Ver menos" : "⬇️ Ver mais";
        });
    });
}
