(function () {
    async function abrirModalVincularRequisicao(solicitacaoID) {
        const modal = document.getElementById("modalVincularRequisicao");
        const solicitacaoInput = document.getElementById("modalRequisicaoSolicitacaoID");
        const reqNumInput = document.getElementById("modalRequisicaoReqNum");
        const resultContainer = document.getElementById("reqResultContainer");
        const reqError = document.getElementById("reqError");
        const btnConfirmar = document.getElementById("btnConfirmarVincularRequisicao");
        const vinculadaAtual = document.getElementById("reqVinculadaAtual");
        const vinculadaCod = document.getElementById("reqVinculadaCod");
        const vinculadaStatus = document.getElementById("reqVinculadaStatus");
        const vinculadaDatas = document.getElementById("reqVinculadaDatas");
        const vinculadaProdutos = document.getElementById("reqVinculadaProdutos");
        const vinculadaObs = document.getElementById("reqVinculadaObs");
        const separador = document.getElementById("reqSeparador");
        const btnDesvincular = document.getElementById("btnDesvincularRequisicao");
        const buscaLabel = document.getElementById("reqBuscaLabel");

        solicitacaoInput.value = solicitacaoID;
        reqNumInput.value = "";
        resultContainer.style.display = "none";
        reqError.style.display = "none";
        btnConfirmar.disabled = true;
        _ultimaRequisicaoData = null;
        vinculadaAtual.style.display = "none";
        if (vinculadaProdutos) { vinculadaProdutos.innerHTML = ""; vinculadaProdutos.style.display = "none"; }
        if (vinculadaObs) { vinculadaObs.textContent = ""; vinculadaObs.style.display = "none"; }
        separador.style.display = "none";
        btnDesvincular.style.display = "none";
        if (buscaLabel) buscaLabel.textContent = "Código da requisição";

        if (solicitacaoID) {
            try {
                const resp = await fetch(`/requisicao_vinculada?solicitacao_id=${encodeURIComponent(solicitacaoID)}`);
                const data = await resp.json();
                if (data.vinculada) {
                    vinculadaAtual.style.display = "block";
                    vinculadaAtual.className = "req-vinculada-atual " + (data.atendida ? "" : "aberto");
                    vinculadaCod.textContent = "Requisição nº " + (data.REQ_Num || "-");
                    vinculadaStatus.textContent = data.atendida ? "✓ Atendida" : "⏳ Em aberto";
                    const fmtDate = (d) => d ? String(d).split(" ")[0] : "";
                    vinculadaDatas.textContent = [
                        data.dt_requisicao ? "Data requisição: " + fmtDate(data.dt_requisicao) : null,
                        data.dt_atendimento ? "Data atendimento: " + fmtDate(data.dt_atendimento) : null,
                        "Tempo: " + (data.tempo_dias || 0) + " dia(s)",
                        (data.usuario_req || "").trim() ? "Usuário: " + (data.usuario_req || "").trim() : null
                    ].filter(Boolean).join(" | ");
                    if (vinculadaProdutos) {
                        const prods = data.produtos || [];
                        vinculadaProdutos.style.display = prods.length ? "block" : "none";
                        vinculadaProdutos.innerHTML = prods.length
                            ? '<div class="req-produtos-titulo">Produtos</div>' + prods.map(p => {
                                const cd = escapeHtml(String(p.CD_Produto || "").trim());
                                const ds = escapeHtml(String(p.DS_Produto || "").trim());
                                const txt = cd && ds ? cd + " – " + ds : (cd || ds || "-");
                                return '<div class="req-produto-item">' + txt + '</div>';
                            }).join("")
                            : "";
                    }
                    if (vinculadaObs) {
                        const obs = (data.req_obs || "").toString().trim();
                        vinculadaObs.style.display = obs ? "block" : "none";
                        vinculadaObs.textContent = obs ? "Obs: " + obs : "";
                    }
                    separador.style.display = "block";
                    btnDesvincular.style.display = "inline-block";
                    if (buscaLabel) buscaLabel.textContent = "Buscar e vincular outra requisição";
                } else if (buscaLabel) {
                    buscaLabel.textContent = "Código da requisição";
                }
            } catch (e) { /* ignora erro ao carregar vinculada */ }
        }

        if (typeof bootstrap !== "undefined" && bootstrap.Modal) {
            const m = new bootstrap.Modal(modal);
            m.show();
        } else {
            modal.classList.add("show");
        }
    }

    let _ultimaRequisicaoData = null;

    document.getElementById("btnBuscarRequisicao")?.addEventListener("click", async function () {
        const reqNum = document.getElementById("modalRequisicaoReqNum")?.value?.trim();
        const resultContainer = document.getElementById("reqResultContainer");
        const resultStatus = document.getElementById("reqResultStatus");
        const resultTempo = document.getElementById("reqResultTempo");
        const resultProdutos = document.getElementById("reqResultProdutos");
        const resultObs = document.getElementById("reqResultObs");
        const reqError = document.getElementById("reqError");
        const btnConfirmar = document.getElementById("btnConfirmarVincularRequisicao");

        resultContainer.style.display = "none";
        reqError.style.display = "none";
        btnConfirmar.disabled = true;
        _ultimaRequisicaoData = null;

        if (!reqNum) {
            reqError.textContent = "Informe o código da requisição.";
            reqError.style.display = "block";
            return;
        }

        try {
            const resp = await fetch(`/buscar_requisicao?req_num=${encodeURIComponent(reqNum)}`);
            const data = await resp.json();

            if (!resp.ok) {
                reqError.textContent = data.error || "Erro ao buscar requisição.";
                reqError.style.display = "block";
                return;
            }

            _ultimaRequisicaoData = data;
            resultContainer.className = "req-result " + (data.atendida ? "atendida" : "aberto");
            resultStatus.textContent = data.atendida ? "✓ Atendida" : "⏳ Em aberto";
            resultTempo.textContent = `Tempo: ${data.tempo_dias} dia(s)` + ((data.usuario_req || "").trim() ? ` | Usuário: ${escapeHtml(String(data.usuario_req || "").trim())}` : "");
            resultProdutos.innerHTML = (data.produtos || []).map(p => `<div>${escapeHtml(String(p.CD_Produto || ""))} - ${escapeHtml(String(p.DS_Produto || ""))}</div>`).join("") || "-";
            if (resultObs) resultObs.textContent = data.req_obs ? `Obs: ${data.req_obs}` : "";
            resultContainer.style.display = "block";
            resultContainer.dataset.reqData = data.dt_requisicao || "";
            resultContainer.dataset.reqDtAtend = data.dt_atendimento || "";
            btnConfirmar.disabled = false;
        } catch (e) {
            reqError.textContent = "Erro ao buscar requisição.";
            reqError.style.display = "block";
        }
    });

    document.getElementById("modalRequisicaoReqNum")?.addEventListener("keydown", function (e) {
        if (e.key === "Enter") {
            e.preventDefault();
            document.getElementById("btnBuscarRequisicao")?.click();
        }
    });

    document.getElementById("btnDesvincularRequisicao")?.addEventListener("click", async function () {
        const solicitacaoID = document.getElementById("modalRequisicaoSolicitacaoID")?.value;
        if (!solicitacaoID) return;
        if (!await confirmar("Desvincular a requisição desta solicitação?")) return;
        const btn = this;
        btn.disabled = true;
        try {
            const resp = await fetch("/desvincular_requisicao", {
                method: "POST",
                headers: { "Content-Type": "application/json", "X-Requested-With": "XMLHttpRequest" },
                body: JSON.stringify({ SolicitacaoID: solicitacaoID })
            });
            const data = await resp.json();
            if (data.success) {
                if (typeof bootstrap !== "undefined" && bootstrap.Modal) {
                    bootstrap.Modal.getInstance(document.getElementById("modalVincularRequisicao"))?.hide();
                }
                alert(data.msg || "Desvinculado com sucesso.");
                if (typeof window.carregarContadores === "function") window.carregarContadores();
            } else {
                alert(data.msg || "Erro ao desvincular.");
            }
        } catch (e) {
            alert("Erro ao desvincular.");
        } finally {
            btn.disabled = false;
        }
    });

    function escapeHtml(s) {
        const div = document.createElement("div");
        div.textContent = s;
        return div.innerHTML;
    }

    document.getElementById("btnConfirmarVincularRequisicao")?.addEventListener("click", async function () {
        const solicitacaoID = document.getElementById("modalRequisicaoSolicitacaoID")?.value;
        const reqNum = document.getElementById("modalRequisicaoReqNum")?.value?.trim();
        const resultContainer = document.getElementById("reqResultContainer");
        const btnConfirmar = document.getElementById("btnConfirmarVincularRequisicao");

        if (!solicitacaoID || !reqNum) return;
        btnConfirmar.disabled = true;

        const payload = {
            SolicitacaoID: solicitacaoID,
            REQ_Num: reqNum,
            REQ_Data: resultContainer.dataset.reqData || null,
            REQ_DtAtend: resultContainer.dataset.reqDtAtend || null
        };
        if (_ultimaRequisicaoData) {
            payload.REQ_Obs = _ultimaRequisicaoData.req_obs || null;
            payload.REQ_Produtos = _ultimaRequisicaoData.produtos || null;
            payload.usuario_req = _ultimaRequisicaoData.usuario_req || null;
        }

        try {
            const resp = await fetch("/vincular_requisicao", {
                method: "POST",
                headers: { "Content-Type": "application/json", "X-Requested-With": "XMLHttpRequest" },
                body: JSON.stringify(payload)
            });
            const data = await resp.json();
            if (data.success) {
                if (typeof bootstrap !== "undefined" && bootstrap.Modal) {
                    bootstrap.Modal.getInstance(document.getElementById("modalVincularRequisicao"))?.hide();
                }
                alert(data.msg || "Vinculado com sucesso!");
                if (typeof window.carregarContadores === "function") window.carregarContadores();
            } else {
                alert(data.msg || "Erro ao vincular.");
            }
        } catch (e) {
            alert("Erro ao vincular requisição.");
        } finally {
            btnConfirmar.disabled = false;
        }
    });

    function fecharModalVincularRequisicao() {
        const modal = document.getElementById("modalVincularRequisicao");
        if (!modal) return;
        if (typeof bootstrap !== "undefined" && bootstrap.Modal) {
            const inst = bootstrap.Modal.getInstance(modal);
            if (inst) inst.hide();
            else modal.classList.remove("show");
        } else {
            modal.classList.remove("show");
        }
    }

    document.querySelectorAll("#modalVincularRequisicao [data-bs-dismiss='modal'], #modalVincularRequisicao .btn-close-custom").forEach(function (btn) {
        btn.addEventListener("click", function (e) {
            e.preventDefault();
            fecharModalVincularRequisicao();
        });
    });

    window.abrirModalVincularRequisicao = abrirModalVincularRequisicao;
})();
