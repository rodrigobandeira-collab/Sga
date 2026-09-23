document.addEventListener('DOMContentLoaded', () => {

    // ======================
    // Modal de status SUS
    // NOTA: As abas são gerenciadas por autorizacao_sus.js, não aqui
    // ======================
    let modal = document.getElementById('modalStatus');
    let selectStatus = document.getElementById('selectStatus');
    let currentAutorizacaoID = null;
    
    // Verifica se os elementos existem
    if (!modal) {
        console.error('[MODAL-SUS] ⚠️ Modal #modalStatus não encontrado no DOM inicial');
    } else {
        console.log('[MODAL-SUS] ✅ Modal encontrado no DOM');
    }
    
    if (!selectStatus) {
        console.error('[MODAL-SUS] ⚠️ Select #selectStatus não encontrado no DOM inicial');
    } else {
        console.log('[MODAL-SUS] ✅ Select encontrado no DOM');
    }
    
    // Função para garantir que os elementos existem (útil após carregamento dinâmico)
    function garantirElementosModal() {
        if (!modal) {
            modal = document.getElementById('modalStatus');
        }
        if (!selectStatus) {
            selectStatus = document.getElementById('selectStatus');
        }
        return modal && selectStatus;
    }

    // Lista de status do fluxo SUS (sem Solicitação Agendada, com Cirurgia Cancelada)
    const statusList = [
        { id: 4, nome: 'Documentação' },
        { id: 5, nome: 'Pré-autorização' },
        { id: 11, nome: 'Negada' },
        { id: 9, nome: 'Autorizado' },
        { id: 25, nome: 'Aguardando Exames' },
        { id: 26, nome: 'Fila de Espera' },
        { id: 14, nome: 'Cirurgia Agendada' },
        { id: 16, nome: 'Cirurgia Cancelada' },
        { id: 20, nome: 'Confirmada' },
        { id: 15, nome: 'Realizada' }
    ];

    // Regras carregadas da API (Configurações > Fluxo de Status)
    let regrasTransicaoSUS = {
        4: [5], 5: [9, 25], 9: [26, 14], 25: [9, 26], 26: [14],
        14: [20, 16], 20: [15, 16], 16: [4], 11: [5]
    };
    fetch("/configuracoes/fluxo_status/regras").then(r => r.json()).then(data => {
        if (data.success && data.regras && Object.keys(data.regras).length > 0) regrasTransicaoSUS = data.regras;
    }).catch(() => {});

    // Abre modal de status
    function abrirModalStatus(autorizacaoID, statusAtualID) {
        // Garante que os elementos existem
        if (!garantirElementosModal()) {
            console.error('[MODAL-SUS] Modal ou selectStatus não encontrado no DOM');
            return;
        }
        
        console.log(`[MODAL-SUS] Abrindo modal - modal existe: ${!!modal}, selectStatus existe: ${!!selectStatus}`);
        console.log(`[MODAL-SUS] Modal antes: display=${modal.style.display}, visibility=${window.getComputedStyle(modal).visibility}`);
        
        currentAutorizacaoID = autorizacaoID;
        
        // IMPORTANTE: O CSS usa display: none !important, então precisamos usar a classe .show
        // Remove qualquer estilo inline que possa estar interferindo
        modal.removeAttribute('style');
        
        // Adiciona a classe 'show' que o CSS espera
        modal.classList.add('show');
        modal.classList.remove('hide');
        modal.setAttribute('aria-hidden', 'false');
        
        // Verifica se realmente foi aplicado
        setTimeout(() => {
            const computedStyle = window.getComputedStyle(modal);
            console.log(`[MODAL-SUS] Modal depois: display=${computedStyle.display}, visibility=${computedStyle.visibility}, opacity=${computedStyle.opacity}, zIndex=${computedStyle.zIndex}, tem classe show: ${modal.classList.contains('show')}`);
            
            // Se ainda não estiver visível, força via estilo inline com !important
            if (computedStyle.display === 'none') {
                console.warn('[MODAL-SUS] Modal ainda não visível após adicionar classe show, forçando via estilo inline...');
                modal.style.setProperty('display', 'flex', 'important');
                modal.style.setProperty('opacity', '1', 'important');
                modal.style.setProperty('visibility', 'visible', 'important');
            }
        }, 10);

        const permitidos = regrasTransicaoSUS[statusAtualID] || [];
        const options = statusList.filter(s => permitidos.includes(s.id));

        selectStatus.innerHTML = '';
        if (options.length === 0) {
            const opt = document.createElement('option');
            opt.value = '';
            opt.textContent = 'Nenhuma ação disponível';
            selectStatus.appendChild(opt);
            console.warn(`[MODAL-SUS] Nenhuma transição permitida do status ${statusAtualID}`);
        } else {
            options.forEach(s => {
                const opt = document.createElement('option');
                opt.value = s.id;
                opt.textContent = s.nome;
                selectStatus.appendChild(opt);
            });
            console.log(`[MODAL-SUS] Modal aberto para autorização ${autorizacaoID}, status atual: ${statusAtualID}, opções: ${options.map(o => o.nome).join(', ')}`);
        }
        
        // Força foco no select
        setTimeout(() => {
            if (selectStatus && options.length > 0) {
                selectStatus.focus();
            }
        }, 100);
    }

    // Fecha modal
    function fecharModal() {
        if (!modal) {
            garantirElementosModal();
            if (!modal) return;
        }
        
        // Remove a classe 'show' que o CSS espera
        modal.classList.remove('show');
        modal.classList.add('hide');
        modal.setAttribute('aria-hidden', 'true');
        // Remove estilos inline se houver
        modal.style.removeProperty('display');
        modal.style.removeProperty('opacity');
        modal.style.removeProperty('visibility');
        currentAutorizacaoID = null;
        console.log('[MODAL-SUS] Modal fechado');
    }

    const btnCancel = document.getElementById('btnCancelStatus');
    if (btnCancel) {
        btnCancel.addEventListener('click', fecharModal);
    }

    // ======================
    // Confirmar transição de status SUS
    // ======================
    const btnConfirm = document.getElementById('btnConfirmStatus');
    if (btnConfirm) {
        btnConfirm.addEventListener('click', () => {
            if (!currentAutorizacaoID) {
                console.warn('[MODAL-SUS] Tentativa de confirmar sem autorizacaoID');
                return;
            }

            const statusIDStr = selectStatus.value;
            const statusID = parseInt(statusIDStr);
            
            console.log(`[MODAL-SUS] Valor selecionado: "${statusIDStr}", convertido para int: ${statusID}`);
            
            if (!statusIDStr || statusIDStr === '' || !statusID || isNaN(statusID)) {
                alert('Por favor, selecione um status válido.');
                console.error(`[MODAL-SUS] Status inválido: "${statusIDStr}"`);
                return;
            }

            const btn = document.querySelector(`.btn-status[data-autorizacao="${currentAutorizacaoID}"]`);
            const statusAtualID = parseInt(btn?.dataset.status || 0);

            console.log(`[MODAL-SUS] Confirmando transição: autorização ${currentAutorizacaoID}, status ${statusAtualID} → ${statusID}`);

            // Caso especial: Cirurgia Agendada (14) → Confirmada (20) → pode redirecionar para agendamento
            if (statusAtualID === 14 && statusID === 20) {
                // Fluxo normal - apenas atualiza status
            }

            // Fluxo SUS → envia POST para /autorizacao_sus
            // IMPORTANTE: Preserva o status_id atual da aba para redirecionar corretamente
            const statusAtualAba = document.querySelector('.tab.active')?.dataset.status || null;
            
            const form = document.createElement('form');
            form.method = 'POST';
            // Adiciona status_id atual na URL para preservar a aba após redirecionamento
            const urlBase = '/autorizacao_sus';
            form.action = statusAtualAba ? `${urlBase}?status_id=${statusAtualAba}` : urlBase;
            form.style.display = 'none';

            const inputAut = document.createElement('input');
            inputAut.type = 'hidden';
            inputAut.name = 'AutorizacaoID';
            inputAut.value = String(currentAutorizacaoID);
            form.appendChild(inputAut);

            const inputStatus = document.createElement('input');
            inputStatus.type = 'hidden';
            inputStatus.name = 'StatusID';
            inputStatus.value = String(statusID);
            form.appendChild(inputStatus);
            
            // Adiciona status_id atual da aba como parâmetro para preservar após POST
            if (statusAtualAba) {
                const inputStatusAtual = document.createElement('input');
                inputStatusAtual.type = 'hidden';
                inputStatusAtual.name = 'status_id_atual';
                inputStatusAtual.value = String(statusAtualAba);
                form.appendChild(inputStatusAtual);
            }

            // Adiciona CSRF token se existir
            const csrfToken = document.querySelector('meta[name="csrf-token"]');
            if (csrfToken) {
                const inputCSRF = document.createElement('input');
                inputCSRF.type = 'hidden';
                inputCSRF.name = 'csrf_token';
                inputCSRF.value = csrfToken.getAttribute('content');
                form.appendChild(inputCSRF);
            }

            document.body.appendChild(form);
            
            console.log(`[MODAL-SUS] Formulário criado:`);
            console.log(`[MODAL-SUS] - action: ${form.action}`);
            console.log(`[MODAL-SUS] - method: ${form.method}`);
            console.log(`[MODAL-SUS] - AutorizacaoID: ${inputAut.value}`);
            console.log(`[MODAL-SUS] - StatusID: ${inputStatus.value}`);
            console.log(`[MODAL-SUS] - status_id_atual (aba): ${statusAtualAba || 'não encontrado'}`);
            console.log(`[MODAL-SUS] Enviando formulário...`);
            
            // Fecha o modal antes de enviar
            fecharModal();
            
            // Envia o formulário normalmente - o backend vai redirecionar preservando o status_id
            // O status_id_atual já está no formulário e será usado pelo backend
            try {
                form.submit();
            } catch (e) {
                console.error('[MODAL-SUS] Erro ao enviar formulário:', e);
                alert('Erro ao enviar formulário. Por favor, tente novamente.');
            }
        });
    } else {
        console.error('[MODAL-SUS] Botão btnConfirmStatus não encontrado');
    }

    // ======================
    // Função para vincular eventos dos botões (chamada após carregar cards dinamicamente)
    // ======================
    function bindCardEvents() {
        // Remove listeners antigos para evitar duplicação
        const botoes = document.querySelectorAll('.btn-status:not([data-bound])');
        console.log(`[MODAL-SUS] bindCardEvents: encontrados ${botoes.length} botões .btn-status não vinculados`);
        
        if (botoes.length === 0) {
            console.log(`[MODAL-SUS] Nenhum botão novo para vincular`);
            return;
        }
        
        botoes.forEach((btn, index) => {
            // Marca o botão como vinculado para evitar duplicação
            btn.setAttribute('data-bound', 'true');
            
            // Adiciona listener ao botão
            btn.addEventListener('click', function (e) {
                e.preventDefault();
                e.stopPropagation();
                
                const autorizacaoID = this.dataset.autorizacao;
                const statusAtualID = parseInt(this.dataset.status);
                
                if (!autorizacaoID) {
                    console.warn(`[MODAL-SUS] Botão ${index} sem autorizacaoID:`, this);
                    console.warn(`[MODAL-SUS] dataset completo:`, this.dataset);
                    return;
                }
                
                console.log(`[MODAL-SUS] ✅ Botão ${index} clicado: autorização ${autorizacaoID}, status atual: ${statusAtualID}`);
                abrirModalStatus(autorizacaoID, statusAtualID);
            });
        });
        
        console.log(`[MODAL-SUS] ✅ Eventos vinculados a ${botoes.length} botões .btn-status`);
    }

    // Vincula eventos inicialmente
    bindCardEvents();

    // Disponibiliza função globalmente para ser chamada após carregar cards dinamicamente
    window.bindCardEvents = bindCardEvents;

    // Fecha modal ao clicar fora
    window.addEventListener('click', (e) => {
        if (e.target === modal) {
            fecharModal();
        }
    });

});
