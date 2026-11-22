/**
 * Configuração do Fluxo de Status
 * Cada status é um card clicável: ao expandir mostra para onde pode mover, com excluir e incluir
 */
(function () {
    let statusList = [];
    let transicoes = {};
    let expandidoId = null;
    // Cirurgias e Exames têm fluxos próprios. O modo escolhido aqui vale para
    // tudo nesta aba: o que se lista, o que se inclui e o que se exclui.
    let modo = "cirurgia";

    async function carregar() {
        try {
            const resp = await fetch("/configuracoes/fluxo_status?modo=" + encodeURIComponent(modo));
            const data = await resp.json();
            if (!data.success) throw new Error(data.error || "Erro ao carregar");
            statusList = data.status || [];
            transicoes = data.transicoes || {};
            renderizar();
        } catch (e) {
            console.error("[FLUXO_STATUS] Erro:", e);
            document.getElementById("fluxoStatusCards").innerHTML = "<p class='empty-state'>Erro ao carregar. " + (e.message || "") + "</p>";
        }
    }

    function getNomeStatus(id) {
        const s = statusList.find(x => String(x.StatusID) === String(id));
        return s ? (s.StatusNome || "") : "Status " + id;
    }

    function toggleExpandir(statusId) {
        expandidoId = expandidoId === statusId ? null : statusId;
        renderizar();
    }

    function renderizar() {
        const container = document.getElementById("fluxoStatusCards");
        if (!container) return;

        if (statusList.length === 0) {
            container.innerHTML = "<p class='empty-state' style='color: var(--text-light); padding: 24px;'>Nenhum status cadastrado. Clique em Novo Status para começar.</p>";
            return;
        }

        container.innerHTML = statusList.map(s => {
            const id = s.StatusID;
            const nome = s.StatusNome || "Status " + id;
            const destinos = transicoes[id] || [];
            const aberto = expandidoId === id;

            const destinosHtml = destinos.length === 0
                ? "<p class='fluxo-sem-destinos'>Nenhum destino. Clique em <strong>Incluir</strong> para adicionar.</p>"
                : destinos.map(d => {
                    const nomeDest = getNomeStatus(d);
                    return `
                        <span class="fluxo-destino-tag">
                            ${escapeHtml(nomeDest)}
                            <button type="button" class="btn-excluir-destino" onclick="event.stopPropagation(); removerTransicao(${id}, ${d})" title="Excluir esta opção">
                                <i class="fa-solid fa-times"></i>
                            </button>
                        </span>
                    `;
                }).join("");

            return `
                <div class="fluxo-card ${aberto ? 'expandido' : ''}" data-id="${id}">
                    <div class="fluxo-card-header" onclick="toggleExpandirFluxo(${id})">
                        <span class="fluxo-card-nome">${escapeHtml(nome)}</span>
                        <span class="fluxo-card-id">ID ${id}</span>
                        <button type="button" class="fluxo-btn-editar" onclick="event.stopPropagation(); abrirModalStatusEditar(${id})" title="Editar status"><i class="fa-solid fa-pen"></i></button>
                        <span class="fluxo-card-seta"><i class="fa-solid fa-chevron-${aberto ? 'up' : 'down'}"></i></span>
                    </div>
                    <div class="fluxo-card-body" style="display: ${aberto ? 'block' : 'none'}">
                        <p class="fluxo-label">Pode ir para:</p>
                        <div class="fluxo-destinos">
                            ${destinosHtml}
                            <button type="button" class="btn-incluir-destino" onclick="event.stopPropagation(); abrirIncluirDestino(${id})" title="Incluir novo destino">
                                <i class="fa-solid fa-plus"></i> Incluir
                            </button>
                        </div>
                    </div>
                </div>
            `;
        }).join("");
    }

    function escapeHtml(s) {
        const div = document.createElement("div");
        div.textContent = s;
        return div.innerHTML;
    }

    window.toggleExpandirFluxo = function(id) {
        expandidoId = expandidoId === id ? null : id;
        renderizar();
    };

    function abrirModalStatus() {
        const modal = document.getElementById("modalStatus");
        const statusIdEl = document.getElementById("statusId");
        const statusNome = document.getElementById("statusNome");
        const statusCategoria = document.getElementById("statusCategoria");
        const titulo = document.getElementById("tituloModalStatus");
        if (!modal) return;
        statusIdEl.value = "";
        statusNome.value = "";
        statusCategoria.value = "";
        titulo.innerHTML = "<i class='fa-solid fa-flag'></i> Novo Status";
        modal.style.display = "flex";
    }

    function fecharModalStatus() {
        const modal = document.getElementById("modalStatus");
        if (modal) modal.style.display = "none";
    }

    function abrirModalStatusEditar(id) {
        const s = statusList.find(x => String(x.StatusID) === String(id));
        if (!s) return;
        const modal = document.getElementById("modalStatus");
        const statusIdEl = document.getElementById("statusId");
        const statusIdNovo = document.getElementById("statusIdNovo");
        const statusNome = document.getElementById("statusNome");
        const statusCategoria = document.getElementById("statusCategoria");
        const titulo = document.getElementById("tituloModalStatus");
        if (!modal) return;
        statusIdEl.value = s.StatusID;
        statusIdNovo.value = s.StatusID;
        statusIdNovo.disabled = true;
        statusNome.value = s.StatusNome || "";
        statusCategoria.value = s.StatusCategoria || "";
        titulo.innerHTML = "<i class='fa-solid fa-pen'></i> Editar Status";
        modal.style.display = "flex";
    }

    async function salvarStatus(e) {
        e.preventDefault();
        const statusIdEl = document.getElementById("statusId");
        const statusNome = document.getElementById("statusNome");
        const statusCategoria = document.getElementById("statusCategoria");
        const id = statusIdEl.value ? parseInt(statusIdEl.value, 10) : null;
        const nome = (statusNome.value || "").trim();
        const categoria = (statusCategoria.value || "").trim() || null;
        if (!nome) return;
        const url = id ? `/configuracoes/status/${id}` : "/configuracoes/status";
        const method = id ? "PUT" : "POST";
        const body = id ? { StatusNome: nome, StatusCategoria: categoria } : { StatusNome: nome, StatusCategoria: categoria };
        try {
            const resp = await fetch(url, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
            const data = await resp.json();
            if (!data.success) throw new Error(data.error || "Erro ao salvar");
            fecharModalStatus();
            await carregar();
            carregarEtapas().then(() => carregarEtapasTela());
        } catch (err) {
            alert(err.message || "Erro ao salvar status.");
        }
    }

    function abrirIncluirDestino(origemId) {
        const modal = document.getElementById("modalIncluirDestino");
        const texto = document.getElementById("incluirDestinoTexto");
        const select = document.getElementById("incluirDestinoSelect");
        const inputOrigem = document.getElementById("incluirOrigemId");
        if (!modal || !select) return;
        const nomeOrigem = getNomeStatus(origemId);
        texto.textContent = `"${nomeOrigem}" pode ir para:`;
        inputOrigem.value = origemId;
        const destinosAtuais = transicoes[origemId] || [];
        const opcoes = statusList
            .filter(s => String(s.StatusID) !== String(origemId) && !destinosAtuais.some(d => String(d) === String(s.StatusID)))
            .map(s => `<option value="${s.StatusID}">${escapeHtml(s.StatusNome || "")}</option>`);
        select.innerHTML = opcoes.length ? '<option value="">Selecione...</option>' + opcoes.join("") : '<option value="">Nenhum disponível</option>';
        select.disabled = opcoes.length === 0;
        modal.style.display = "flex";
    }

    function fecharModalIncluirDestino() {
        const modal = document.getElementById("modalIncluirDestino");
        if (modal) modal.style.display = "none";
    }

    async function salvarTransicao(e) {
        e.preventDefault();
        const origem = parseInt(document.getElementById("incluirOrigemId").value, 10);
        const destino = parseInt(document.getElementById("incluirDestinoSelect").value, 10);
        if (!origem || !destino) return;
        try {
            const resp = await fetch("/configuracoes/fluxo_status/transicao", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ StatusOrigemID: origem, StatusDestinoID: destino, modo: modo })
            });
            const data = await resp.json();
            if (!data.success) throw new Error(data.error || "Erro ao incluir");
            fecharModalIncluirDestino();
            transicoes[origem] = transicoes[origem] || [];
            transicoes[origem].push(destino);
            renderizar();
        } catch (err) {
            alert(err.message || "Erro ao incluir destino.");
        }
    }

    async function removerTransicao(origem, destino) {
        const lado = modo === "exames" ? "Exames" : "Cirurgias";
        if (!await confirmar("Excluir esta opção em " + lado + "? O paciente não poderá mais ser enviado para \"" + getNomeStatus(destino) + "\" a partir de \"" + getNomeStatus(origem) + "\".\n\nO outro módulo não é afetado.")) return;
        try {
            const resp = await fetch(`/configuracoes/fluxo_status/transicao?StatusOrigemID=${origem}&StatusDestinoID=${destino}&modo=${encodeURIComponent(modo)}`, { method: "DELETE" });
            const data = await resp.json();
            if (!data.success) throw new Error(data.error || "Erro ao excluir");
            if (transicoes[origem]) transicoes[origem] = transicoes[origem].filter(d => String(d) !== String(destino));
            renderizar();
        } catch (err) {
            alert(err.message || "Erro ao excluir.");
        }
    }

    // --- Etapas por tela ---
    let etapasData = { etapas: [], telas: [], todos_status: [] };

    async function carregarEtapas() {
        try {
            const resp = await fetch("/configuracoes/etapas_tela");
            const data = await resp.json();
            if (!data.success) throw new Error(data.error || "Erro ao carregar etapas");
            etapasData = { etapas: data.etapas || [], telas: data.telas || [], todos_status: data.todos_status || [] };
        } catch (e) {
            console.error("[ETAPAS] Erro:", e);
        }
    }

    let etapasModoEdicao = false;

    function carregarEtapasTela() {
        const sel = document.getElementById("etapasTelaSelect");
        const btnEditar = document.getElementById("btnModoEdicao");
        const btnSalvar = document.getElementById("btnSalvarEtapas");
        const preview = document.getElementById("etapasTelaPreview");
        const edicaoContainer = document.getElementById("etapasEdicaoContainer");
        if (!sel || !preview) return;
        const tela = sel.value;
        const temTela = !!tela;
        if (btnEditar) {
            btnEditar.style.display = temTela ? "inline-flex" : "none";
            btnEditar.innerHTML = '<i class="fa-solid fa-pen"></i> Editar';
        }
        if (btnEditar) btnEditar.disabled = !temTela;
        if (btnSalvar) btnSalvar.style.display = "none";
        etapasModoEdicao = false;
        if (edicaoContainer) edicaoContainer.style.display = "none";
        if (!tela) {
            preview.innerHTML = "<p class='etapas-empty'><i class='fa-solid fa-display'></i> Selecione uma tela para visualizar e editar as etapas.</p>";
            return;
        }
        const filtradas = etapasData.etapas.filter(e => e.Tela === tela);
        if (filtradas.length === 0 && etapasData.etapas.length > 0) {
            preview.innerHTML = "<p class='etapas-empty'><i class='fa-solid fa-list-check'></i> Nenhuma etapa configurada. Clique em <strong>Editar</strong> para adicionar.</p>";
            return;
        }
        if (filtradas.length === 0) {
            carregarEtapas().then(() => carregarEtapasTela());
            return;
        }
        const ordenadas = filtradas.sort((a, b) => (a.Ordem || 0) - (b.Ordem || 0));
        preview.innerHTML = "<div class='etapas-flow'>" + ordenadas.map((e, i) => `
            <div class="etapa-card">
                <span class="etapa-card-numero">${i + 1}</span>
                <span class="etapa-card-nome">${escapeHtml(e.StatusNome || "")}</span>
            </div>${i < ordenadas.length - 1 ? '<span class="etapa-arrow"><i class="fa-solid fa-chevron-right"></i></span>' : ''}
        `).join("") + "</div>";
    }

    function toggleModoEdicaoEtapas() {
        const sel = document.getElementById("etapasTelaSelect");
        const tela = sel ? sel.value : "";
        if (!tela) return;
        etapasModoEdicao = !etapasModoEdicao;
        const preview = document.getElementById("etapasTelaPreview");
        const edicaoContainer = document.getElementById("etapasEdicaoContainer");
        const btnEditar = document.getElementById("btnModoEdicao");
        const btnSalvar = document.getElementById("btnSalvarEtapas");
        if (etapasModoEdicao) {
            preview.style.display = "none";
            edicaoContainer.style.display = "block";
            btnEditar.innerHTML = '<i class="fa-solid fa-eye"></i> Visualizar';
            btnSalvar.style.display = "inline-flex";
            popularListaEditavel(tela);
            initDragAndDrop();
        } else {
            preview.style.display = "block";
            edicaoContainer.style.display = "none";
            btnEditar.innerHTML = '<i class="fa-solid fa-pen"></i> Editar';
            btnSalvar.style.display = "none";
        }
    }

    function popularListaEditavel(tela) {
        const lista = document.getElementById("etapasListaEditavel");
        const addSelect = document.getElementById("etapasAddSelect");
        if (!lista) return;
        const filtradas = etapasData.etapas.filter(e => e.Tela === tela).sort((a, b) => (a.Ordem || 0) - (b.Ordem || 0));
        lista.innerHTML = filtradas.map((e, i) => `
            <div class="etapa-item" data-status-id="${e.StatusID}" data-ordem="${i + 1}" draggable="true">
                <span class="etapa-grip"><i class="fa-solid fa-grip-vertical"></i></span>
                <span class="etapa-ordem">${i + 1}</span>
                <span class="etapa-nome">${escapeHtml(e.StatusNome || "")}</span>
                <button type="button" class="btn-excluir-etapa" onclick="removerEtapaDaLista(${e.StatusID})" title="Remover"><i class="fa-solid fa-times"></i></button>
            </div>
        `).join("");
        const idsAtuais = filtradas.map(e => String(e.StatusID));
        const opcoes = etapasData.todos_status
            .filter(s => !idsAtuais.includes(String(s.StatusID)))
            .map(s => `<option value="${s.StatusID}">${escapeHtml(s.StatusNome || "")}</option>`);
        if (addSelect) {
            addSelect.innerHTML = opcoes.length ? '<option value="">Adicionar status...</option>' + opcoes.join("") : '<option value="">Todos já incluídos</option>';
        }
    }

    function initDragAndDrop() {
        const lista = document.getElementById("etapasListaEditavel");
        if (!lista) return;
        const items = lista.querySelectorAll(".etapa-item");
        const dragged = () => lista.querySelector(".etapa-dragging");
        items.forEach((item) => {
            item.ondragstart = (e) => {
                e.dataTransfer.setData("text/plain", item.dataset.statusId);
                e.dataTransfer.effectAllowed = "move";
                item.classList.add("etapa-dragging");
            };
            item.ondragend = () => item.classList.remove("etapa-dragging");
            item.ondragover = (e) => {
                e.preventDefault();
                e.dataTransfer.dropEffect = "move";
                const d = dragged();
                if (!d || d === item) return;
                const after = getDragAfterElement(lista, e.clientY);
                if (after == null) lista.appendChild(d);
                else lista.insertBefore(d, after);
                renumerarEtapas();
            };
        });
    }

    function getDragAfterElement(container, y) {
        const items = [...container.querySelectorAll(".etapa-item:not(.etapa-dragging)")];
        let closest = { dist: Infinity, element: null };
        for (const child of items) {
            const box = child.getBoundingClientRect();
            const center = box.top + box.height / 2;
            const dist = center - y;
            if (dist > 0 && dist < closest.dist) closest = { dist, element: child };
        }
        return closest.element;
    }

    function adicionarEtapaNaLista() {
        const sel = document.getElementById("etapasAddSelect");
        const v = sel?.value;
        if (!v) return;
        const s = etapasData.todos_status.find(x => String(x.StatusID) === String(v));
        if (!s) return;
        const lista = document.getElementById("etapasListaEditavel");
        const div = document.createElement("div");
        div.className = "etapa-item";
        div.draggable = true;
        div.dataset.statusId = s.StatusID;
        div.innerHTML = `
            <span class="etapa-grip"><i class="fa-solid fa-grip-vertical"></i></span>
            <span class="etapa-ordem">${lista.children.length + 1}</span>
            <span class="etapa-nome">${escapeHtml(s.StatusNome || "")}</span>
            <button type="button" class="btn-excluir-etapa" onclick="removerEtapaDaLista(${s.StatusID})" title="Remover"><i class="fa-solid fa-times"></i></button>
        `;
        div.ondragstart = (e) => {
            e.dataTransfer.setData("text/plain", s.StatusID);
            e.dataTransfer.effectAllowed = "move";
            div.classList.add("etapa-dragging");
        };
        div.ondragend = () => div.classList.remove("etapa-dragging");
        div.ondragover = (e) => {
            e.preventDefault();
            e.dataTransfer.dropEffect = "move";
            const d = lista.querySelector(".etapa-dragging");
            if (!d || d === div) return;
            const after = getDragAfterElement(lista, e.clientY);
            if (after == null) lista.appendChild(d);
            else lista.insertBefore(d, after);
            renumerarEtapas();
        };
        lista.appendChild(div);
        sel.remove(sel.selectedIndex);
        if (sel.options.length <= 1) sel.innerHTML = '<option value="">Todos já incluídos</option>';
        renumerarEtapas();
    }

    function removerEtapaDaLista(statusId) {
        const lista = document.getElementById("etapasListaEditavel");
        const item = lista?.querySelector(`.etapa-item[data-status-id="${statusId}"]`);
        if (item) item.remove();
        renumerarEtapas();
        const s = etapasData.todos_status.find(x => String(x.StatusID) === String(statusId));
        if (s) {
            const addSelect = document.getElementById("etapasAddSelect");
            const opt = document.createElement("option");
            opt.value = s.StatusID;
            opt.textContent = s.StatusNome || "";
            addSelect?.appendChild(opt);
            if (addSelect?.options[0]?.value === "") addSelect.options[0].text = "Adicionar status...";
        }
    }

    function renumerarEtapas() {
        const lista = document.getElementById("etapasListaEditavel");
        if (!lista) return;
        lista.querySelectorAll(".etapa-item").forEach((el, i) => {
            el.dataset.ordem = i + 1;
            const ord = el.querySelector(".etapa-ordem");
            if (ord) ord.textContent = i + 1;
        });
    }

    async function salvarEtapasTela() {
        const sel = document.getElementById("etapasTelaSelect");
        const tela = sel?.value;
        if (!tela) return;
        const items = document.querySelectorAll("#etapasListaEditavel .etapa-item");
        const etapas = Array.from(items).map((el, i) => ({ StatusID: parseInt(el.dataset.statusId, 10), Ordem: i + 1 }));
        try {
            const resp = await fetch("/configuracoes/etapas_tela", {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ tela, etapas })
            });
            const data = await resp.json();
            if (!data.success) throw new Error(data.error || "Erro ao salvar");
            await carregarEtapas();
            toggleModoEdicaoEtapas();
            carregarEtapasTela();
        } catch (err) {
            alert(err.message || "Erro ao salvar etapas.");
        }
    }

    document.addEventListener("DOMContentLoaded", () => {
        const abaFluxo = document.getElementById("tab-fluxo-status");
        if (abaFluxo) abaFluxo.addEventListener("click", carregar);
        const abaEtapas = document.getElementById("tab-etapas");
        if (abaEtapas) {
            abaEtapas.addEventListener("click", () => {
                carregarEtapas().then(() => carregarEtapasTela());
            });
        }
        document.getElementById("etapasTelaSelect")?.addEventListener("change", carregarEtapasTela);
    });

    document.getElementById("formIncluirDestino")?.addEventListener("submit", function(e) {
        e.preventDefault();
        salvarTransicao(e);
    });

    window.carregarEtapasTela = carregarEtapasTela;
    window.toggleModoEdicaoEtapas = toggleModoEdicaoEtapas;
    window.salvarEtapasTela = salvarEtapasTela;
    window.adicionarEtapaNaLista = adicionarEtapaNaLista;
    window.removerEtapaDaLista = removerEtapaDaLista;
    window.abrirIncluirDestino = abrirIncluirDestino;
    window.abrirModalStatus = abrirModalStatus;
    window.fecharModalStatus = fecharModalStatus;
    window.fecharStatus = fecharModalStatus;
    window.fecharIncluirDestino = fecharModalIncluirDestino;
    window.fecharIncluirDestino = fecharModalIncluirDestino;
    window.abrirModalStatusEditar = abrirModalStatusEditar;
    window.salvarStatus = salvarStatus;
    window.removerTransicao = removerTransicao;
    // Ponto de entrada do alternador Cirurgias/Exames (fim do arquivo).
    window.trocarModoFluxo = function (novo) {
        if (novo !== 'cirurgia' && novo !== 'exames') return;
        modo = novo;
        expandidoId = null;   // o card aberto é de outro fluxo
        carregar();
    };
})();


/* Alternador Cirurgias / Exames da aba Fluxo de status.

   Fica fora do IIFE acima porque só precisa disparar o carregamento; o estado
   do modo mora lá dentro, com quem monta as chamadas. */
document.addEventListener("click", function (ev) {
    const botao = ev.target.closest(".fluxo-modo__btn");
    if (!botao) return;
    document.querySelectorAll(".fluxo-modo__btn").forEach(function (b) {
        b.classList.toggle("is-active", b === botao);
    });
    if (typeof window.trocarModoFluxo === "function") {
        window.trocarModoFluxo(botao.getAttribute("data-modo"));
    }
});
