// =========================================================
// 🔹 Abrir Modal Vincular Cirurgia
// =========================================================
window.abrirModalVincular = function (solicitacaoID) {

    console.log("🔗 Abrindo modal vincular cirurgia:", solicitacaoID);

    const modalEl = document.getElementById("modalVincularCirurgia");
    const inputSol = document.getElementById("modalSolicitacaoID");

    if (!modalEl) {
        console.error("❌ modalVincularCirurgia NÃO encontrado no DOM!");
        return;
    }
    if (!inputSol) {
        console.error("❌ modalSolicitacaoID NÃO encontrado!");
        return;
    }

    inputSol.value = solicitacaoID;

    const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
    modal.show();
};


// =========================================================
// 🔹 AJAX com fallback seguro (SEM ERRO INESPERADO)
// =========================================================
document.addEventListener("DOMContentLoaded", () => {

    const form = document.querySelector("#modalVincularCirurgia form");
    const modalEl = document.getElementById("modalVincularCirurgia");

    if (!form || !modalEl) {
        console.error("❌ Modal ou formulário não encontrado.");
        return;
    }

    const modal = bootstrap.Modal.getOrCreateInstance(modalEl);

    form.addEventListener("submit", async (e) => {
        e.preventDefault();

        console.log("📨 Enviando vínculo via AJAX...");

        const formData = new FormData(form);

        try {
            const res = await fetch("/vincular_cirurgia", {
                method: "POST",
                headers: {
                    "X-Requested-With": "XMLHttpRequest"
                },
                body: formData
            });

            console.log("📬 Resposta recebida (RAW Response):", res);

            // Primeiro texto cru
            const raw = await res.text();
            console.log("📌 RAW RESPONSE TEXT:", raw);

            let data = null;

            // Tentativa de converter para JSON
            try {
                data = JSON.parse(raw);
            } catch (err) {
                console.warn("⚠ Não é JSON. Provavelmente veio HTML.");
                console.error("⚠ Erro no JSON.parse:", err);

                alert("❌ O servidor retornou uma resposta inesperada (não-JSON). Veja o console.");
                return;
            }

            console.log("📦 JSON interpretado:", data);

            if (!data.success) {
                alert(data.msg || "Erro ao vincular.");
                return;
            }

            alert(data.msg);

            modal.hide();

            // Mover card
            const solicitacaoID = formData.get("SolicitacaoID");
            console.log("🔄 Movendo card:", solicitacaoID);

            moverCardParaStatus14(solicitacaoID);

        } catch (err) {
            console.error("❌ ERRO GERAL NO AJAX:", err);
            alert("❌ Erro inesperado ao vincular cirurgia.");
        }

    });

});
