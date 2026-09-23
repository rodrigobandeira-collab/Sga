// anexos.js
export function initAnexos() {
    document.querySelectorAll(".btn-anexar").forEach(btn => {
        btn.addEventListener("click", () => {
            abrirModalAnexar(
                btn.dataset.autorizacao,
                btn.dataset.getUrl,
                btn.dataset.postUrl
            );
        });
    });
}
