// ===========================================================
// 🔹 Cache em memória para evitar chamadas repetidas
// ===========================================================
const filtroCache = new Map();

// ===========================================================
// 🔹 Utilidades básicas
// ===========================================================
function capitalize(str) {
    return str.charAt(0).toUpperCase() + str.slice(1);
}

function getSelectedValues(field) {
    return Array.from(
        document.querySelectorAll(`#${field}Dropdown input[type='checkbox']:checked`)
    ).map(cb => cb.value);
}

function updateSelectedText(field) {
    const selected = getSelectedValues(field);
    const label = document.querySelector(`#${field}Filter .selected-text`);
    if (!label) return;
    if (selected.length === 0) label.textContent = `Todos os ${capitalize(field)}s`;
    else if (selected.length === 1) label.textContent = selected[0];
    else label.textContent = `${selected.length} selecionados`;
}

// ===========================================================
// 🔹 Controle de dropdowns
// ===========================================================
let dropdownAtivo = null;

function toggleDropdown(field) {
    const alvo = document.getElementById(`${field}Filter`);
    const jaAtivo = alvo.classList.contains("active");

    // Fecha todos antes
    document.querySelectorAll(".multiselect.active").forEach(ms => ms.classList.remove("active"));

    if (!jaAtivo) {
        alvo.classList.add("active");
        dropdownAtivo = field;
    } else {
        alvo.classList.remove("active");
        dropdownAtivo = null;
        atualizarFiltrosDinamicos(); // 🔹 Atualiza se fechar clicando de novo
    }
}

// Fecha ao clicar fora
document.addEventListener("click", e => {
    const dentro = e.target.closest(".multiselect");
    if (!dentro) {
        document.querySelectorAll(".multiselect.active").forEach(ms => ms.classList.remove("active"));
        if (dropdownAtivo) {
            atualizarFiltrosDinamicos(); // 🔹 Atualiza ao clicar fora
            dropdownAtivo = null;
        }
    }
});

// Fecha com ESC
document.addEventListener("keydown", e => {
    if (e.key === "Escape") {
        document.querySelectorAll(".multiselect.active").forEach(ms => ms.classList.remove("active"));
        if (dropdownAtivo) {
            atualizarFiltrosDinamicos(); // 🔹 Atualiza ao fechar com ESC
            dropdownAtivo = null;
        }
    }
});

// ===========================================================
// 🔹 Atualiza opções dinamicamente (via backend / cache)
// ===========================================================
export function atualizarFiltrosDinamicos() {
    const filtros = {
        medico: getSelectedValues("medico"),
        convenio: getSelectedValues("convenio"),
        marca: getSelectedValues("marca"),
        empresa: getSelectedValues("empresa"),
        procedimento: getSelectedValues("procedimento"),
        etapa: getSelectedValues("etapa")
    };

    const params = new URLSearchParams();
    for (const [k, vals] of Object.entries(filtros)) {
        vals.forEach(v => params.append(k, v));
    }

    const url = `/filtros_opcoes?${params.toString()}`;

    if (filtroCache.has(url)) {
        preencherFiltros(filtroCache.get(url));
        return;
    }

    fetch(url)
        .then(r => r.json())
        .then(data => {
            filtroCache.set(url, data);
            preencherFiltros(data);
        })
        .catch(err => console.error("Erro ao atualizar filtros:", err));
}

// ===========================================================
// 🔹 Atualiza dropdowns com novas opções
// ===========================================================
function preencherFiltros(data) {
    if (data.medicos) atualizarDropdown("medico", data.medicos);
    if (data.convenios) atualizarDropdown("convenio", data.convenios);
    if (data.marcas) atualizarDropdown("marca", data.marcas);
    if (data.empresas) atualizarDropdown("empresa", data.empresas);
    if (data.procedimentos) atualizarDropdown("procedimento", data.procedimentos);
    if (data.etapas) atualizarDropdown("etapa", data.etapas);

    // 🔹 Atualiza intervalo de datas
    if (data.data_min && data.data_max) {
        const inputInicio = document.querySelector("input[name='data_ini']");
        const inputFim = document.querySelector("input[name='data_fim']");
        if (inputInicio && inputFim) {
            inputInicio.min = data.data_min;
            inputInicio.max = data.data_max;
            inputFim.min = data.data_min;
            inputFim.max = data.data_max;
        }
    }
}

// ===========================================================
// 🔹 Atualiza checkboxes mantendo selecionados
// ===========================================================
function atualizarDropdown(field, options) {
    const container = document.getElementById(`${field}Dropdown`);
    if (!container) return;
    const selecionados = getSelectedValues(field);

    container.innerHTML = "";
    options.forEach(op => {
        const lbl = document.createElement("label");
        lbl.innerHTML = `
            <input type="checkbox" name="${field}" value="${op}"
                ${selecionados.includes(op) ? "checked" : ""}
                onchange="updateSelectedText('${field}')">
            ${op}
        `;
        container.appendChild(lbl);
    });

    updateSelectedText(field);
}

// ===========================================================
// 🔹 Inicialização geral
// ===========================================================
export function initFiltrosDinamicos() {
    // ✅ Inicializa textos iniciais
    ["medico", "convenio", "empresa", "marca", "etapa", "procedimento"].forEach(updateSelectedText);

    // ✅ Botão "Filtrar"
    const form = document.querySelector(".filtros form");
    if (form) {
        form.addEventListener("submit", async e => {
            e.preventDefault();
            const params = new URLSearchParams();

            ["medico", "convenio", "marca", "empresa", "procedimento", "etapa"].forEach(f => {
                getSelectedValues(f).forEach(v => params.append(f, v));
            });

            const data_ini = form.querySelector("input[name='data_ini']").value;
            const data_fim = form.querySelector("input[name='data_fim']").value;
            const busca = form.querySelector("input[name='busca']").value;

            if (data_ini) params.set("data_ini", data_ini);
            if (data_fim) params.set("data_fim", data_fim);
            if (busca) params.set("busca", busca);

            await atualizarCards(params);
            window.history.replaceState({}, "", `${window.location.pathname}?${params.toString()}`);
        });
    }

    // ✅ Botão "Limpar"
    const btnLimpar = document.querySelector(".filtros a.btn.secundario");
    if (btnLimpar) {
        btnLimpar.addEventListener("click", e => {
            e.preventDefault();
            filtroCache.clear();
            window.location.href = window.location.pathname;
        });
    }

    // ✅ Busca automática
    const campoBusca = document.querySelector(".filtros input[name='busca']");
    if (campoBusca) {
        let timer;
        campoBusca.addEventListener("input", () => {
            clearTimeout(timer);
            timer = setTimeout(async () => {
                const valor = campoBusca.value.trim();
                const params = new URLSearchParams(window.location.search);
                if (valor) params.set("busca", valor);
                else params.delete("busca");
                await atualizarCards(params);
                window.history.replaceState({}, "", `${window.location.pathname}?${params.toString()}`);
            }, 400);
        });
    }
}

// ===========================================================
// 🔹 Atualiza cards (sem reload)
// ===========================================================
async function atualizarCards(params) {
    try {
        const main = document.querySelector("main") || document.body;
        const loading = document.createElement("div");
        loading.textContent = "⏳ Atualizando...";
        loading.style.textAlign = "center";
        main.appendChild(loading);

        const url = `${window.location.pathname}?${params.toString()}&ajax=1`;
        const resp = await fetch(url, { headers: { "X-Requested-With": "XMLHttpRequest" } });
        const html = await resp.text();
        const doc = new DOMParser().parseFromString(html, "text/html");

        const novosTotais = doc.querySelector(".totais");
        const totaisAtuais = document.querySelector(".totais");
        if (novosTotais && totaisAtuais) totaisAtuais.innerHTML = novosTotais.innerHTML;

        const novosCards = doc.querySelectorAll(".card, .paginacao, p[style*='Nenhuma solicitação']");
        document.querySelectorAll(".card, .paginacao, p[style*='Nenhuma solicitação']").forEach(el => el.remove());
        novosCards.forEach(el => main.appendChild(el));

        loading.remove();
    } catch (err) {
        console.error("Erro ao atualizar cards:", err);
    }
}
