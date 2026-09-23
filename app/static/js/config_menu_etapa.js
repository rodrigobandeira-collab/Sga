/**
 * Menus de Etapa - Configuração dos menus de autorização (Autorização, Autorização SUS, etc.)
 * Cada menu tem: nome, tela, etapas (status) e perfis com acesso.
 */
(function () {
    let menusData = { menus: [], todos_status: [], todos_perfis: [], todos_telas: [] };

    function escapeHtml(s) {
        const div = document.createElement("div");
        div.textContent = s || "";
        return div.innerHTML;
    }

    async function carregar() {
        try {
            const resp = await fetch("/configuracoes/menu_etapa");
            const data = await resp.json();
            if (!data.success) throw new Error(data.error || "Erro ao carregar");
            menusData = {
                menus: data.menus || [],
                todos_status: data.todos_status || [],
                todos_perfis: data.todos_perfis || [],
                todos_telas: data.todos_telas || []
            };
            renderizar();
        } catch (e) {
            console.error("[MENU_ETAPA] Erro:", e);
            document.getElementById("menuEtapaLista").innerHTML =
                "<p class='empty-state'>Erro ao carregar menus.</p>";
        }
    }

    function renderizar() {
        const container = document.getElementById("menuEtapaLista");
        if (!container) return;
        if (menusData.menus.length === 0) {
            container.innerHTML = "<p class='etapas-empty'><i class='fa-solid fa-layer-group'></i> Nenhum menu cadastrado. Clique em Novo Menu para criar.</p>";
            return;
        }
        container.innerHTML = menusData.menus.map(m => {
            const etapasStr = (m.etapas || []).map(e => e.StatusNome).join(", ") || "-";
            const perfisStr = (m.perfis || []).map(p => p.PerfilNome).join(", ") || "Nenhum";
            const ativo = m.Ativo !== 0 && m.Ativo !== false;
            const inativoClass = ativo ? "" : "menu-etapa-card--inativo";
            const desativarBtn = ativo
                ? `<button type="button" class="btn-icon deactivate" onclick="desativarMenuEtapa(${m.MenuID})" title="Desativar (não aparecerá para ninguém)"><i class="fa-solid fa-eye-slash"></i></button>`
                : `<button type="button" class="btn-icon edit" onclick="reativarMenuEtapa(${m.MenuID})" title="Reativar"><i class="fa-solid fa-eye"></i></button>`;
            return `
                <div class="menu-etapa-card ${inativoClass}" data-id="${m.MenuID}" data-nome="${escapeHtml(m.MenuNome || "")}">
                    <div class="menu-etapa-card-header">
                        <strong>${escapeHtml(m.MenuNome || "")}</strong>
                        ${!ativo ? '<span class="menu-etapa-badge-inativo">Desativado</span>' : ""}
                        <span class="menu-etapa-tela">${escapeHtml(m.Tela || "")}</span>
                        <div class="menu-etapa-actions">
                            <button type="button" class="btn-icon edit" onclick="editarMenuEtapa(${m.MenuID})" title="Editar"><i class="fa-solid fa-pen"></i></button>
                            ${desativarBtn}
                            <button type="button" class="btn-icon deactivate" onclick="deletarMenuEtapaCard(this)" title="Excluir definitivamente"><i class="fa-solid fa-trash"></i></button>
                        </div>
                    </div>
                    <div class="menu-etapa-card-body">
                        <div><i class="fa-solid fa-list-ol"></i> <strong>Etapas:</strong> ${etapasStr || "-"}</div>
                        <div><i class="fa-solid fa-user-tag"></i> <strong>Perfis:</strong> ${perfisStr || "-"}</div>
                    </div>
                </div>
            `;
        }).join("");
    }

    function abrirModalMenuEtapa(menuId = null) {
        const modal = document.getElementById("modalMenuEtapa");
        const titulo = document.getElementById("tituloModalMenuEtapa");
        const idEl = document.getElementById("menuEtapaId");
        const nomeEl = document.getElementById("menuEtapaNome");
        const telaEl = document.getElementById("menuEtapaTela");
        const listaStatus = document.getElementById("menuEtapaListaStatus");
        const addSelect = document.getElementById("menuEtapaAddStatus");
        const perfisDiv = document.getElementById("menuEtapaPerfis");
        if (!modal) return;
        idEl.value = menuId || "";
        nomeEl.value = "";
        telaEl.value = "";
        telaEl.required = !menuId;
        const telas = menusData.todos_telas || [];
        telaEl.innerHTML = '<option value="">Selecione a tela...</option>' + telas.map(t => `<option value="${(t.TelaSlug || "").replace(/"/g, "&quot;")}">${escapeHtml(t.TelaNome || "")}</option>`).join("");
        titulo.innerHTML = menuId ? "<i class='fa-solid fa-pen'></i> Editar Menu" : "<i class='fa-solid fa-plus'></i> Novo Menu";
        listaStatus.innerHTML = "";
        perfisDiv.innerHTML = menusData.todos_perfis.map(p =>
            `<label class="checkbox-item"><input type="checkbox" name="menuEtapaPerfil" value="${p.PerfilID}"> ${escapeHtml(p.PerfilNome || "")}</label>`
        ).join("");
        if (menuId) {
            const m = menusData.menus.find(x => x.MenuID === menuId);
            if (m) {
                nomeEl.value = m.MenuNome || "";
                telaEl.value = m.Tela || "";
                (m.etapas || []).forEach(e => {
                    const div = document.createElement("div");
                    div.className = "menu-etapa-status-item";
                    div.dataset.statusId = e.StatusID;
                    div.innerHTML = `<span>${escapeHtml(e.StatusNome)}</span> <button type="button" class="btn-excluir-etapa" onclick="menuEtapaRemoverStatus(this)"><i class="fa-solid fa-times"></i></button>`;
                    listaStatus.appendChild(div);
                });
                (m.perfis || []).forEach(perf => {
                    const cb = perfisDiv.querySelector(`input[value="${perf.PerfilID}"]`);
                    if (cb) cb.checked = true;
                });
            }
        }
        atualizarAddSelectStatus();
        modal.style.display = "flex";
        if (!menuId) telaEl?.focus();
    }

    function fecharModalMenuEtapa() {
        const m = document.getElementById("modalMenuEtapa");
        if (m) m.style.display = "none";
    }

    function atualizarAddSelectStatus() {
        const lista = document.getElementById("menuEtapaListaStatus");
        const addSelect = document.getElementById("menuEtapaAddStatus");
        if (!lista || !addSelect) return;
        const idsAtuais = [...lista.querySelectorAll(".menu-etapa-status-item")].map(el => el.dataset.statusId);
        const opcoes = menusData.todos_status
            .filter(s => !idsAtuais.includes(String(s.StatusID)))
            .map(s => `<option value="${s.StatusID}">${escapeHtml(s.StatusNome)}</option>`);
        addSelect.innerHTML = opcoes.length ? '<option value="">Adicionar etapa...</option>' + opcoes.join("") : '<option value="">Todos incluídos</option>';
    }

    function menuEtapaAdicionarStatus() {
        const addSelect = document.getElementById("menuEtapaAddStatus");
        const lista = document.getElementById("menuEtapaListaStatus");
        const v = addSelect?.value;
        if (!v || !lista) return;
        const s = menusData.todos_status.find(x => String(x.StatusID) === String(v));
        if (!s) return;
        const div = document.createElement("div");
        div.className = "menu-etapa-status-item";
        div.dataset.statusId = s.StatusID;
        div.innerHTML = `<span>${escapeHtml(s.StatusNome)}</span> <button type="button" class="btn-excluir-etapa" onclick="menuEtapaRemoverStatus(this)"><i class="fa-solid fa-times"></i></button>`;
        lista.appendChild(div);
        addSelect.remove(addSelect.selectedIndex);
        if (addSelect.options.length <= 1) addSelect.innerHTML = '<option value="">Todos incluídos</option>';
    }

    function menuEtapaRemoverStatus(btn) {
        btn.closest(".menu-etapa-status-item")?.remove();
        atualizarAddSelectStatus();
    }

    async function salvarMenuEtapa() {
        const idEl = document.getElementById("menuEtapaId");
        const nomeEl = document.getElementById("menuEtapaNome");
        const telaEl = document.getElementById("menuEtapaTela");
        const listaStatus = document.getElementById("menuEtapaListaStatus");
        const perfisDiv = document.getElementById("menuEtapaPerfis");
        const menuId = idEl?.value ? parseInt(idEl.value, 10) : null;
        const nome = (nomeEl?.value || "").trim();
        const tela = (telaEl?.value || "").trim() || null;
        if (!menuId && !tela) {
            alert("Selecione a tela para o novo menu.");
            telaEl?.focus();
            return;
        }
        if (!nome) {
            alert("Nome do menu é obrigatório.");
            return;
        }
        const etapas = [...(listaStatus?.querySelectorAll(".menu-etapa-status-item") || [])].map((el, i) => ({
            StatusID: parseInt(el.dataset.statusId, 10),
            Ordem: i + 1
        }));
        const perfis = [...(perfisDiv?.querySelectorAll("input:checked") || [])].map(cb => parseInt(cb.value, 10));
        const url = menuId ? `/configuracoes/menu_etapa/${menuId}` : "/configuracoes/menu_etapa";
        const method = menuId ? "PUT" : "POST";
        const body = menuId
            ? { MenuNome: nome, Tela: tela, etapas, perfis }
            : { MenuNome: nome, Tela: tela, etapas, perfis };
        try {
            const resp = await fetch(url, {
                method,
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(body)
            });
            const data = await resp.json();
            if (!data.success) throw new Error(data.error || "Erro ao salvar");
            fecharModalMenuEtapa();
            await carregar();
        } catch (err) {
            alert(err.message || "Erro ao salvar menu.");
        }
    }

    function deletarMenuEtapaCard(btn) {
        const card = btn.closest(".menu-etapa-card");
        const menuId = card?.dataset?.id;
        const nome = card?.dataset?.nome || "este menu";
        if (menuId) deletarMenuEtapa(parseInt(menuId, 10), nome);
    }

    async function desativarMenuEtapa(menuId) {
        if (!await confirmar("Desativar este menu? Ele não aparecerá para nenhum perfil até ser reativado.")) return;
        try {
            const resp = await fetch(`/configuracoes/menu_etapa/${menuId}/desativar`, { method: "POST" });
            const data = await resp.json();
            if (!data.success) throw new Error(data.error || "Erro ao desativar");
            await carregar();
        } catch (err) {
            alert(err.message || "Erro ao desativar menu.");
            await carregar();
        }
    }

    async function reativarMenuEtapa(menuId) {
        try {
            const resp = await fetch(`/configuracoes/menu_etapa/${menuId}/reativar`, { method: "POST" });
            const data = await resp.json();
            if (!data.success) throw new Error(data.error || "Erro ao reativar");
            await carregar();
        } catch (err) {
            alert(err.message || "Erro ao reativar menu.");
            await carregar();
        }
    }

    async function deletarMenuEtapa(menuId, nome) {
        if (!await confirmar(`Excluir o menu "${nome}"? Esta ação não pode ser desfeita.`)) return;
        try {
            const resp = await fetch(`/configuracoes/menu_etapa/${menuId}`, { method: "DELETE" });
            const data = await resp.json();
            if (!data.success) throw new Error(data.error || "Erro ao excluir");
            await carregar();
        } catch (err) {
            alert(err.message || "Erro ao excluir menu.");
        }
    }

    document.addEventListener("DOMContentLoaded", () => {
        const aba = document.getElementById("tab-menu-etapa");
        if (aba) aba.addEventListener("click", carregar);
    });

    window.abrirModalMenuEtapa = abrirModalMenuEtapa;
    window.fecharModalMenuEtapa = fecharModalMenuEtapa;
    window.fecharMenuEtapa = fecharModalMenuEtapa;
    window.editarMenuEtapa = (id) => abrirModalMenuEtapa(id);
    window.deletarMenuEtapaCard = deletarMenuEtapaCard;
    window.desativarMenuEtapa = desativarMenuEtapa;
    window.reativarMenuEtapa = reativarMenuEtapa;
    window.menuEtapaAdicionarStatus = menuEtapaAdicionarStatus;
    window.menuEtapaRemoverStatus = menuEtapaRemoverStatus;
})();
