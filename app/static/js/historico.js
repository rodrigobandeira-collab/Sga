import { initFiltrosDinamicos } from "./filtrosDinamicos.js";
document.addEventListener("DOMContentLoaded", initFiltrosDinamicos);

// ===========================================================
// 🔹 Ordenar Cards por Duração (corrigido)
// ===========================================================
function initOrdenarCards() {
    const cards = Array.from(document.querySelectorAll(".card"));
    if (!cards.length) return;

    const container = cards[0].parentElement;

    function parseDuracao(texto) {
        if (!texto) return 0;
        let total = 0;
        const dias = texto.match(/(\d+)d/);
        const horas = texto.match(/(\d+)h/);
        const minutos = texto.match(/(\d+)min/);
        const segundos = texto.match(/(\d+)s/);
        if (dias) total += parseInt(dias[1]) * 86400;
        if (horas) total += parseInt(horas[1]) * 3600;
        if (minutos) total += parseInt(minutos[1]) * 60;
        if (segundos) total += parseInt(segundos[1]);
        return total;
    }

    const ordenados = cards.sort((a, b) => {
        const durA = parseDuracao(a.querySelector(".etapa-atual")?.textContent || "");
        const durB = parseDuracao(b.querySelector(".etapa-atual")?.textContent || "");
        return durB - durA; // decrescente
    });

    ordenados.forEach(card => container.appendChild(card));
    console.log("✅ Cards reordenados por duração (maior primeiro)");
}

// ===========================================================
// 🔹 Controle de Abertura dos Filtros (Multiselect)
// ===========================================================
function toggleDropdown(field) {
    document.querySelectorAll(".multiselect").forEach(ms => {
        if (ms.id !== `${field}Filter`) ms.classList.remove("active");
    });
    const target = document.getElementById(`${field}Filter`);
    if (target) target.classList.toggle("active");
}

function updateSelectedText(field) {
    const selected = Array.from(
        document.querySelectorAll(`#${field}Dropdown input[type='checkbox']:checked`)
    ).map(cb => cb.value);

    const label = document.querySelector(`#${field}Filter .selected-text`);
    if (!label) return;

    if (selected.length === 0) label.textContent = `Todos os ${capitalize(field)}s`;
    else if (selected.length === 1) label.textContent = selected[0];
    else label.textContent = `${selected.length} selecionados`;
}

function capitalize(str) {
    return str.charAt(0).toUpperCase() + str.slice(1);
}

// Fecha dropdowns ao clicar fora
document.addEventListener("click", e => {
    if (!e.target.closest(".multiselect")) {
        document.querySelectorAll(".multiselect").forEach(ms => ms.classList.remove("active"));
    }
});

// ===========================================================
// 🔹 Inicialização principal
// ===========================================================
document.addEventListener("DOMContentLoaded", () => {
    try { initOrdenarCards(); } catch (e) { console.warn("initOrdenarCards falhou:", e); }

    // ===========================================================
    // 🔹 Expansão de Procedimentos
    // ===========================================================
    document.querySelectorAll(".ver-mais").forEach(btn => {
        btn.addEventListener("click", () => {
            const list = btn.previousElementSibling;
            if (!list) return;
            const expandido = list.classList.toggle("expandido");
            btn.textContent = expandido ? "⬆️ Ver menos" : "⬇️ Ver mais";
        });
    });

    // ===========================================================
    // 🔹 Toggle da Tabela de Etapas
    // ===========================================================
    const toggleBtn = document.getElementById("toggle-tabela");
    const tabelaContainer = document.getElementById("tabela-container");
    const filtrosDiv = document.querySelector(".filtros");

    if (toggleBtn && tabelaContainer) {
        tabelaContainer.style.display = "block";
        toggleBtn.textContent = "🔽 Ocultar Etapas";

        toggleBtn.addEventListener("click", () => {
            const visivel = tabelaContainer.style.display === "block";
            tabelaContainer.style.display = visivel ? "none" : "block";
            toggleBtn.textContent = visivel ? "📋 Ver Etapas" : "🔽 Ocultar Etapas";
            if (filtrosDiv) filtrosDiv.style.display = visivel ? "flex" : "none";
        });

        if (filtrosDiv) filtrosDiv.style.display = "none";
    }

    // ===========================================================
    // 🔹 Modal de Comentários
    // ===========================================================
    const modal = document.getElementById("modal");
    const fecharBtns = document.querySelectorAll(".fechar-modal, #modal");

    document.querySelectorAll(".btn-ver-comentarios").forEach(btn => {
        btn.addEventListener("click", () => abrirComentarios(btn.dataset.id));
    });

    fecharBtns.forEach(el => {
        el.addEventListener("click", e => {
            if (e.target === el || el.classList.contains("fechar-modal")) fecharModal();
        });
    });

    document.addEventListener("keydown", e => {
        if (e.key === "Escape" && modal?.style.display === "flex") fecharModal();
    });

    // ===========================================================
    // 🔹 Filtros Dinâmicos (checkboxes)
    // ===========================================================
    ["medico", "convenio", "empresa", "marca", "etapa", "procedimento"].forEach(filtro => {
        document.querySelectorAll(`#${filtro}Dropdown input[type='checkbox']`).forEach(cb => {
            cb.addEventListener("change", () => {
                updateSelectedText(filtro);
                atualizarFiltrosDinamicos();
            });
        });
    });

    // ===========================================================
    // 🔹 Botão "Voltar ao Topo"
    // ===========================================================
    const btnTopo = document.getElementById("btnTopo");
    if (btnTopo) {
        window.addEventListener("scroll", () => {
            btnTopo.style.display =
                document.documentElement.scrollTop > 400 ? "flex" : "none";
        });
        btnTopo.addEventListener("click", () => {
            window.scrollTo({ top: 0, behavior: "smooth" });
        });
    }

    // ===========================================================
    // 🔹 Mini Cards de Período
    // ===========================================================
    const btnMesAtual = document.getElementById("btnMesAtual");
    const btnMesAnterior = document.getElementById("btnMesAnterior");
    const btnAnoAtual = document.getElementById("btnAnoAtual");

    if (btnMesAtual && btnMesAnterior && btnAnoAtual) {
        const hoje = new Date();
        const anoAtual = hoje.getFullYear();
        const mesAtual = hoje.getMonth();

        function ultimoDiaDoMes(ano, mes) {
            return new Date(ano, mes + 1, 0).getDate();
        }
        function criarDataLocal(ano, mes, dia) {
            return new Date(ano, mes, dia, 12);
        }

        const inicioMesAtual = criarDataLocal(anoAtual, mesAtual, 1);
        const fimMesAtual = criarDataLocal(anoAtual, mesAtual, ultimoDiaDoMes(anoAtual, mesAtual));
        const mesAnterior = mesAtual === 0 ? 11 : mesAtual - 1;
        const anoMesAnterior = mesAtual === 0 ? anoAtual - 1 : anoAtual;
        const inicioMesAnterior = criarDataLocal(anoMesAnterior, mesAnterior, 1);
        const fimMesAnterior = criarDataLocal(anoMesAnterior, mesAnterior, ultimoDiaDoMes(anoMesAnterior, mesAnterior));
        const inicioAnoAtual = criarDataLocal(anoAtual, 0, 1);
        const fimAnoAtual = criarDataLocal(anoAtual, 11, 31);

        const formatarData = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
        const formatarDataBr = d => `${String(d.getDate()).padStart(2, "0")}/${String(d.getMonth() + 1).padStart(2, "0")}/${d.getFullYear()}`;

        const periodoTexto = document.createElement("p");
        periodoTexto.id = "periodoSelecionado";
        periodoTexto.style.textAlign = "center";
        periodoTexto.style.fontWeight = "500";
        periodoTexto.style.marginTop = "6px";
        periodoTexto.style.color = "#333";
        const container = document.querySelector(".periodo-container");
        if (container) container.insertAdjacentElement("afterend", periodoTexto);

        function aplicarPeriodo(inicio, fim, nomeBtn) {
            const params = new URLSearchParams(window.location.search);
            params.set("data_ini", formatarData(inicio));
            params.set("data_fim", formatarData(fim));
            periodoTexto.textContent = `Filtrando de ${formatarDataBr(inicio)} até ${formatarDataBr(fim)}`;
            document.querySelectorAll(".periodo-btn").forEach(b => b.classList.remove("ativo"));
            nomeBtn.classList.add("ativo");
            const rotaBase = window.location.pathname.split("?")[0];
            window.location.href = `${rotaBase}?${params.toString()}`;
        }

        btnMesAtual.addEventListener("click", () => aplicarPeriodo(inicioMesAtual, fimMesAtual, btnMesAtual));
        btnMesAnterior.addEventListener("click", () => aplicarPeriodo(inicioMesAnterior, fimMesAnterior, btnMesAnterior));
        btnAnoAtual.addEventListener("click", () => aplicarPeriodo(inicioAnoAtual, fimAnoAtual, btnAnoAtual));
    }

    // ===========================================================
    // 🔹 Funções auxiliares globais
    // ===========================================================
    function abrirComentarios(id) {
        const modal = document.getElementById("modal");
        const div = document.getElementById("comentarios-list");
        if (!div || !modal) return;
        div.innerHTML = "<p>⏳ Carregando comentários...</p>";
        modal.style.display = "flex";

        fetch(`/historico_comentarios/${id}`)
            .then(r => r.text())
            .then(html => (div.innerHTML = html))
            .catch(err => {
                console.error("Erro ao carregar comentários:", err);
                div.innerHTML = "<p style='color:red'><b>Erro ao carregar comentários.</b></p>";
            });
    }

    function fecharModal() {
        const modal = document.getElementById("modal");
        if (modal) modal.style.display = "none";
    }
});

// ===========================================================
// 🔹 Tornar funções globais para o HTML
// ===========================================================
window.toggleDropdown = toggleDropdown;
window.updateSelected = updateSelectedText;
