// ======================
// Variáveis globais
// ======================
let currentAutorizacaoID = null;
let currentSolicitacaoID = null;
let currentPacienteID = null;

const fetchUrl = '/visualizar_anexos';
const postUrl = '/anexar_documentos_v2';
const AUTORIZACAO_URL = '/alterar_status'; // Ajuste conforme necessário

// ======================
// DOMContentLoaded principal
// ======================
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

    if (tabs.length > 0) {
        const firstStatus = tabs[0].dataset.status;
        cards.forEach(card => {
            if (card.dataset.status !== firstStatus) card.style.display = 'none';
        });
    }

    // ======================
    // Modal de status
    // ======================
    const modalStatus = document.getElementById('modalStatus');
    const selectStatus = document.getElementById('selectStatus');

    const statusList = [
        { id: 1, nome: 'Solicitada' },
        { id: 2, nome: 'Solicitação Agendada' },
        { id: 3, nome: 'Solicitação Reagendada' },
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
        { id: 14, nome: 'Agendar Cirurgia' },
        { id: 15, nome: 'Cirurgia Realizada' },
        { id: 16, nome: 'Cirurgia Cancelada' }
    ];

    let regrasTransicao = {
        4: [5], 5: [6], 6: [8, 9, 10, 11], 7: [5], 8: [7], 9: [10, 12], 10: [12],
        12: [13, 14], 13: [4], 11: [5]
    };
    fetch("/configuracoes/fluxo_status/regras").then(r => r.json()).then(data => {
        if (data.success && data.regras && Object.keys(data.regras).length > 0) regrasTransicao = data.regras;
    }).catch(() => {});

    function abrirModalStatus(autorizacaoID, statusAtualID) {
        currentAutorizacaoID = autorizacaoID;
        modalStatus.style.display = 'flex';

        const permitidos = regrasTransicao[statusAtualID] || [];
        const options = statusList.filter(s => permitidos.includes(s.id));

        selectStatus.innerHTML = '';
        if (options.length === 0) {
            const option = document.createElement('option');
            option.value = '';
            option.textContent = 'Nenhuma ação disponível';
            selectStatus.appendChild(option);
        } else {
            options.forEach(s => {
                const option = document.createElement('option');
                option.value = s.id;
                option.textContent = s.nome;
                selectStatus.appendChild(option);
            });
        }
    }

    function fecharModalStatus() {
        modalStatus.style.display = 'none';
        currentAutorizacaoID = null;
    }

    document.getElementById('btnCancelStatus').addEventListener('click', fecharModalStatus);

    document.getElementById('btnConfirmStatus').addEventListener('click', () => {
        if (!currentAutorizacaoID) return;

        const statusID = parseInt(selectStatus.value);
        const btn = document.querySelector(`.btn-status[data-autorizacao="${currentAutorizacaoID}"]`);
        const statusAtualID = parseInt(btn?.dataset.status || 0);

        // ======================
        // 🚀 Caso especial: Liberada → Agendar Cirurgia
        // ======================
        if (statusAtualID === 12 && statusID === 14) {
            fecharModalStatus();

            const solicitacaoID = btn?.dataset?.solicitacao;

            console.log("🟢 AutorizacaoID:", currentAutorizacaoID);
            console.log("🟢 SolicitacaoID:", solicitacaoID);

            if (!solicitacaoID) {
                alert("❌ Solicitação não encontrada para esta autorização.");
                return;
            }

            // ✅ Redireciona corretamente com ambos os IDs
            window.location.href = SGA_URL(`/cirurgia/agendar/${solicitacaoID}?autorizacao=${currentAutorizacaoID}`);
            return;
        }

        // ======================
        // Fluxo normal de alteração de status
        // ======================
        const form = document.createElement('form');
        form.method = 'POST';
        form.action = AUTORIZACAO_URL;

        form.appendChild(Object.assign(document.createElement('input'), {
            type: 'hidden',
            name: 'AutorizacaoID',
            value: currentAutorizacaoID
        }));

        form.appendChild(Object.assign(document.createElement('input'), {
            type: 'hidden',
            name: 'StatusID',
            value: statusID
        }));

        document.body.appendChild(form);
        form.submit();
    });

    document.querySelectorAll('.btn-status').forEach(btn => {
        btn.addEventListener('click', function () {
            const autorizacaoID = this.dataset.autorizacao;
            const statusAtualID = parseInt(this.dataset.status);
            abrirModalStatus(autorizacaoID, statusAtualID);
        });
    });

    // ======================
    // Modal de anexos
    // ======================
    function abrirModalAnexar(solicitacaoID, pacienteNome) {
        const modalEl = document.getElementById('modalAnexar');
        if (!modalEl) return;
        modalEl.style.display = 'flex';

        const titulo = document.getElementById('modalAnexarTitulo');
        if (titulo) titulo.textContent = `Anexar Documentos de ${pacienteNome || ''}`;

        const anexosContainer = document.getElementById('anexosContainer');
        anexosContainer.innerHTML = 'Carregando anexos...';

        const params = new URLSearchParams({ solicitacao_id: solicitacaoID, modal: '1' });

        fetch(`${fetchUrl}?${params.toString()}`)
            .then(res => res.json())
            .then(data => {
                anexosContainer.innerHTML = '';
                if (!data || !data.arquivos) {
                    anexosContainer.innerHTML = '<p style="color:red;">Erro ao carregar anexos</p>';
                    return;
                }

                currentSolicitacaoID = data.solicitacao_id;
                currentPacienteID = data.paciente_id;

                atualizarContagemAnexos(currentSolicitacaoID, data.arquivos.length);

                if (data.arquivos.length > 0) {
                    data.arquivos.forEach((fileName, index) => {
                        const link = document.createElement('a');
                        link.href = `/uploads/${currentPacienteID}/${currentSolicitacaoID}/${fileName}`;
                        link.textContent = `${index + 1}. ${fileName}`;
                        link.target = "_blank";
                        link.style.display = 'block';
                        link.style.marginBottom = '5px';
                        anexosContainer.appendChild(link);
                    });
                } else {
                    const p = document.createElement('p');
                    p.textContent = 'Nenhum arquivo anexado';
                    p.style.color = '#888';
                    anexosContainer.appendChild(p);
                }
            })
            .catch(err => {
                console.error('Erro ao carregar arquivos:', err);
                anexosContainer.innerHTML = '<p style="color:red;">Erro ao carregar anexos</p>';
            });
    }

    function atualizarContagemAnexos(solicitacaoID, quantidade) {
        document.querySelectorAll(`.btn-anexar, .btn-anexo-verde`).forEach(btn => {
            const btnSolicitacaoID = btn.getAttribute('onclick')?.match(/'(\d+)'/)?.[1] || btn.dataset.solicitacao;
            if (btnSolicitacaoID == solicitacaoID) {
                const span = btn.querySelector('.qtd-anexos');
                if (span) span.textContent = quantidade;
            }
        });
    }

    function carregarContagemAnexos() {
        document.querySelectorAll('.btn-anexar, .btn-anexo-verde').forEach(btn => {
            const solicitacaoID = btn.getAttribute('onclick')?.match(/'(\d+)'/)?.[1] || btn.dataset.solicitacao;
            if (!solicitacaoID) return;
            const params = new URLSearchParams({ solicitacao_id: solicitacaoID, modal: '1' });
            fetch(`${fetchUrl}?${params.toString()}`)
                .then(res => res.json())
                .then(data => {
                    if (data && data.arquivos) {
                        atualizarContagemAnexos(solicitacaoID, data.arquivos.length);
                    }
                })
                .catch(err => console.warn('Erro ao carregar contagem:', err));
        });
    }

    function enviarArquivos() {
        const arquivosInput = document.getElementById('arquivos');
        if (!arquivosInput || arquivosInput.files.length === 0) {
            alert('Selecione ao menos um arquivo.');
            return;
        }

        const formData = new FormData();
        formData.append('SolicitacaoID', currentSolicitacaoID);
        formData.append('PacienteID', currentPacienteID);
        Array.from(arquivosInput.files).forEach(file => formData.append('arquivos', file));

        fetch(postUrl, { method: 'POST', body: formData })
            .then(res => res.json())
            .then(resp => {
                if (resp.status === 'ok') {
                    alert(resp.msg);
                    arquivosInput.value = '';
                    abrirModalAnexar(currentSolicitacaoID);
                } else {
                    alert(resp.msg || 'Erro ao enviar arquivos');
                }
            })
            .catch(err => {
                console.error('Erro ao enviar arquivos:', err);
                alert('Erro ao enviar arquivos.');
            });
    }

    document.querySelectorAll('.btn-anexar').forEach(btn => {
        btn.addEventListener('click', function () {
            const solicitacaoID = this.dataset.solicitacao;
            const pacienteNome = this.dataset.pacienteNome;
            abrirModalAnexar(solicitacaoID, pacienteNome);
        });
    });

    const enviarBtn = document.getElementById('enviarBtn');
    if (enviarBtn) enviarBtn.addEventListener('click', enviarArquivos);

    carregarContagemAnexos();

    document.addEventListener('click', (e) => {
        const modalEl = document.getElementById('modalAnexar');
        if (!modalEl) return;
        if (e.target.id === 'fecharBtn' || e.target === modalEl) {
            modalEl.style.display = 'none';
        }
    });

});
