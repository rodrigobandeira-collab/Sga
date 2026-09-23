// ==========================================================
// 🔍 Abrir modal de busca
// ==========================================================
function abrirModalBuscar() {
    const modal = new bootstrap.Modal(document.getElementById("modalBuscarSolicitacao"));
    modal.show();
}

// ==========================================================
// 🔎 Buscar solicitações / pacientes / prontuários
// ==========================================================
async function buscarSolicitacao() {

    const termo = document.getElementById("buscarTermo").value.trim();
    const area = document.getElementById("resultadoBusca");

    if (!termo) {
        area.innerHTML = `<p class="text-danger">Digite algo para buscar.</p>`;
        return;
    }

    area.innerHTML = "<p>🔄 Buscando paciente/solicitação...</p>";

    // 🔎 Chama a página de pesquisa e obtém o HTML retornado
    let resposta;
    try {
        resposta = await fetch(`/pesquisa_solicitacao?q=${encodeURIComponent(termo)}`);
    } catch (e) {
        console.error("❌ ERRO DE COMUNICAÇÃO:", e);
        area.innerHTML = `<p class="text-danger">Erro ao consultar o servidor.</p>`;
        return;
    }

    const html = await resposta.text();

    // 🧩 Cria DOM virtual pra extrair os cards
    const parser = new DOMParser();
    const doc = parser.parseFromString(html, "text/html");

    // 🎯 Seleciona SOMENTE os cards renderizados
    const cards = [...doc.querySelectorAll(".card")];

    if (!cards || cards.length === 0) {
        area.innerHTML = `<p class="text-danger">Nenhum resultado encontrado.</p>`;
        return;
    }

    // LIMPA ÁREA
    area.innerHTML = "";

    // ==========================================================
    // 🔧 Processa cada card individualmente
    // ==========================================================
    cards.forEach(card => {

        // REMOVE botões que NUNCA devem aparecer no modal
        const botoesRemover = card.querySelectorAll(`
            .btn-auditoria,
            .btn-editar-icon,
            .btn-comentar,
            .btn-desfazer,
            .btn-pendencia,
            .btn-lembrete,
            .btn.btn-sm.btn-primary
        `);

        botoesRemover.forEach(btn => btn.remove());

        // ATIVA "Enviar para"
        const btnStatus = card.querySelector(".btn-status");
        if (btnStatus) {
            btnStatus.style.display = "inline-flex";
            btnStatus.disabled = false;
            btnStatus.classList.remove("disabled");
        }

        // ATIVA "Anexos"
        const btnAnexos = card.querySelector(".btn-anexos");
        if (btnAnexos) btnAnexos.style.display = "inline-flex";

        // Ajustes visuais para o modal
        card.style.width = "320px";
        card.style.margin = "10px";
        card.style.flex = "0 0 auto";

        // Adiciona ao modal
        area.appendChild(card);
    });

    console.log(`✔ ${cards.length} resultado(s) encontrado(s).`);
}
