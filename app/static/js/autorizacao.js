// ======================================================
// 🎯 autorizacao.js - Lógica Principal e Reaplicação de Eventos
// ======================================================

// =============================
// Variáveis e Seletores
// =============================
// Seletor de filtros assumidos no HTML, mantidos para referência.
const tabs = Array.from(document.querySelectorAll('.tab'));

// Variáveis de estado
let cards = Array.from(document.querySelectorAll('.card'));
let activeStatus = null; // Aba ativa (será definido no DOMContentLoaded)
let contadoresOriginais = {};
let solicitacaoSelecionada = null; // Usado pelo modal Desfazer

// Função de utilidade para normalizar texto (filtros)
function normalize(text) {
    return text ? text.toString().normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim() : '';
}


// ======================================================
// ⭐ FUNÇÕES DE ABERTURA DE MODAL
// ======================================================

/**
 * Função principal para abrir o modal de Status
 * @param {string} autorizacaoId O ID da autorização
 * @param {string} solicitacaoID O ID da solicitação
 * @param {string} statusID O StatusID atual (opcional, para pré-selecionar)
 */
function abrirModalStatus(autorizacaoId, solicitacaoID, statusID) {
    console.log(`✅ Abrindo modal de status para SolID: ${solicitacaoID}`);
    
    // 1. Guarda o ID da solicitação para ser usado no botão 'Confirmar'
    window.currentSolicitacaoID = solicitacaoID; 
    
    // 2. Abre o modal (usando o ID do modal definido no HTML)
    const modal = document.getElementById('modalStatus');
    if (!modal) {
        console.error("Modal '#modalStatus' não encontrado no DOM.");
        return;
    }

    // 3. Diz de qual guia se trata. Sem isto, quem abre o modal a partir de uma
    //    lista de vinte cards não tem como conferir se clicou no card certo.
    const sub = document.getElementById('mst-sub');
    if (sub) {
        const card = document.querySelector(`.card[data-solicitacao="${solicitacaoID}"]`);
        const nome = card ? (card.querySelector('.card__name')?.textContent || '').trim() : '';
        const partes = [];
        if (nome) { partes.push(nome); }
        if (solicitacaoID) { partes.push(`guia <span class="mst-sub-guia">${solicitacaoID}</span>`); }
        sub.innerHTML = partes.join(' · ');
    }

    modal.style.display = 'flex';

    // 4. Pré-seleciona o status atual
    const select = document.getElementById('selectStatus');
    if (select) {
        select.value = statusID;
        select.focus();
    }
}


// Funções de Handler para evitar duplicação de listeners
function handleAnexarClick() {
    // Implemente a lógica de clique para o botão de Anexar aqui
}

function handleStatusClick(e) {
    if (e.currentTarget.closest('.card.bloqueado')) {
        e.preventDefault();
        return;
    }
    const autID = this.dataset.autorizacao;
    const solicitacaoID = this.dataset.solicitacao;
    const statusID = this.dataset.status;
    abrirModalStatus(autID, solicitacaoID, statusID);
}

// Handler para abrir o Modal Desfazer a partir do Card
function handleDesfazerClick(e) {
    e.preventDefault();
    const solicitacaoID = this.dataset.solicitacao;
    const duracaoSegundos = parseInt(this.dataset.duracao, 10); 

    const limiteSegundos = 2 * 60 * 60; // 2 horas em segundos (7200)

    // Bloqueia desfazer se a duração exceder 2 horas.
    if (duracaoSegundos > limiteSegundos) {
        alert("Atenção: Não é permitido desfazer status que estão ativos por mais de 2 horas.");
        return; 
    }

    abrirModalDesfazer(solicitacaoID);
}

function preventDefaultClick(e) {
    e.preventDefault();
}

// ======================================================
// ⭐ FUNÇÃO: Liga todos os eventos de cards
// ======================================================
function bindCardEvents() {
    if (typeof window.bindStatusButtonsOrientacao === 'function') {
        window.bindStatusButtonsOrientacao();
    } else {
        document.querySelectorAll('.btn-status').forEach(btn => { 
            btn.removeEventListener('click', handleStatusClick);
            btn.addEventListener('click', handleStatusClick);
        });
    }
    
    document.querySelectorAll('.btn-desfazer').forEach(btn => { 
        btn.removeEventListener('click', handleDesfazerClick);
        btn.addEventListener('click', handleDesfazerClick);
    });

    document.querySelectorAll('.card.bloqueado button, .card.bloqueado a').forEach(el => {
        el.removeEventListener('click', preventDefaultClick);
        el.addEventListener('click', preventDefaultClick);
    });
}

// ======================================================
// Lógica de Filtros e Cards
// ======================================================

// [Funções de Filtro e Contadores - Assumidas Existentes]
function atualizarContadores(filtroAtivo) { /* ... implementação da sua função ... */ }
function atualizarOpcoesFiltros() { /* ... implementação da sua função ... */ }
function atualizarContadoresEtapas() { /* ... implementação da sua função ... */ }


// Filtra cards (função existente)
function filtrarCards() {
    const busca = document.getElementById("buscaInput").value.toLowerCase();
    const currentCards = document.querySelectorAll(".card"); 

    const getSelecionados = (tipo) =>
        Array.from(document.querySelectorAll(`#${tipo}Dropdown input:checked`)).map(i => i.value.toLowerCase());

    const medicos = getSelecionados('medico');
    const convenios = getSelecionados('convenio');
    const empresas = getSelecionados('empresa');
    const marcas = getSelecionados('marca');

    const filtroAtivo = busca || medicos.length || convenios.length || empresas.length || marcas.length;

    currentCards.forEach(card => {
        const status = card.dataset.status;
        const nome = card.dataset.paciente.toLowerCase();
        const solicitacao = (card.dataset.solicitacao || '').toLowerCase();
        const medico = (card.dataset.medico || '').toLowerCase();
        const convenio = (card.dataset.convenio || '').toLowerCase();
        const empresa = (card.dataset.empresa || '').toLowerCase();
        const marca = (card.dataset.marca || '').toLowerCase();

        const pertenceAbaAtiva = activeStatus ? status === activeStatus : true;
        const matchBusca = nome.includes(busca) || solicitacao.includes(busca);
        const matchMedico = !medicos.length || medicos.includes(medico);
        const matchConvenio = !convenios.length || convenios.includes(convenio);
        const matchEmpresa = !empresas.length || empresas.includes(empresa);
        const matchMarca = !marcas.length || marcas.includes(marca);

        if (pertenceAbaAtiva && matchBusca && matchMedico && matchConvenio && matchEmpresa && matchMarca) {
            card.style.display = "block";
        } else {
            card.style.display = "none";
        }
    });

    if (typeof atualizarContadores === 'function') atualizarContadores(filtroAtivo);
    if (typeof atualizarOpcoesFiltros === 'function') atualizarOpcoesFiltros(); 
}


// ======================================================
// Lógica AJAX para recarregar cards (Função atualizarCards)
// ======================================================

async function atualizarCards() {
    console.log("Iniciando atualização de cards via AJAX...");
    
    // ** 💡 LÓGICA DE BUSCA AJAX DO NOVO HTML DOS CARDS VIRIA AQUI **
    // Ex: const response = await fetch('/get_cards_html'); 
    // document.getElementById('card-container').innerHTML = await response.text();
    
    // 1. Reaplica eventos a todos os cards (novos e antigos)
    bindCardEvents();            
    
    // 2. Reaplica filtros visuais e atualiza contadores
    filtrarCards();              
    if (typeof atualizarContadoresEtapas === 'function') atualizarContadoresEtapas(); 
}


// ======================================================
// ⭐ FUNÇÕES DE DESFAZER STATUS (COM FLUXO DE ATUALIZAÇÃO)
// ======================================================

/**
 * Abre o modal de confirmação para desfazer o último status.
 * @param {string} solicitacaoID O ID da solicitação a ser desfeita.
 */
function abrirModalDesfazer(solicitacaoID) {
    // 1. Guarda a solicitação
    window.solicitacaoSelecionada = solicitacaoID; 
    
    // 2. Exibe o modal
    const modal = document.getElementById('modalDesfazer'); 
    if (modal) {
        modal.style.display = 'flex';
        
        // 3. ⏱️ Usa setTimeout(0) para garantir que o DOM esteja pronto para os inputs (CORREÇÃO DE BUG)
        setTimeout(() => {
            const feedback = document.getElementById('feedbackDesfazer');
            
            if (feedback) {
                feedback.textContent = ''; // Limpa feedback antigo
                const senhaInput = document.getElementById('senhaDesfazer');
                
                if (senhaInput) {
                    senhaInput.value = '';
                    senhaInput.focus();
                }
            } else {
                // Este aviso agora é apenas um fallback, já que o HTML foi corrigido
                console.warn("⚠️ Elemento 'feedbackDesfazer' ainda não encontrado. Verifique o HTML.");
            }
        }, 0); 
    } else {
        console.error("❌ Modal '#modalDesfazer' não encontrado no DOM.");
    }
}

/**
 * Lógica AJAX para enviar a requisição de desfazer status e atualizar a interface.
 */
async function desfazerStatus(e) {
    if (e) e.preventDefault(); 
    
    const solicitacaoID = window.solicitacaoSelecionada;
    const senha = document.getElementById('senhaDesfazer')?.value;
    const mensagemFeedback = document.getElementById('feedbackDesfazer'); 

    // O guarda-chuva de segurança que corrigiu o bug
    if (!mensagemFeedback || !solicitacaoID) {
        console.error("❌ Contexto do modal desfazer incompleto. Abortando.");
        return;
    }

    mensagemFeedback.textContent = 'Processando...';
    mensagemFeedback.style.color = 'orange';

    try {
        const formData = new FormData();
        formData.append('SolicitacaoID', solicitacaoID);
        formData.append('Senha', senha);

        const response = await fetch('/desfazer_status', { 
            method: 'POST',
            body: formData,
            credentials: 'same-origin',
        });

        let data;
        try {
            data = await response.json();
        } catch (_) {
            mensagemFeedback.textContent = 'Resposta inválida do servidor. Tente novamente.';
            mensagemFeedback.style.color = 'red';
            return;
        }
        
        if (data.success) {
            mensagemFeedback.textContent = data.mensagem;
            mensagemFeedback.style.color = 'green';
            
            // Recarrega a página para exibir o status atualizado
            setTimeout(() => {
                document.getElementById('modalDesfazer').style.display = 'none';
                window.location.reload();
            }, 800);
            
        } else {
            mensagemFeedback.textContent = data.error;
            mensagemFeedback.style.color = 'red';
        }

    } catch (error) {
        mensagemFeedback.textContent = 'Erro de comunicação. Tente novamente.';
        mensagemFeedback.style.color = 'red';
        console.error("Erro ao tentar desfazer status:", error);
    }
}


// ======================================================
// 🔁 PONTO DE INTEGRAÇÃO PARA REMOÇÃO DE VÍNCULO (OPCIONAL)
// ======================================================

/**
 * Handler de sucesso de remoção de vínculo: chama a atualização completa.
 */
function handleRemoverVinculoSuccess() {
    console.log("Vínculo removido com sucesso. Atualizando UI...");
    atualizarCards(); 
}

// ======================================================
// DOMContentLoaded: Inicialização
// ======================================================
document.addEventListener('DOMContentLoaded', () => {
    if (!window.SERVER_TABS) {
        // 1. Inicialização de Filtros
        const buscaInput = document.getElementById("buscaInput");
        if (buscaInput) buscaInput.addEventListener("input", filtrarCards);

        const primeiraAba = document.querySelector(".tab");
        if (primeiraAba) {
            primeiraAba.classList.add("active");
            activeStatus = primeiraAba.dataset.status;
            if (typeof atualizarOpcoesFiltros === 'function') atualizarOpcoesFiltros();
        }
        
        // 🔹 Armazena os valores originais das abas
        document.querySelectorAll(".tab").forEach(tab => {
            const status = tab.dataset.status;
            const texto = tab.textContent;
            const match = texto.match(/\((\d+)\)/);
            contadoresOriginais[status] = match ? parseInt(match[1]) : 0;
        });

        // 🔹 Clique nas abas
        document.querySelectorAll(".tab").forEach(tab => {
            tab.addEventListener("click", () => {
                document.querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
                tab.classList.add("active");
                activeStatus = tab.dataset.status;
                // Ao trocar de aba, chama a atualização completa dos cards
                atualizarCards(); 
            });
        });
    }

    // 2. Liga os eventos do botão "Enviar para", "Desfazer" e outros cards
    bindCardEvents();
        
    // 4. Fecha o modal de status ao clicar em "Cancelar"
    const modalStatus = document.getElementById('modalStatus');
    if (modalStatus) {
        const fecharStatus = () => {
            modalStatus.style.display = 'none';
            modalStatus.classList.remove('show');   // o CSS antigo abria pela classe
        };
        ['btnCancelStatus', 'btnFecharStatus'].forEach(id => {
            const b = document.getElementById(id);
            if (b) { b.addEventListener('click', fecharStatus); }
        });
        // Clique no fundo escuro e Esc, como nos demais modais.
        modalStatus.addEventListener('click', e => {
            if (e.target === modalStatus) { fecharStatus(); }
        });
        document.addEventListener('keydown', e => {
            if (e.key === 'Escape' && modalStatus.style.display === 'flex') { fecharStatus(); }
        });
    }

    // 5. Lógica do Modal Desfazer (Event Listeners do Modal)
    const btnDesfazerConfirmar = document.getElementById('confirmarDesfazer'); 
    const btnDesfazerCancelar = document.getElementById('cancelarDesfazer');
    const modalDesfazer = document.getElementById('modalDesfazer');

    if (btnDesfazerConfirmar) {
        // Vincula o clique do botão de confirmação à função AJAX
        btnDesfazerConfirmar.addEventListener('click', desfazerStatus);
    }
    
    if (btnDesfazerCancelar && modalDesfazer) {
        // Vincula o clique do botão de cancelar para fechar o modal
        btnDesfazerCancelar.addEventListener('click', () => {
            modalDesfazer.style.display = 'none';
            // Limpa o feedback ao fechar
            const feedback = document.getElementById('feedbackDesfazer');
            if (feedback) feedback.textContent = ''; 
        });
    }
});

// ======================================================
// 🔹 Abrir modal de vincular cirurgia
// ======================================================
window.abrirModalVincular = function (solicitacaoID) {
    document.getElementById("modalSolicitacaoID").value = solicitacaoID;

    const modal = new bootstrap.Modal(
        document.getElementById("modalVincularCirurgia")
    );

    modal.show();
};
