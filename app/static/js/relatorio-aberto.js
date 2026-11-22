/* Relatório aberto: período em botões, filtrar e ordenar a lista no navegador,
   copiar o link com os filtros. A consulta em si roda no servidor (GET), então
   o link copiado abre o mesmo recorte para quem receber. */
(function () {
    "use strict";
    var form = document.getElementById("rlFiltros");
    var campoPeriodo = document.getElementById("rlPeriodo");
    var datas = document.getElementById("rlDatas");
    if (form && campoPeriodo) {
        form.querySelectorAll("[data-periodo]").forEach(function (b) {
            b.addEventListener("click", function () {
                campoPeriodo.value = b.dataset.periodo;
                if (b.dataset.periodo === "custom") {
                    datas.hidden = false;
                    form.querySelectorAll("[data-periodo]").forEach(function (x) {
                        x.classList.toggle("is-on", x === b); x.setAttribute("aria-pressed", x === b ? "true" : "false");
                    });
                    datas.querySelector("input").focus();
                    return;
                }
                // Datas digitadas não valem fora do "Personalizado".
                datas && datas.querySelectorAll("input").forEach(function (i) { i.disabled = true; });
                form.submit();
            });
        });
    }

    var copiar = document.getElementById("rlCopiar");
    if (copiar) {
        copiar.addEventListener("click", function () {
            var txt = copiar.innerHTML;
            (navigator.clipboard ? navigator.clipboard.writeText(location.href) : Promise.reject())
                .then(function () { copiar.textContent = "Link copiado"; })
                .catch(function () { copiar.textContent = "Copie da barra de endereço"; })
                .then(function () { setTimeout(function () { copiar.innerHTML = txt; }, 1800); });
        });
    }

    var tabela = document.getElementById("rlTabela");
    if (!tabela) { return; }
    var corpo = tabela.tBodies[0];
    var linhas = Array.prototype.slice.call(corpo.rows);
    var rodape = document.getElementById("rlRodape");
    var textoRodape = rodape ? rodape.textContent.trim() : "";

    // Filtrar.
    document.getElementById("rlFiltrar").addEventListener("input", function (e) {
        var t = e.target.value.trim().toLowerCase(), n = 0;
        linhas.forEach(function (tr) {
            var ok = !t || tr.textContent.toLowerCase().indexOf(t) >= 0;
            tr.hidden = !ok; if (ok) { n++; }
        });
        if (rodape) { rodape.textContent = t ? "Mostrando " + n + " de " + linhas.length : textoRodape; }
    });

    // Ordenar pelo cabeçalho: datas dd/mm/aaaa e números entendidos como tal.
    function chave(v) {
        var d = /^(\d{2})\/(\d{2})\/(\d{4})/.exec(v);
        if (d) { return d[3] + d[2] + d[1]; }
        var n = v.replace(/[^\d,.-]/g, "").replace(/\./g, "").replace(",", ".");
        return n !== "" && !isNaN(n) && /^\s*[\d.,-]+/.test(v) ? parseFloat(n) : v.toLowerCase();
    }
    var ordem = { col: -1, asc: true };
    tabela.querySelectorAll("thead button").forEach(function (b) {
        b.addEventListener("click", function () {
            var c = +b.dataset.col;
            ordem.asc = ordem.col === c ? !ordem.asc : true; ordem.col = c;
            linhas.sort(function (x, y) {
                var a = chave(x.cells[c].textContent), z = chave(y.cells[c].textContent);
                return (a > z ? 1 : a < z ? -1 : 0) * (ordem.asc ? 1 : -1);
            });
            linhas.forEach(function (tr) { corpo.appendChild(tr); });
            tabela.querySelectorAll("thead th").forEach(function (th, i) {
                th.setAttribute("aria-sort", i === c ? (ordem.asc ? "ascending" : "descending") : "none");
            });
        });
    });
})();
