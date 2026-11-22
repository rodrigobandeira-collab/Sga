document.addEventListener('DOMContentLoaded', () => {

    // ======================
    // Abas de status
    // ======================
    const tabs = document.querySelectorAll('.tab');
    const cards = document.querySelectorAll('.card');

    tabs.forEach(tab => {
        tab.addEventListener('click', () => {
            tabs.forEach(t => t.classList.remove('active'));
            tab.classList.add('active');
            const statusID = tab.dataset.status;
            cards.forEach(card => {
                card.style.display = (card.dataset.status === statusID) ? 'block' : 'none';
            });
        });
    });

    // Inicializa mostrando apenas os do primeiro status
    if (tabs.length > 0) {
        const firstStatus = tabs[0].dataset.status;
        cards.forEach(card => {
            if (card.dataset.status !== firstStatus) card.style.display = 'none';
        });
    }

    // ======================
    // Modal de status
    // ======================
    const modal = document.getElementById('modalStatus');
    const selectStatus = document.getElementById('selectStatus');
    let currentAutorizacaoID = null;

    // Fallback: a lista que vale vem da API de regras, logo abaixo.
    let statusList = [
        { id: 4, nome: 'Documentação' },
        { id: 5, nome: 'Pré Autorização' },
        { id: 6, nome: 'Em Analise' },
        { id: 7, nome: 'Pendente' },
        { id: 8, nome: 'Exigência' },
        { id: 9, nome: 'Autorizada' },
        { id: 10, nome: 'Autorizada Parcialmente' },
        { id: 11, nome: 'Negada' },
        { id: 12, nome: 'Liberada' },
        { id: 13, nome: 'Revalidação' },
        { id: 14, nome: 'Cirurgia Agendada' },
        { id: 15, nome: 'Cirurgia Realizada' },
        { id: 16, nome: 'Cirurgia Cancelada' },
        { id: 17, nome: 'Não Realizará' },
        { id: 18, nome: 'Faltou' },
        { id: 19, nome: 'Revalidado' },
        { id: 20, nome: 'Cirurgia Confirmada' },
        { id: 21, nome: 'Pendencia Resolvida' },
        { id: 22, nome: 'Aguardando Autorização - Unimed' },
        { id: 23, nome: 'Aguardando Pagamento - Particular' },
        { id: 24, nome: 'Desistência' }
    ];


    // Regras carregadas da API (Configurações > Fluxo de Status)
    let regrasTransicao = {
        4: [5, 12, 22, 23], 5: [6, 4], 6: [8, 9, 10, 11], 7: [5], 8: [7], 9: [12], 10: [12],
        12: [13, 14, 24], 13: [6,19], 17: [4], 21: [4], 11: [5]
    };
    fetch("/configuracoes/fluxo_status/regras").then(r => r.json()).then(data => {
        if (data.success && data.regras && Object.keys(data.regras).length > 0) regrasTransicao = data.regras;
        if (data.success && Array.isArray(data.status) && data.status.length) statusList = data.status;
    }).catch(() => {});

    // Abre modal de status
    function abrirModalStatus(autorizacaoID, statusAtualID) {
        currentAutorizacaoID = autorizacaoID;
        modal.style.display = 'flex';

        const permitidos = regrasTransicao[statusAtualID] || [];
        const options = statusList.filter(s => permitidos.includes(s.id));

        selectStatus.innerHTML = '';
        if (options.length === 0) {
            const opt = document.createElement('option');
            opt.value = '';
            opt.textContent = 'Nenhuma ação disponível';
            selectStatus.appendChild(opt);
        } else {
            options.forEach(s => {
                const opt = document.createElement('option');
                opt.value = s.id;
                opt.textContent = s.nome;
                selectStatus.appendChild(opt);
            });
        }
    }

    // Fecha modal
    function fecharModal() {
        modal.style.display = 'none';
        currentAutorizacaoID = null;
    }

    document.getElementById('btnCancelStatus').addEventListener('click', fecharModal);

    // ======================
    // Confirmar transição de status
    // ======================
    document.getElementById('btnConfirmStatus').addEventListener('click', () => {
        if (!currentAutorizacaoID) return;

        const statusID = parseInt(selectStatus.value);
        const btn = document.querySelector(`.btn-status[data-autorizacao="${currentAutorizacaoID}"]`);
        const statusAtualID = parseInt(btn?.dataset.status || 0);

        // ✅ Caso especial: Liberada (12) → Agendar Cirurgia (14)
        if (statusAtualID === 12 && statusID === 14) {
            fecharModal();

            // 🔹 Captura o número da solicitação do botão
            const solicitacaoID = btn?.dataset?.solicitacao;

            console.log("🟢 AutorizacaoID:", currentAutorizacaoID);
            console.log("🟢 SolicitacaoID:", solicitacaoID);

            if (!solicitacaoID) {
                alert("❌ Solicitação não encontrada para esta autorização.");
                return;
            }

            // ✅ Redireciona corretamente com ambos os parâmetros
            window.location.href = SGA_URL(`/cirurgia/agendar/${solicitacaoID}?autorizacao=${currentAutorizacaoID}`);
            return;
        }

        // Fluxo normal → envia POST para alterar status
        const form = document.createElement('form');
        form.method = 'POST';
        form.action = '/alterar_status';

        const inputAut = document.createElement('input');
        inputAut.type = 'hidden';
        inputAut.name = 'AutorizacaoID';
        inputAut.value = currentAutorizacaoID;
        form.appendChild(inputAut);

        const inputStatus = document.createElement('input');
        inputStatus.type = 'hidden';
        inputStatus.name = 'StatusID';
        inputStatus.value = statusID;
        form.appendChild(inputStatus);

        document.body.appendChild(form);
        form.submit();
    });

    // ======================
    // Botões de status
    // ======================
    document.querySelectorAll('.btn-status').forEach(btn => {
        btn.addEventListener('click', function () {
            const autorizacaoID = this.dataset.autorizacao;
            const statusAtualID = parseInt(this.dataset.status);
            abrirModalStatus(autorizacaoID, statusAtualID);
        });
    });

    // ======================
    // Botões de anexar
    // ======================
    document.querySelectorAll('.btn-anexar').forEach(btn => {
        btn.addEventListener('click', function () {
            const autorizacaoID = this.dataset.autorizacao;
            abrirModalAnexar(autorizacaoID);
        });
    });

});
