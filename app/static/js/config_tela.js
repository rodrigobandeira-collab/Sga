/**
 * Gerenciamento de Telas (Autorização, Autorização SUS, etc.)
 * CRUD: criar, editar, renomear, desativar, excluir
 */
(function () {
    function escapeHtml(s) {
        const div = document.createElement("div");
        div.textContent = s || "";
        return div.innerHTML;
    }

    async function carregar() {
        try {
            const resp = await fetch("/configuracoes/tela");
            const data = await resp.json();
            if (!data.success) throw new Error(data.error || "Erro ao carregar");
            renderizar(data.telas || []);
        } catch (e) {
            console.error("[TELA] Erro:", e);
            document.getElementById("telasLista").innerHTML =
                "<p class='empty-state'>Erro ao carregar telas.</p>";
        }
    }

    function renderizar(telas) {
        const container = document.getElementById("telasLista");
        if (!container) return;
        if (telas.length === 0) {
            container.innerHTML = "<p class='etapas-empty'><i class='fa-solid fa-display'></i> Nenhuma tela cadastrada. Clique em Nova Tela para criar.</p>";
            return;
        }
        container.innerHTML = telas.map(t => {
            const ativo = t.Ativo !== 0 && t.Ativo !== false;
            const inativoClass = ativo ? "" : "menu-etapa-card--inativo";
            const badge = !ativo ? '<span class="menu-etapa-badge-inativo">Desativada</span>' : "";
            return `
                <div class="menu-etapa-card ${inativoClass}" data-id="${t.TelaID}" data-nome="${escapeHtml(t.TelaNome || "")}">
                    <div class="menu-etapa-card-header">
                        <strong>${escapeHtml(t.TelaNome || "")}</strong>
                        ${badge}
                        <span class="menu-etapa-tela">${escapeHtml(t.TelaSlug || "")}</span>
                        <div class="menu-etapa-actions">
                            <button type="button" class="btn-icon edit" onclick="editarTela(${t.TelaID})" title="Editar"><i class="fa-solid fa-pen"></i></button>
                            ${ativo ? '<button type="button" class="btn-icon deactivate" onclick="desativarTela(' + t.TelaID + ')" title="Desativar"><i class="fa-solid fa-eye-slash"></i></button>' : '<button type="button" class="btn-icon edit" onclick="reativarTela(' + t.TelaID + ')" title="Reativar"><i class="fa-solid fa-eye"></i></button>'}
                            <button type="button" class="btn-icon deactivate" onclick="deletarTelaCard(this)" title="Excluir"><i class="fa-solid fa-trash"></i></button>
                        </div>
                    </div>
                </div>
            `;
        }).join("");
    }

    function abrirModalTela(telaId = null) {
        const modal = document.getElementById("modalTela");
        const titulo = document.getElementById("tituloModalTela");
        const idEl = document.getElementById("telaId");
        const nomeEl = document.getElementById("telaNome");
        if (!modal) return;
        idEl.value = telaId || "";
        nomeEl.value = "";
        titulo.innerHTML = telaId ? "<i class='fa-solid fa-pen'></i> Editar Tela" : "<i class='fa-solid fa-plus'></i> Nova Tela";
        if (telaId) {
            fetch("/configuracoes/tela").then(r => r.json()).then(data => {
                const t = (data.telas || []).find(x => x.TelaID === telaId);
                if (t) {
                    nomeEl.value = t.TelaNome || "";
                }
            });
        }
        modal.style.display = "flex";
    }

    function fecharModalTela() {
        const m = document.getElementById("modalTela");
        if (m) m.style.display = "none";
    }

    async function salvarTela() {
        const idEl = document.getElementById("telaId");
        const nomeEl = document.getElementById("telaNome");
        const nome = (nomeEl?.value || "").trim();
        if (!nome) {
            alert("Nome é obrigatório.");
            return;
        }
        const telaId = idEl?.value ? parseInt(idEl.value, 10) : null;
        const url = telaId ? `/configuracoes/tela/${telaId}` : "/configuracoes/tela";
        const method = telaId ? "PUT" : "POST";
        const body = telaId ? { TelaNome: nome } : { TelaNome: nome };
        try {
            const resp = await fetch(url, {
                method,
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(body)
            });
            const data = await resp.json();
            if (!data.success) throw new Error(data.error || "Erro ao salvar");
            fecharModalTela();
            await carregar();
        } catch (err) {
            alert(err.message || "Erro ao salvar tela.");
        }
    }

    function deletarTelaCard(btn) {
        const card = btn.closest(".menu-etapa-card");
        const id = card?.dataset?.id;
        const nome = card?.dataset?.nome || "esta tela";
        if (id) deletarTela(parseInt(id, 10), nome);
    }

    async function desativarTela(telaId) {
        if (!await confirmar("Desativar esta tela? Ela não aparecerá no painel até ser reativada.")) return;
        try {
            const resp = await fetch(`/configuracoes/tela/${telaId}/desativar`, { method: "POST" });
            const data = await resp.json();
            if (!data.success) throw new Error(data.error || "Erro ao desativar");
            await carregar();
        } catch (err) {
            alert(err.message || "Erro ao desativar.");
            await carregar();
        }
    }

    async function reativarTela(telaId) {
        try {
            const resp = await fetch(`/configuracoes/tela/${telaId}/reativar`, { method: "POST" });
            const data = await resp.json();
            if (!data.success) throw new Error(data.error || "Erro ao reativar");
            await carregar();
        } catch (err) {
            alert(err.message || "Erro ao reativar.");
            await carregar();
        }
    }

    async function deletarTela(telaId, nome) {
        if (!await confirmar(`Excluir a tela "${nome}"? Só é possível se não houver menus vinculados.`)) return;
        try {
            const resp = await fetch(`/configuracoes/tela/${telaId}`, { method: "DELETE" });
            const data = await resp.json();
            if (!data.success) throw new Error(data.error || "Erro ao excluir");
            await carregar();
        } catch (err) {
            alert(err.message || "Erro ao excluir.");
            await carregar();
        }
    }

    document.addEventListener("DOMContentLoaded", () => {
        const aba = document.getElementById("tab-telas");
        if (aba) aba.addEventListener("click", carregar);
    });

    window.abrirModalTela = abrirModalTela;
    window.fecharModalTela = fecharModalTela;
    window.fecharTela = fecharModalTela;
    window.editarTela = (id) => abrirModalTela(id);
    window.deletarTelaCard = deletarTelaCard;
    window.desativarTela = desativarTela;
    window.reativarTela = reativarTela;
    window.salvarTela = salvarTela;
})();
