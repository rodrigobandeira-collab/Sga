// ===========================================================
// 🔹 Arquivo principal da página de Autorização
// ===========================================================

// Importa módulos especializados
import { initFiltrosDinamicos } from "./filtros.js";
import { initAnexos } from "./anexos.js";
import { initDesfazer } from "./desfazer.js";
import { initComentarios } from "./comentarios.js";

// Inicialização principal
document.addEventListener("DOMContentLoaded", () => {
    console.log("📋 Página de Autorização inicializada");
    initFiltrosDinamicos();
    initAnexos();
    initDesfazer();
    initComentarios();
});
