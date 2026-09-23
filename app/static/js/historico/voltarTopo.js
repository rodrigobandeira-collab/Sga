export function initVoltarTopo() {
    const btnTopo = document.getElementById("btnTopo");
    if (!btnTopo) return;

    window.addEventListener("scroll", () => {
        btnTopo.style.display = document.documentElement.scrollTop > 400 ? "flex" : "none";
    });
    btnTopo.addEventListener("click", () => {
        window.scrollTo({ top: 0, behavior: "smooth" });
    });
}
