/* Nº do pedido / da autorização: só números (pedido do hospital, 22/11/2026). Mesma regra de
   app/utils/operadora.py:somente_numero — texto colado do portal vira o número; sem letras, ficam os dígitos. */
if (!window.soNumeroOperadora) {
  window.soNumeroOperadora = function (valor, autorizacao) {
    var s = String(valor || "").trim();
    if (!s) { return ""; }
    if (!/[A-Za-zÀ-ÿ]/.test(s)) { return s.replace(/\D/g, "").slice(0, 60); }
    if (autorizacao) { var m = /senha\D{0,40}?(\d{4,})/i.exec(s); if (m) { return m[1]; } }
    var n = /\d{5,}/.exec(s);
    return n ? n[0] : "";
  };
  document.addEventListener("input", function (ev) {
    var el = ev.target;
    if (!el || !el.classList || !el.classList.contains("js-so-numero")) { return; }
    var limpo = window.soNumeroOperadora(el.value, el.dataset.campo === "autorizacao");
    if (limpo !== el.value) { el.value = limpo; }
  });
}

document.addEventListener('DOMContentLoaded', () => {

    // ======================
    // Detectar rota correta (orientador, sus_orientador ou padrão)
    // ======================
    let AUTORIZACAO_URL = '/autorizacao';
    if (window.location.pathname.includes('sus_orientador')) {
        AUTORIZACAO_URL = '/autorizacao_sus_orientador';
    } else if (window.location.pathname.includes('orientador')) {
        AUTORIZACAO_URL = '/autorizacao_orientador';
    }
    // Telas que reusam a listagem com rota própria (ex.: Etapas do painel)
    // dizem para onde o formulário de status vai.
    if (window.AUTORIZACAO_POST_URL) {
        AUTORIZACAO_URL = window.AUTORIZACAO_POST_URL;
    }

    // ======================
    // Abas de status
    // ======================
    // NOTA: Na página autorizacao_orientador, as abas são gerenciadas por autorizacao_orientador.js
    // Este código só funciona em outras páginas que não usam carregamento dinâmico
    // Filtro de abas no cliente: só faz sentido quando a página traz TODOS os
    // status de uma vez. Nas telas em que o servidor já filtra por etapa
    // (window.SERVER_TABS), ele esconderia tudo — os cards nem carregam o
    // data-status que este código compara, porque a lista já vem filtrada.
    if (!window.SERVER_TABS && !window.location.pathname.includes('orientador')) {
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

        // ======================
        // Inicialização da aba ativa
        // ======================
        if (tabs.length > 0) {
            const initialStatus = tabs[0].dataset.status;
            const tab = document.querySelector(`.tab[data-status="${initialStatus}"]`);
            if (tab) {
                tabs.forEach(t => t.classList.remove('active'));
                tab.classList.add('active');
            }

            cards.forEach(card => {
                card.style.display = (card.dataset.status === initialStatus) ? 'block' : 'none';
            });
        }
    }

    // ======================
    // Modal de status
    // ======================
    const modal = document.getElementById('modalStatus');
    const selectStatus = document.getElementById('selectStatus');
    let currentAutorizacaoID = null;

    console.log(`[MODAL-ORIENTACAO] Inicializando modal`);
    console.log(`[MODAL-ORIENTACAO] Modal encontrado: ${!!modal}, Select encontrado: ${!!selectStatus}`);
    console.log(`[MODAL-ORIENTACAO] AUTORIZACAO_URL detectado: ${AUTORIZACAO_URL}`);
    console.log(`[MODAL-ORIENTACAO] Pathname: ${window.location.pathname}`);

    // Garante que o modal está fechado ao inicializar
    if (modal) {
        modal.style.display = 'none';
        modal.classList.remove('show');
        console.log(`[MODAL-ORIENTACAO] ✅ Modal inicializado e fechado`);
    } else {
        console.error(`[MODAL-ORIENTACAO] ❌ Modal não encontrado no DOM!`);
    }
    
    if (!selectStatus) {
        console.error(`[MODAL-ORIENTACAO] ❌ SelectStatus não encontrado no DOM!`);
    }

    // Só fallback: a lista que vale vem de /configuracoes/fluxo_status/regras,
    // senão etapa criada em Configurações (28+) nunca aparecia como destino.
    let statusList = [
        { id: 1, nome: 'Solicitação Recebida' },
        { id: 2, nome: 'Agendada com Orientador' },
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
        { id: 24, nome: 'Desistência' },
        { id: 25, nome: 'Aguardando Exames' },
        { id: 26, nome: 'Fila de Espera' }
    ];

    // Detectar se é página SUS para aplicar regras específicas
    const isSusPage = window.location.pathname.includes('sus_orientador') || window.location.pathname.includes('autorizacao_sus');
    
    // Regras carregadas da API (configurações > Fluxo de Status), fallback se falhar
    let regrasTransicao = isSusPage ? {
        1: [4], 4: [6, 9], 6: [9, 11], 9: [12, 25, 26], 12: [14], 25: [12], 26: [12],
        14: [20, 16], 20: [15, 16], 16: [4], 11: [5]
    } : {
        2: [4, 5], 4: [5,12,22,23], 5: [6, 4], 6: [8, 9, 10, 11], 7: [5], 8: [7],
        9: [10, 12], 10: [12], 11: [5, 24], 12: [13, 14,24, 25, 26], 13: [6,19],
        14: [15, 20], 15: [], 16: [12, 5, 13], 17: [4], 19: [12], 20: [15], 21: [4],
        22: [5,24], 23: [12,24], 24: [4], 25: [12, 14], 26: [12, 14]
    };
    // ======================
    // Nº do pedido / da autorização na operadora (app/utils/operadora.py)
    // ======================
    // Cada campo só aparece nas etapas configuradas em Configurações › Nº da
    // operadora ("Pede" ou "Obrigatório"); obrigatório não deixa enviar vazio.
    // O servidor confere de novo — isto é só para a pessoa não perder a viagem.
    let cfgOperadora = { pedido: { mostrar: [], obrigatorio: [] },
                         autorizacao: { mostrar: [], obrigatorio: [] } };
    const opBloco = (!isSusPage && modal) ? (function () {
        const corpo = modal.querySelector('.mst-corpo');
        if (!corpo) { return null; }
        const bloco = document.createElement('div');
        bloco.className = 'mst-operadora';
        bloco.innerHTML =
            '<div class="mst-op-campo" data-campo="pedido"><label class="mst-rotulo" for="mstNumPedido">Nº do pedido na operadora <span class="mst-obrig" data-op="pedido" hidden>*</span></label>' +
            '<input type="text" id="mstNumPedido" class="mst-select mst-input js-so-numero" data-campo="pedido" inputmode="numeric" maxlength="60" autocomplete="off" placeholder="Só o número"></div>' +
            '<div class="mst-op-campo" data-campo="autorizacao"><label class="mst-rotulo" for="mstNumAutorizacao">Nº da autorização <span class="mst-obrig" data-op="autorizacao" hidden>*</span></label>' +
            '<input type="text" id="mstNumAutorizacao" class="mst-select mst-input js-so-numero" data-campo="autorizacao" inputmode="numeric" maxlength="60" autocomplete="off" placeholder="Só o número"></div>' +
            '<p class="mst-op-erro" hidden></p>';
        const nota = corpo.querySelector('.mst-nota');
        corpo.insertBefore(bloco, nota || null);
        return bloco;
    })() : null;
    if (opBloco) {
        fetch('/operadora/exigencias').then(r => r.json()).then(d => {
            ['pedido', 'autorizacao'].forEach(k => {
                cfgOperadora[k] = { mostrar: (d[k] && d[k].mostrar) || [], obrigatorio: (d[k] && d[k].obrigatorio) || [] };
            });
            marcarObrigatoriosOperadora();
        }).catch(() => {});
        selectStatus && selectStatus.addEventListener('change', marcarObrigatoriosOperadora);
    }
    function marcarObrigatoriosOperadora() {
        if (!opBloco) { return; }
        const destino = parseInt(selectStatus && selectStatus.value);
        let algum = false;
        ['pedido', 'autorizacao'].forEach(k => {
            const mostra = cfgOperadora[k].mostrar.includes(destino);
            opBloco.querySelector(`.mst-op-campo[data-campo="${k}"]`).hidden = !mostra;
            opBloco.querySelector(`[data-op="${k}"]`).hidden = !cfgOperadora[k].obrigatorio.includes(destino);
            algum = algum || mostra;
        });
        opBloco.hidden = !algum;
        opBloco.querySelector('.mst-op-erro').hidden = true;
    }
    function preencherOperadora() {
        if (!opBloco) { return; }
        const sid = window.currentSolicitacaoID || '';
        const origem = sid ? document.querySelector(`.js-operadora[data-solicitacao="${sid}"]`) : null;
        document.getElementById('mstNumPedido').value = (origem && origem.dataset.pedido) || '';
        document.getElementById('mstNumAutorizacao').value = (origem && origem.dataset.autorizacao) || '';
        marcarObrigatoriosOperadora();
    }
    function faltaOperadora(destino) {
        if (!opBloco) { return null; }
        const faltam = [];
        if (cfgOperadora.pedido.obrigatorio.includes(destino) && !document.getElementById('mstNumPedido').value.trim()) {
            faltam.push('o nº do pedido na operadora');
        }
        if (cfgOperadora.autorizacao.obrigatorio.includes(destino) && !document.getElementById('mstNumAutorizacao').value.trim()) {
            faltam.push('o nº da autorização');
        }
        return faltam.length ? 'Para enviar para esta etapa, informe ' + faltam.join(' e ') + '.' : null;
    }

    // Fluxo Geral: passagens e nomes do workflow do NEOH (app/utils/fluxo_geral.py).
    fetch("/configuracoes/fluxo_status/regras" + (['geral', 'particular'].includes(window.SGC_FLUXO) ? "?fluxo=" + window.SGC_FLUXO : "")).then(r => r.json()).then(data => {
        if (data.success && data.regras && Object.keys(data.regras).length > 0) {
            regrasTransicao = data.regras;
            console.log("[MODAL-ORIENTACAO] Regras carregadas da API");
        }
        if (data.success && Array.isArray(data.status) && data.status.length) {
            statusList = data.status;
        }
    }).catch(() => {});

    // ======================
    // Abre o modal de mudança de status
    // ======================
    function abrirModalStatus(autorizacaoID, statusAtualID) {
        console.log(`[MODAL-ORIENTACAO] abrirModalStatus chamado: autorizacaoID=${autorizacaoID}, statusAtualID=${statusAtualID}`);
        console.log(`[MODAL-ORIENTACAO] Modal encontrado: ${!!modal}, Select encontrado: ${!!selectStatus}`);
        console.log(`[MODAL-ORIENTACAO] AUTORIZACAO_URL: ${AUTORIZACAO_URL}`);
        
        if (!modal || !selectStatus) {
            console.error('[MODAL-ORIENTACAO] ❌ Modal ou select não encontrado');
            console.error(`[MODAL-ORIENTACAO] modal=${modal}, selectStatus=${selectStatus}`);
            return;
        }

        // Armazena o AutorizacaoID (pode ser vazio se for buscar pela SolicitaçãoID)
        currentAutorizacaoID = autorizacaoID || '';
        console.log(`[MODAL-ORIENTACAO] ✅ currentAutorizacaoID definido: ${currentAutorizacaoID || '(vazio - será buscado pela SolicitaçãoID)'}`);
        
        const permitidos = regrasTransicao[statusAtualID] || [];
        console.log(`[MODAL-ORIENTACAO] Status atual: ${statusAtualID}, Transições permitidas: ${permitidos}`);
        console.log(`[MODAL-ORIENTACAO] Página SUS detectada: ${isSusPage}, Regras aplicadas: ${isSusPage ? 'SUS' : 'Padrão'}`);
        
        // Cirurgia Agendada (14) não é destino manual: só o "Agendar cirurgia"
        // leva até lá, porque é ele que cria o aviso no MV. Na tela SUS o 12→14
        // já abre o agendamento (caso especial abaixo) e continua.
        const options = statusList.filter(s => permitidos.includes(s.id) && (isSusPage || s.id !== 14));
        console.log(`[MODAL-ORIENTACAO] Opções disponíveis: ${options.length}`);

        selectStatus.innerHTML = '';
        if (options.length === 0) {
            const opt = document.createElement('option');
            opt.value = '';
            opt.textContent = 'Nenhuma ação disponível';
            selectStatus.appendChild(opt);
            selectStatus.disabled = true;
            console.log(`[MODAL-ORIENTACAO] ⚠️ Nenhuma transição permitida para status ${statusAtualID}`);
        } else {
            selectStatus.disabled = false;
            options.forEach(s => {
                const opt = document.createElement('option');
                opt.value = s.id;
                opt.textContent = s.nome;
                selectStatus.appendChild(opt);
            });
            console.log(`[MODAL-ORIENTACAO] ✅ ${options.length} opções adicionadas ao select`);
        }

        preencherOperadora();

        // Mostra o modal
        modal.style.display = 'flex';
        modal.classList.add('show');
        console.log(`[MODAL-ORIENTACAO] ✅ Modal exibido`);
        
        // Foca no select para melhor UX
        setTimeout(() => {
            if (selectStatus && !selectStatus.disabled) {
                selectStatus.focus();
            }
        }, 100);
    }

    function fecharModal() {
        if (modal) {
            modal.style.display = 'none';
            modal.classList.remove('show');
        }
        currentAutorizacaoID = null;
    }

    // Fecha modal ao clicar no botão Cancelar
    const btnCancel = document.getElementById('btnCancelStatus');
    if (btnCancel) {
        btnCancel.addEventListener('click', fecharModal);
    }

    // Fecha modal ao clicar fora dele (no backdrop)
    if (modal) {
        modal.addEventListener('click', (e) => {
            // Se clicou diretamente no backdrop (não no conteúdo)
            if (e.target === modal) {
                fecharModal();
            }
        });
    }

    // Fecha modal ao pressionar ESC
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && modal && modal.style.display === 'flex') {
            fecharModal();
        }
    });

    // Garante que o modal está fechado ao carregar a página
    if (modal) {
        modal.style.display = 'none';
        modal.classList.remove('show');
    }

    // ======================
    // Confirmar mudança de status
    // ======================
    // "Não Realizará" (17) exige o motivo: o campo aparece só para essa etapa
    // e vai junto no formulário (MotivoNaoRealiza). O servidor também recusa sem.
    const NAO_REALIZARA = 17, PENDENTE = 7;
    const ROTULO_MOTIVO = { 17: 'Motivo de não realizar *', 7: 'Motivo da pendência *' };
    const DICA_MOTIVO = { 17: 'Ex.: paciente desistiu, sem condição clínica, operou em outro serviço…',
                          7: 'O que está faltando? Ex.: justificativa médica, exame, documento…' };
    const corpoStatus = document.querySelector('#modalStatus .mst-corpo');
    let blocoMotivo = null;
    if (corpoStatus && !document.getElementById('mstMotivoNR')) {
        blocoMotivo = document.createElement('div');
        blocoMotivo.id = 'mstMotivoNRBloco';
        blocoMotivo.hidden = true;
        blocoMotivo.innerHTML =
            '<label class="mst-rotulo" for="mstMotivoNR">Motivo de não realizar *</label>' +
            '<textarea id="mstMotivoNR" class="mst-area" maxlength="240" rows="3" ' +
            'placeholder="Ex.: paciente desistiu, sem condição clínica, operou em outro serviço…"></textarea>';
        corpoStatus.appendChild(blocoMotivo);
    }
    function ajustarMotivoNR() {
        const b = document.getElementById('mstMotivoNRBloco');
        if (!b || !selectStatus) return;
        const st = parseInt(selectStatus.value);
        b.hidden = !(st in ROTULO_MOTIVO);
        if (!b.hidden) {
            b.querySelector('label').textContent = ROTULO_MOTIVO[st];
            b.querySelector('textarea').placeholder = DICA_MOTIVO[st];
        }
    }
    if (selectStatus) {
        selectStatus.addEventListener('change', ajustarMotivoNR);
        // O modal abre com a etapa já escolhida: confere ao abrir também.
        new MutationObserver(ajustarMotivoNR).observe(selectStatus, { childList: true });
    }

    const btnConfirm = document.getElementById('btnConfirmStatus');
    if (btnConfirm) {
        btnConfirm.addEventListener('click', () => {
            const motivoNR = (document.getElementById('mstMotivoNR')?.value || '').trim();
            if (selectStatus && [NAO_REALIZARA, PENDENTE].includes(parseInt(selectStatus.value)) && !motivoNR) {
                ajustarMotivoNR();
                alert(parseInt(selectStatus.value) === PENDENTE
                      ? "Informe o motivo da pendência." : "Informe o motivo para marcar como 'Não Realizará'.");
                document.getElementById('mstMotivoNR')?.focus();
                return;
            }
            console.log(`[MODAL-ORIENTACAO] Botão Confirmar clicado`);
            console.log(`[MODAL-ORIENTACAO] currentAutorizacaoID: ${currentAutorizacaoID}`);
            console.log(`[MODAL-ORIENTACAO] selectStatus.value: ${selectStatus?.value}`);
            console.log(`[MODAL-ORIENTACAO] AUTORIZACAO_URL: ${AUTORIZACAO_URL}`);
            
            if (!currentAutorizacaoID || currentAutorizacaoID === "null") {
                console.error(`[MODAL-ORIENTACAO] ❌ ID da autorização inválido: ${currentAutorizacaoID}`);
                alert("❌ ID da autorização inválido.");
                fecharModal();
                return;
            }

            if (!selectStatus || !selectStatus.value) {
                console.error(`[MODAL-ORIENTACAO] ❌ Status não selecionado`);
                alert("❌ Selecione um status.");
                return;
            }

            const statusID = parseInt(selectStatus.value);
            if (!statusID || isNaN(statusID)) {
                console.error(`[MODAL-ORIENTACAO] ❌ Status inválido: ${selectStatus.value}`);
                alert("❌ Status inválido.");
                return;
            }

            const faltaOp = faltaOperadora(statusID);
            if (faltaOp) {
                const erro = opBloco.querySelector('.mst-op-erro');
                erro.textContent = faltaOp; erro.hidden = false;
                (cfgOperadora.pedido.obrigatorio.includes(statusID) && !document.getElementById('mstNumPedido').value.trim()
                    ? document.getElementById('mstNumPedido') : document.getElementById('mstNumAutorizacao')).focus();
                return;
            }

            // Busca o botão que foi clicado para obter dados adicionais
            // Tenta buscar pelo currentAutorizacaoID primeiro
            let btn = null;
            let solicitacaoIDFinal = window.currentSolicitacaoID || '';
            
            if (currentAutorizacaoID && currentAutorizacaoID !== 'null' && currentAutorizacaoID !== '') {
                btn = document.querySelector(`.btn-status[data-autorizacao="${currentAutorizacaoID}"]`);
            }
            
            // Se não encontrou pelo AutorizacaoID, busca pelo solicitacaoID
            if (!btn && solicitacaoIDFinal) {
                btn = document.querySelector(`.btn-status[data-solicitacao="${solicitacaoIDFinal}"]`);
                if (btn) {
                    // Tenta obter AutorizacaoID do botão encontrado
                    const autorizacaoFromBtn = btn.dataset.autorizacao;
                    if (autorizacaoFromBtn && autorizacaoFromBtn !== 'null' && autorizacaoFromBtn !== '') {
                        currentAutorizacaoID = autorizacaoFromBtn;
                        console.log(`[MODAL-ORIENTACAO] ✅ AutorizacaoID obtido do botão: ${currentAutorizacaoID}`);
                    }
                }
            }
            
            // Se ainda não encontrou, busca qualquer botão com a mesma solicitacaoID
            if (!btn && solicitacaoIDFinal) {
                const card = document.querySelector(`.card[data-solicitacao="${solicitacaoIDFinal}"]`);
                if (card) {
                    btn = card.querySelector('.btn-status');
                    if (btn) {
                        const autorizacaoFromCard = btn.dataset.autorizacao;
                        if (autorizacaoFromCard && autorizacaoFromCard !== 'null' && autorizacaoFromCard !== '') {
                            currentAutorizacaoID = autorizacaoFromCard;
                            console.log(`[MODAL-ORIENTACAO] ✅ AutorizacaoID obtido do card: ${currentAutorizacaoID}`);
                        }
                        solicitacaoIDFinal = btn.dataset.solicitacao || solicitacaoIDFinal;
                    }
                }
            }
            
            const statusAtualID = parseInt(btn?.dataset.status || 0);
            solicitacaoIDFinal = btn?.dataset.solicitacao || solicitacaoIDFinal || window.currentSolicitacaoID || '';
            
            console.log(`[MODAL-ORIENTACAO] Botão encontrado: ${!!btn}, statusAtualID: ${statusAtualID}, solicitacaoID: ${solicitacaoIDFinal}`);
            console.log(`[MODAL-ORIENTACAO] currentAutorizacaoID antes de enviar: ${currentAutorizacaoID || '(vazio)'}`);
            
            // Validação: precisa ter pelo menos SolicitacaoID
            if ((!currentAutorizacaoID || currentAutorizacaoID === 'null' || currentAutorizacaoID === '') && !solicitacaoIDFinal) {
                console.error(`[MODAL-ORIENTACAO] ❌ ERRO CRÍTICO: Sem AutorizacaoID nem SolicitacaoID!`);
                alert("❌ Erro: Não foi possível identificar a autorização. Por favor, recarregue a página.");
                fecharModal();
                return;
            }

        // 🔹 Caso especial: Liberada (12) → Agendar Cirurgia (14) - SUS
        // Reutiliza a função existente de agendar cirurgia
        if (statusAtualID === 12 && statusID === 14) {
            fecharModal();

            const solicitacaoID = solicitacaoIDFinal || btn?.dataset?.solicitacao;

            if (!solicitacaoID) {
                alert("❌ Solicitação não encontrada para esta autorização.");
                return;
            }

            // Detecta se é página SUS ou Orientador normal
            const isSusPage = window.location.pathname.includes('sus_orientador') || window.location.pathname.includes('autorizacao_sus');
            
            console.log(`[MODAL-ORIENTACAO] Redirecionando para agendar cirurgia:`);
            console.log(`[MODAL-ORIENTACAO]   SolicitacaoID=${solicitacaoID}`);
            console.log(`[MODAL-ORIENTACAO]   AutorizacaoID=${currentAutorizacaoID}`);
            console.log(`[MODAL-ORIENTACAO]   É página SUS? ${isSusPage}`);
            
            // Usa rota específica para SUS ou rota normal
            const urlAgendar = isSusPage 
                ? `/cirurgia/agendar_sus/${solicitacaoID}?autorizacao=${currentAutorizacaoID || ''}`
                : `/cirurgia/agendar/${solicitacaoID}?autorizacao=${currentAutorizacaoID || ''}`;
            
            console.log(`[MODAL-ORIENTACAO]   URL completa: ${urlAgendar}`);
            window.location.href = urlAgendar;
            return;
        }

            // 🔹 Fluxo normal de alteração de status
            fecharModal(); // Fecha o modal antes de enviar

            console.log(`[MODAL-ORIENTACAO] Enviando formulário para: ${AUTORIZACAO_URL}`);
            console.log(`[MODAL-ORIENTACAO] AutorizacaoID: ${currentAutorizacaoID}, StatusID: ${statusID}`);

            const form = document.createElement('form');
            form.method = 'POST';
            form.action = AUTORIZACAO_URL; // Usa a rota correta detectada

            // 🔹 Sua rota exige AutorizaçãoID e StatusID
            // IMPORTANTE: Se não houver AutorizacaoID, envia vazio e o backend busca pela SolicitaçãoID
            let autorizacaoIDFinal = currentAutorizacaoID || '';
            
            // Sempre adiciona AutorizacaoID (mesmo que vazio - backend pode buscar pela SolicitaçãoID)
            const inputAutorizacao = document.createElement('input');
            inputAutorizacao.type = 'hidden';
            inputAutorizacao.name = 'AutorizacaoID';
            inputAutorizacao.value = autorizacaoIDFinal;
            form.appendChild(inputAutorizacao);
            
            // SEMPRE adiciona SolicitaçãoID (obrigatório para o backend processar)
            if (solicitacaoIDFinal) {
                const inputSolicitacao = document.createElement('input');
                inputSolicitacao.type = 'hidden';
                inputSolicitacao.name = 'SolicitacaoID';
                inputSolicitacao.value = solicitacaoIDFinal;
                form.appendChild(inputSolicitacao);
                console.log(`[MODAL-ORIENTACAO] ✅ SolicitaçãoID adicionado: ${solicitacaoIDFinal}`);
            } else {
                console.error(`[MODAL-ORIENTACAO] ❌ ERRO: Sem SolicitacaoID para enviar!`);
                alert("❌ Erro: Não foi possível identificar a solicitação. Por favor, recarregue a página.");
                return;
            }
            
            console.log(`[MODAL-ORIENTACAO] ✅ AutorizacaoID adicionado ao formulário: ${autorizacaoIDFinal || '(vazio - backend buscará pela SolicitaçãoID)'}`);

            const inputStatus = document.createElement('input');
            inputStatus.type = 'hidden';
            inputStatus.name = 'StatusID';
            inputStatus.value = statusID;
            form.appendChild(inputStatus);

            // Adiciona status_id_atual se disponível (para manter contexto após redirect)
            const statusIdAtual = btn?.dataset?.status;
            const urlParams = new URLSearchParams(window.location.search);
            const statusIdFromUrl = urlParams.get('status_id');
            const statusIdFinal = statusIdAtual || statusIdFromUrl;
            
            if (statusIdFinal) {
                const inputStatusAtual = document.createElement('input');
                inputStatusAtual.type = 'hidden';
                inputStatusAtual.name = 'status_id_atual';
                inputStatusAtual.value = statusIdFinal;
                form.appendChild(inputStatusAtual);
                console.log(`[MODAL-ORIENTACAO] Adicionando status_id_atual: ${statusIdFinal}`);
            }

            console.log(`[MODAL-ORIENTACAO] Formulário criado: action=${form.action}, method=${form.method}`);
            console.log(`[MODAL-ORIENTACAO] Campos: AutorizacaoID=${currentAutorizacaoID}, StatusID=${statusID}, status_id_atual=${statusIdFinal || 'não definido'}`);

            if (opBloco) {
                // Só o que está à mostra: campo escondido não apaga o número já gravado.
                [['NumeroPedido', 'mstNumPedido', 'pedido'], ['NumeroAutorizacao', 'mstNumAutorizacao', 'autorizacao']]
                  .filter(([, , k]) => cfgOperadora[k].mostrar.includes(statusID))
                  .forEach(([nome, id]) => {
                    const campo = document.createElement('input');
                    campo.type = 'hidden'; campo.name = nome;
                    campo.value = document.getElementById(id).value.trim();
                    form.appendChild(campo);
                });
            }

            if (statusID === NAO_REALIZARA || statusID === PENDENTE) {
                const campoNR = document.createElement('input');
                campoNR.type = 'hidden'; campoNR.name = 'MotivoEtapa';
                campoNR.value = motivoNR;
                form.appendChild(campoNR);
            }

            document.body.appendChild(form);
            form.submit();
        });
    }

    // ======================
    // Ações dos botões de status
    // ======================
    function handleStatusButtonClick() {
        const autorizacaoID = this.dataset.autorizacao;
        const statusAtualID = parseInt(this.dataset.status);
        const solicitacaoID = this.dataset.solicitacao;
        
        console.log(`[MODAL-ORIENTACAO] handleStatusButtonClick chamado`);
        console.log(`[MODAL-ORIENTACAO] autorizacaoID: ${autorizacaoID}, statusAtualID: ${statusAtualID}, solicitacaoID: ${solicitacaoID}`);
        console.log(`[MODAL-ORIENTACAO] dataset completo:`, this.dataset);
        console.log(`[MODAL-ORIENTACAO] Botão HTML:`, this.outerHTML);
        
        // Armazena solicitacaoID globalmente para uso posterior se necessário
        window.currentSolicitacaoID = solicitacaoID;
        
        // Se não tem AutorizacaoID mas tem SolicitacaoID, ainda pode abrir o modal
        // O backend pode buscar a autorização pela SolicitaçãoID
        if (!autorizacaoID || autorizacaoID === 'null' || autorizacaoID === '') {
            if (solicitacaoID) {
                console.warn(`[MODAL-ORIENTACAO] ⚠️ Botão sem autorizacaoID, mas tem SolicitacaoID: ${solicitacaoID} - continuando...`);
                // Passa uma string vazia ou null, mas mantém o solicitacaoID para o backend processar
                abrirModalStatus('', statusAtualID);
            } else {
                console.error(`[MODAL-ORIENTACAO] ❌ ERRO: Botão sem autorizacaoID nem SolicitacaoID!`);
                alert("❌ Erro: Autorização não encontrada. Por favor, recarregue a página.");
                return;
            }
        } else {
            abrirModalStatus(autorizacaoID, statusAtualID);
        }
    }

    function bindStatusButtons() {
        const botoes = document.querySelectorAll('.btn-status');
        console.log(`[MODAL-ORIENTACAO] bindStatusButtons chamado: encontrados ${botoes.length} botões .btn-status`);
        
        if (botoes.length === 0) {
            console.warn(`[MODAL-ORIENTACAO] ⚠️ Nenhum botão .btn-status encontrado no DOM`);
            return;
        }
        
        botoes.forEach((btn, index) => {
            // Remove listener anterior se existir
            const novoHandler = function(e) {
                e.preventDefault();
                e.stopPropagation();
                handleStatusButtonClick.call(btn);
            };
            
            // Remove listener anterior usando uma referência armazenada
            if (btn._statusButtonHandler) {
                btn.removeEventListener('click', btn._statusButtonHandler);
            }
            
            // Adiciona novo listener e armazena referência
            btn._statusButtonHandler = novoHandler;
            btn.addEventListener('click', novoHandler);
            
            // Log para debug
            const autorizacaoID = btn.dataset.autorizacao;
            const statusAtualID = btn.dataset.status;
            const solicitacaoID = btn.dataset.solicitacao;
            if (autorizacaoID) {
                console.log(`[MODAL-ORIENTACAO] ✅ Botão ${index} vinculado: autorização ${autorizacaoID}, status ${statusAtualID}, solicitação ${solicitacaoID}`);
            } else {
                console.warn(`[MODAL-ORIENTACAO] ⚠️ Botão ${index} sem autorizacaoID:`, btn);
            }
        });
        
        console.log(`[MODAL-ORIENTACAO] ✅ ${botoes.length} botões vinculados com sucesso`);
    }

    // Vincula botões Desfazer (compatível com autorizacao.js)
    function bindDesfazerButtons() {
        document.querySelectorAll('.btn-desfazer').forEach(btn => {
            if (btn._desfazerBound) return;
            btn._desfazerBound = true;
            btn.addEventListener('click', function(e) {
                e.preventDefault();
                if (this.closest('.card.bloqueado')) return;
                const duracaoSegundos = parseInt(this.dataset.duracao || '0', 10);
                if (duracaoSegundos > 2 * 60 * 60) {
                    alert("Atenção: Não é permitido desfazer status que estão ativos por mais de 2 horas.");
                    return;
                }
                if (typeof window.abrirModalDesfazer === 'function') {
                    window.abrirModalDesfazer(this.dataset.solicitacao);
                } else {
                    console.warn('[MODAL-ORIENTACAO] abrirModalDesfazer não encontrada');
                }
            });
        });
    }

    function bindAllCardEvents() {
        bindStatusButtons();
        bindDesfazerButtons();
    }

    // Disponibiliza globalmente para ser chamada após carregar cards dinamicamente
    window.bindStatusButtonsOrientacao = bindStatusButtons;
    window.abrirModalStatusOrientacao = abrirModalStatus;
    window.bindCardEvents = bindAllCardEvents;

    // Vincula inicialmente após um pequeno delay
    setTimeout(() => bindAllCardEvents(), 100);
    
    console.log(`[MODAL-ORIENTACAO] ✅ Funções globais disponibilizadas: bindStatusButtonsOrientacao, abrirModalStatusOrientacao, bindCardEvents`);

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
