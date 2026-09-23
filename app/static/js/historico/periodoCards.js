export function initPeriodoCards() {

    // ===========================================================
    // 🔹 Mini Cards de Período (Mês Atual, Mês Anterior, Ano Atual)
    // ===========================================================
    const btnMesAtual = document.getElementById("btnMesAtual");
    const btnMesAnterior = document.getElementById("btnMesAnterior");
    const btnAnoAtual = document.getElementById("btnAnoAtual");

    if (!btnMesAtual || !btnMesAnterior || !btnAnoAtual) return;

    // ===============================
    // 📅 Cálculo correto para Brasil
    // ===============================
    const hoje = new Date();
    const anoAtual = hoje.getFullYear();
    const mesAtual = hoje.getMonth(); // 0 = janeiro

    function ultimoDiaDoMes(ano, mes) {
        return new Date(ano, mes + 1, 0).getDate();
    }

    function criarDataLocal(ano, mes, dia) {
        // cria a data no fuso local, sem UTC “roubar” um dia
        return new Date(ano, mes, dia, 12); // meio-dia evita o bug do UTC
    }

    const inicioMesAtual = criarDataLocal(anoAtual, mesAtual, 1);
    const fimMesAtual = criarDataLocal(anoAtual, mesAtual, ultimoDiaDoMes(anoAtual, mesAtual));

    const mesAnterior = mesAtual === 0 ? 11 : mesAtual - 1;
    const anoMesAnterior = mesAtual === 0 ? anoAtual - 1 : anoAtual;

    const inicioMesAnterior = criarDataLocal(anoMesAnterior, mesAnterior, 1);
    const fimMesAnterior = criarDataLocal(anoMesAnterior, mesAnterior, ultimoDiaDoMes(anoMesAnterior, mesAnterior));

    const inicioAnoAtual = criarDataLocal(anoAtual, 0, 1);
    const fimAnoAtual = criarDataLocal(anoAtual, 11, 31);

    // ===============================
    // 🧩 Formatação de datas
    // ===============================
    const formatarData = d => {
        const ano = d.getFullYear();
        const mes = String(d.getMonth() + 1).padStart(2, "0");
        const dia = String(d.getDate()).padStart(2, "0");
        return `${ano}-${mes}-${dia}`;
    };

    const formatarDataBr = d => {
        return `${String(d.getDate()).padStart(2, "0")}/${String(d.getMonth() + 1).padStart(2, "0")}/${d.getFullYear()}`;
    };

    // ===============================
    // 📝 Texto abaixo dos botões
    // ===============================
    const periodoTexto = document.createElement("p");
    periodoTexto.id = "periodoSelecionado";
    periodoTexto.style.textAlign = "center";
    periodoTexto.style.fontWeight = "500";
    periodoTexto.style.marginTop = "6px";
    periodoTexto.style.color = "#333";
    const container = document.querySelector(".periodo-container");
    if (container) container.insertAdjacentElement("afterend", periodoTexto);

    // ===============================
    // 🚀 Aplicar período (com rota dinâmica)
    // ===============================
    function aplicarPeriodo(inicio, fim, nomeBtn) {
        const params = new URLSearchParams(window.location.search);
        params.set("data_ini", formatarData(inicio));
        params.set("data_fim", formatarData(fim));

        periodoTexto.textContent = `Filtrando de ${formatarDataBr(inicio)} até ${formatarDataBr(fim)}`;
        document.querySelectorAll(".periodo-btn").forEach(b => b.classList.remove("ativo"));
        nomeBtn.classList.add("ativo");

        // ✅ Detecta automaticamente a rota atual (mantém /historico, /orientacao, etc.)
        const rotaBase = window.location.pathname.split("?")[0];
        window.location.href = `${rotaBase}?${params.toString()}`;
    }

    btnMesAtual.addEventListener("click", () => aplicarPeriodo(inicioMesAtual, fimMesAtual, btnMesAtual));
    btnMesAnterior.addEventListener("click", () => aplicarPeriodo(inicioMesAnterior, fimMesAnterior, btnMesAnterior));
    btnAnoAtual.addEventListener("click", () => aplicarPeriodo(inicioAnoAtual, fimAnoAtual, btnAnoAtual));

    // ===============================
    // 🔎 Detecta se já há filtro aplicado
    // ===============================
    const params = new URLSearchParams(window.location.search);
    const ini = params.get("data_ini");
    const fim = params.get("data_fim");

    const iniAtual = formatarData(inicioMesAtual);
    const fimAtual = formatarData(fimMesAtual);
    const iniAnt = formatarData(inicioMesAnterior);
    const fimAnt = formatarData(fimMesAnterior);

    // ✅ Não recarrega automaticamente — só exibe
    if (!ini && !fim && !sessionStorage.getItem("historico_periodo_aplicado")) {
        sessionStorage.setItem("historico_periodo_aplicado", "1");
        btnMesAtual.classList.add("ativo");
        periodoTexto.textContent = `Filtrando de ${formatarDataBr(inicioMesAtual)} até ${formatarDataBr(fimMesAtual)}`;
    } 
    else if (ini && fim) {
        const dataIni = new Date(ini + "T00:00:00");
        const dataFim = new Date(fim + "T00:00:00");
        periodoTexto.textContent = `Filtrando de ${formatarDataBr(dataIni)} até ${formatarDataBr(dataFim)}`;

        if (ini === iniAtual && fim === fimAtual) btnMesAtual.classList.add("ativo");
        else if (ini === iniAnt && fim === fimAnt) btnMesAnterior.classList.add("ativo");
        else btnAnoAtual.classList.add("ativo");
    }
}
