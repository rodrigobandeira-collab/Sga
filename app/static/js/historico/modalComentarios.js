// ===========================================================
// 💬 Abrir modal de comentários (rota /historico_comentarios/<id>)
// ===========================================================
export function abrirComentarios(id) {
    const modal = document.querySelector("#modal");
    const div = document.querySelector("#comentarios-list");

    if (!modal || !div) {
        console.warn("⚠️ Elementos do modal de comentários não encontrados.");
        return;
    }

    // Remove possíveis resquícios de outros modais
    div.innerHTML = "<p>⏳ Carregando comentários...</p>";
    modal.style.display = "flex";

    // 🔹 Força a rota exata do módulo histórico
    fetch(`/historico_comentarios/${id}`, { cache: "no-store" })
        .then(r => {
            if (!r.ok) throw new Error(`Erro HTTP ${r.status}`);
            return r.text();
        })
        .then(html => {
            const conteudo = html.trim();

            // Se o backend retornar vazio ou for outro conteúdo inesperado
            if (!conteudo || conteudo.startsWith("<!DOCTYPE")) {
                div.innerHTML = "<p><i>Sem comentários para esta etapa.</i></p>";
                return;
            }

            div.innerHTML = conteudo;
        })
        .catch(err => {
            console.error("❌ Erro ao carregar comentários:", err);
            div.innerHTML = "<p style='color:red'><b>Erro ao carregar comentários.</b></p>";
        });
}

// ===========================================================
// 🔹 Fechar modal
// ===========================================================
export function fecharModal() {
    const modal = document.querySelector("#modal");
    const div = document.querySelector("#comentarios-list");
    if (modal) modal.style.display = "none";
    if (div) div.innerHTML = ""; // 🔹 Limpa o conteúdo ao fechar
}

// ===========================================================
// 🔹 Inicializar eventos do modal (histórico)
// ===========================================================
export function initModalComentarios() {
    const modal = document.querySelector("#modal");
    const fecharBtns = document.querySelectorAll(".fechar-modal, #modal");

    // 🟢 Botões "Ver 💬" (garante escopo local)
    document.querySelectorAll(".btn-ver-comentarios").forEach(btn => {
        btn.addEventListener("click", () => abrirComentarios(btn.dataset.id));
    });

    // 🔹 Fechar modal ao clicar fora ou no botão "Fechar"
    fecharBtns.forEach(el => {
        el.addEventListener("click", e => {
            if (e.target === el || el.classList.contains("fechar-modal")) fecharModal();
        });
    });

    // 🔹 Fecha com tecla ESC
    document.addEventListener("keydown", e => {
        if (e.key === "Escape" && modal?.style.display === "flex") fecharModal();
    });
}
