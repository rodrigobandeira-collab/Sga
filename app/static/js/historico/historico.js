// ===========================================================
// 🔹 Imports de módulos especializados
// ===========================================================
import { initExpansao } from "./expansao.js";
import { initToggleTabela } from "./toggleTabela.js";
import { initModalComentarios } from "./modalComentarios.js";
import { initFiltrosDinamicos } from "./filtrosDinamicos.js";
import { initVoltarTopo } from "./voltarTopo.js";
import { initPeriodoCards } from "./periodoCards.js";

// ===========================================================
// 🔹 Ordenar Cards por Duração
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
        return durB - durA;
    });

    ordenados.forEach(card => container.appendChild(card));
    console.log("✅ Cards reordenados por duração (maior primeiro)");
}

// ===========================================================
// 🔹 Controle Multiselect (Filtros com checkbox)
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

document.addEventListener("click", e => {
    if (!e.target.closest(".multiselect")) {
        document.querySelectorAll(".multiselect").forEach(ms => ms.classList.remove("active"));
    }
});

// ===========================================================
// 🔹 Inicialização Geral
// ===========================================================
document.addEventListener("DOMContentLoaded", () => {
    try { initOrdenarCards(); } catch (e) { console.warn("⚠️ initOrdenarCards falhou:", e); }

    // Inicializa os módulos
    try { initExpansao(); } catch {}
    try { initToggleTabela(); } catch {}
    try { initModalComentarios(); } catch {}
    try { initFiltrosDinamicos(); } catch {}
    try { initVoltarTopo(); } catch {}
    try { initPeriodoCards(); } catch {}
});

// ===========================================================
// 🔹 Tornar funções globais (para o HTML)
// ===========================================================
window.toggleDropdown = toggleDropdown;
window.updateSelected = updateSelectedText;
