// ======================
// Variáveis globais
// ======================
let modalAgendamentoId = '';
let fpReagendar = null;
let quill;                   // Instância do editor Quill
let agendamentoAtual = null; // ID do agendamento sendo editado

// ======================
// Inicialização
// ======================
document.addEventListener("DOMContentLoaded", () => {
    const inputBusca = document.getElementById('input-busca');
    const selectOrientador = document.getElementById('select-orientador');
    const debounce = (fn, delay = 250) => {
        let timeoutId;
        return (...args) => {
            clearTimeout(timeoutId);
            timeoutId = setTimeout(() => fn(...args), delay);
        };
    };

    // ======================
    // Calendário principal
    // ======================
    window.calendarPicker = flatpickr("#calendar", {
        locale: "pt",
        defaultDate: filtro_data,
        dateFormat: "Y-m-d",
        inline: true,
        monthSelectorType: "static",
        onChange: function (selectedDates, dateStr) {
            // Atualiza automaticamente ao mudar a data
            atualizarFiltros();
        }
    });

    const btnHoje = document.getElementById("btn-hoje");
    const btnOntem = document.getElementById("btn-ontem");
    const btnAmanha = document.getElementById("btn-amanha");

    const ajustarData = (dias) => {
        const base = new Date();
        base.setDate(base.getDate() + dias);
        if (window.calendarPicker) {
            window.calendarPicker.setDate(base, true);
        }
        atualizarFiltros();
    };

    if (btnHoje) btnHoje.addEventListener("click", () => ajustarData(0));
    if (btnOntem) btnOntem.addEventListener("click", () => ajustarData(-1));
    if (btnAmanha) btnAmanha.addEventListener("click", () => ajustarData(1));

    // ======================
    // Editor Quill
    // ======================
    const editorEl = document.getElementById('editor-container');
    if (editorEl) {
        quill = new Quill(editorEl, {
            theme: 'snow',
            placeholder: 'Digite aqui suas observações...',
            modules: {
                toolbar: [
                    [{ header: [1, 2, false] }],
                    ['bold', 'italic', 'underline'],
                    ['link', 'blockquote', 'code-block'],
                    [{ list: 'ordered' }, { list: 'bullet' }],
                    [{ color: [] }, { background: [] }],
                    ['clean']
                ]
            }
        });
    }

    // ======================
    // Filtro automático por orientador
    // ======================
    if (selectOrientador && !selectOrientador.disabled) {
        selectOrientador.addEventListener('change', () => {
            atualizarFiltros(); // 🔹 chama a função já existente
        });
    }

    // ======================
    // Busca (pressionar Enter também filtra)
    // ======================
    if (inputBusca) {
        inputBusca.addEventListener('keypress', (e) => {
            if (e.key === 'Enter') {
                atualizarFiltros();
            }
        });
    }

    // ======================
    // Inicializa contador de cards
    // ======================
    if (typeof atualizarContador === "function") atualizarContador();
});


// ======================
// Filtros
// ======================
function atualizarFiltros() {
    const orientador = document.getElementById('select-orientador').value;
    const busca = document.getElementById('input-busca').value.toLowerCase();
    let dateStr = document.getElementById('calendar').value;
    if (window.calendarPicker?.selectedDates?.length) {
        dateStr = window.calendarPicker.formatDate(window.calendarPicker.selectedDates[0], "Y-m-d");
    }
    if (!dateStr) {
        const hoje = new Date();
        dateStr = hoje.toISOString().slice(0, 10);
    }

    const url = new URL(window.location.href);
    url.searchParams.set('orientador', orientador);
    url.searchParams.set('busca', busca);
    url.searchParams.set('data', dateStr);
    window.location.href = url.toString();
}

// Filtra cards e atualiza contador (com debounce)
// Busca nos cards.
//
// Este bloco estava solto no topo do arquivo, fora do DOMContentLoaded onde
// `inputBusca` e `debounce` são declarados com const. Como `if (inputBusca)`
// com identificador não declarado levanta ReferenceError, o script parava de
// ser avaliado aqui e a busca da agenda nunca chegou a funcionar.
document.addEventListener("DOMContentLoaded", () => {
    const campo = document.getElementById('input-busca');
    if (!campo) return;

    let timer;
    campo.addEventListener('input', () => {
        clearTimeout(timer);
        timer = setTimeout(() => {
            const filtro = campo.value.trim().toLowerCase();
            document.querySelectorAll('.card').forEach(c => {
                const nome = (c.dataset.paciente || "").toLowerCase();
                const id = (c.dataset.pacienteid || "").toLowerCase();
                const achou = nome.includes(filtro) || id.includes(filtro);
                c.style.display = achou ? 'block' : 'none';
            });
            // atualizarContador() nunca foi definida neste projeto; a chamada
            // direta derrubava o resto do handler.
            if (typeof atualizarContador === "function") atualizarContador();
        }, 250);
    });
});




// ======================
// Modais genéricos
// ======================
function fecharModal(id) {
    document.getElementById(id).style.display = 'none';
}

// ======================
// Modal Observações
// ======================
function abrirModalObs(agendamentoId) {
    agendamentoAtual = agendamentoId;

    const obsElement = document.querySelector(`#obs-${agendamentoId}`);
    const conteudo = obsElement ? obsElement.innerHTML.trim().replace(/^📝\s*/, "") : "";

    if (!conteudo || conteudo.includes("Sem observações")) {
        quill.setContents([]);
    } else {
        quill.clipboard.dangerouslyPasteHTML(conteudo);
    }

    document.getElementById('modal-obs').style.display = 'flex';
}

function salvarObservacao() {
    if (!agendamentoAtual) return;

    let texto = quill.root.innerHTML.replace(/<span class="ql-cursor">.*?<\/span>/g, "").trim();
    if (!texto || texto === "<p><br></p>") return alert("Digite algo!");

    fetch("/adicionar_observacao", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ agendamento_id: agendamentoAtual, texto })
    })
        .then(res => res.json())
        .then(data => {
            if (data.status === "ok") {
                const card = document.querySelector(`.card[data-agendamento="${agendamentoAtual}"]`);
                if (card) {
                    const obsDiv = card.querySelector(`#obs-${agendamentoAtual}`);
                    if (obsDiv) obsDiv.innerHTML = data.observacao_html || "<em style='color:#888;'>📝 Sem observações.</em>";

                    const hidden = card.querySelector('.obs-data');
                    if (hidden) hidden.textContent = data.observacao || "";
                }
                fecharModal('modal-obs');
            } else alert("Erro ao salvar observação!");
        })
        .catch(err => {
            console.error("Erro ao salvar observação:", err);
            alert("Erro ao salvar observação!");
        });
}

// ======================
// 🗓️ Modal Finalizar / Reagendamento
// ======================

function abrirModalReagendamento(agendamentoId) {
    modalAgendamentoId = agendamentoId;

    const modal = document.getElementById('modal-reagendamento');
    if (!modal) return alert('❌ Modal de reagendamento não encontrado!');
    modal.style.display = 'flex';

    // Limpa campos
    document.getElementById('nova-data').value = '';
    document.getElementById('nova-hora').innerHTML = '<option value="">Selecione horário</option>';
    document.getElementById('novo-orientador').selectedIndex = 0;

    // Inicializa Flatpickr para data (se ainda não inicializado)
    if (!fpReagendar) {
        fpReagendar = flatpickr("#nova-data", {
            dateFormat: "Y-m-d",
            minDate: "today",
            locale: "pt"
        });
    }
}

// ======================
// ❌ Fechar Modal
// ======================
function fecharModal(modalId) {
    const modal = document.getElementById(modalId);
    if (modal) modal.style.display = 'none';

    // Destroi Flatpickr se for reagendamento
    if (modalId === 'modal-reagendamento' && fpReagendar) {
        fpReagendar.destroy();
        fpReagendar = null;
    }
}

// ======================
// Carrega horários disponíveis (rota correta)
// ======================
function carregarHorarios() {
    const data = document.getElementById('nova-data').value;
    const orientador = document.getElementById('novo-orientador').value;
    const selectHora = document.getElementById('nova-hora');

    if (!data || !orientador) {
        selectHora.innerHTML = '<option value="">Selecione data e orientador</option>';
        return;
    }

    // 🔹 Usa a rota existente corretamente
    fetch(`/get_horarios/${orientador}/${data}`)
        .then(res => {
            if (!res.ok) throw new Error(`Erro HTTP ${res.status}`);
            return res.json();
        })
        .then(horarios => {
            selectHora.innerHTML = '<option value="">Selecione horário</option>';

            if (!Array.isArray(horarios) || horarios.length === 0) {
                selectHora.innerHTML = '<option value="">Sem horários disponíveis</option>';
                return;
            }

            horarios.forEach(h => {
                const opt = document.createElement('option');
                opt.value = h;
                opt.textContent = h;
                selectHora.appendChild(opt);
            });
        })
        .catch(err => {
            console.error("❌ Erro ao carregar horários:", err);
            selectHora.innerHTML = '<option value="">Erro ao carregar horários</option>';
        });
}

// ======================
// 💾 Salvar reagendamento (atualiza o card)
// ======================
function salvarReagendamento() {
    const novaData = document.getElementById('nova-data').value;
    const novaHora = document.getElementById('nova-hora').value;
    const novoOrientador = document.getElementById('novo-orientador').value;

    if (!novaData || !novaHora || !novoOrientador) {
        showToast('⚠️ Selecione data, horário e orientador.', 'warning');
        return;
    }

    fetch('/reagendar', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            agendamento_id: modalAgendamentoId,
            nova_data: novaData,
            nova_hora: novaHora,
            novo_orientador: novoOrientador
        })
    })
        .then(res => res.json())
        .then(res => {
            if (res.status === 'ok') {
                const novo = res.novo_agendamento;
                const dadosNovoParaAntigo = res.dados_novo_para_antigo;

                // 🔹 Atualiza o card antigo (reagendado)
                const cardAntigo = document.querySelector(`.card[data-agendamento="${modalAgendamentoId}"]`);
                if (cardAntigo && dadosNovoParaAntigo) {
                    const infoGrid = cardAntigo.querySelector('.info-grid');
                    const existente = cardAntigo.querySelector('.reagendamento-info');
                    if (existente) existente.remove(); // evita duplicar

                    const bloco = document.createElement('div');
                    bloco.className = 'reagendamento-info';
                    bloco.innerHTML = `
                <hr style="margin:6px 0; opacity:0.3;">
                <div><strong>➡️ Novo Orientador:</strong> ${dadosNovoParaAntigo.NovoOrientadorNome || 'A definir'}</div>
                <div><strong>➡️ Nova Data/Hora:</strong> ${formatarDataHora(dadosNovoParaAntigo.NovoDataHora) || '—'}</div>
            `;
                    infoGrid.appendChild(bloco);

                    // Atualiza status do card antigo
                    const statusSpan = cardAntigo.querySelector('.status');
                    if (statusSpan) statusSpan.innerText = 'Reagendado';
                    cardAntigo.classList.remove(...Array.from(cardAntigo.classList).filter(c => c.startsWith('status-')));
                    cardAntigo.classList.add('status-reagendado');
                }

                // 🔹 Atualiza (ou cria) o novo card na tela
                if (novo) {
                    const novoCard = document.createElement('div');
                    novoCard.className = 'card status-agendado bloqueado';
                    novoCard.dataset.agendamento = novo.AgendamentoID;
                    novoCard.dataset.paciente = novo.PacienteNome?.toLowerCase() || '';
                    novoCard.dataset.data = novo.DataAgendamento?.split(' ')[0];
                    novoCard.innerHTML = `
                <div class="card-header">
                    <div class="paciente-info">
                        <h3>${novo.PacienteNome}</h3>
                        <small>ID: ${novo.ProntuarioID} — Solicitação - ${novo.SolicitacaoID}</small>
                    </div>
                    <div class="status-info">
                        <span class="status status-agendado">Agendado</span>
                    </div>
                </div>
                <div class="card-body">
                    <div class="info-grid">
                        <div><strong>Convênio:</strong> ${novo.ConvenioNome || ''}</div>
                        <div><strong>Médico:</strong> ${novo.MedicoNome || ''}</div>
                        <div><strong>Orientador:</strong> ${novo.OrientadorNome || ''}</div>
                        <div><strong>Data:</strong> ${formatarDataHora(novo.DataAgendamento)}</div>
                    </div>
                </div>
            `;
                    document.querySelector('.agenda-cards').prepend(novoCard);
                }

                fecharModal('modal-reagendamento');
                showToast('✅ Reagendamento realizado com sucesso!', 'success');

                // 🔄 Atualiza a agenda após 1.2s para reorganizar os cards
                setTimeout(() => {
                    location.reload();
                }, 1200);


            } else {
                showToast(`❌ ${res.msg}`, 'error');
            }
        })
        .catch(err => {
            console.error("Erro ao reagendar:", err);
            showToast('❌ Ocorreu um erro ao reagendar.', 'error');
        });

    // ======================================================
    // 🔹 Atualiza horários disponíveis quando muda o orientador ou a data
    // ======================================================
    document.getElementById('novo-orientador').addEventListener('change', carregarHorariosDisponiveis);
    document.getElementById('nova-data').addEventListener('change', carregarHorariosDisponiveis);

    async function carregarHorariosDisponiveis() {
        const orientador = document.getElementById('novo-orientador').value;
        const data = document.getElementById('nova-data').value;
        const selectHora = document.getElementById('nova-hora');

        if (!orientador || !data) {
            selectHora.innerHTML = '<option value="">Selecione data e orientador</option>';
            return;
        }

        try {
            const res = await fetch(`/horarios_disponiveis?orientador=${orientador}&data=${data}`);
            const horarios = await res.json();

            if (!Array.isArray(horarios) || horarios.length === 0) {
                selectHora.innerHTML = '<option value="">Sem horários disponíveis</option>';
                return;
            }

            selectHora.innerHTML = horarios
                .map(h => `<option value="${h}">${h}</option>`)
                .join('');
        } catch (err) {
            console.error("❌ Erro ao carregar horários:", err);
            selectHora.innerHTML = '<option value="">Erro ao carregar horários</option>';
        }
    }


    // ======================
    // 🕓 Formatar data/hora MySQL → BR
    // ======================
    function formatarDataHora(mysqlDatetime) {
        if (!mysqlDatetime) return '';
        const dt = new Date(mysqlDatetime.replace(' ', 'T'));
        const dia = String(dt.getDate()).padStart(2, '0');
        const mes = String(dt.getMonth() + 1).padStart(2, '0');
        const ano = dt.getFullYear();
        const hora = String(dt.getHours()).padStart(2, '0');
        const min = String(dt.getMinutes()).padStart(2, '0');
        return `${dia}/${mes}/${ano} ${hora}:${min}`;
    }


    function alterarCorStatus() {
        const select = document.getElementById('modal-status');
        const valor = select.value.trim().toLowerCase();

        // Remove todas as classes de status existentes
        select.className = '';

        // Aplica a classe correta
        switch (valor) {
            case 'aguardando':
                select.classList.add('status-aguardando'); break;
            case 'reagendar':
                select.classList.add('status-reagendado'); break;
            case 'nao-realizara':
                select.classList.add('status-nao-realizara'); break;
            case 'autorizacao':
                select.classList.add('status-autorizacao'); break;
            case 'agendar-cirurgia':
                select.classList.add('status-agendar-cirurgia'); break;
            case 'faltou':
                select.classList.add('status-faltou'); break;
            default:
                select.classList.add('status-default'); break;
        }
    }

    // Aplica a cor ao abrir o modal
    function inicializarStatusModal(valorInicial) {
        const select = document.getElementById('modal-status');
        if (valorInicial) {
            select.value = valorInicial;
            alterarCorStatus();
        }
    }


    function abrirPaginaAgendarCirurgia(agendamentoID) {
        // Redireciona para a página agendar_cirurgia.html passando o AgendamentoID
        window.location.href = SGA_URL(`/agendar_cirurgia.html?AgendamentoID=${agendamentoID}`);
    }
    // ======================
    // Ícone pelo tipo de arquivo
    // ======================
    function iconeDoArquivo(nomeArquivo) {
        const ext = nomeArquivo.split('.').pop().toLowerCase();
        if (['jpg', 'jpeg', 'png', 'gif', 'bmp'].includes(ext)) return '🖼️';
        if (['pdf'].includes(ext)) return '📄';
        if (['doc', 'docx'].includes(ext)) return '📝';
        if (['xls', 'xlsx'].includes(ext)) return '📊';
        if (['zip', 'rar', '7z'].includes(ext)) return '🗜️';
        return '📁';
    }

    // ======================
    // Utils
    // ======================
    function formatToMySQL(dt) {
        const pad = n => String(n).padStart(2, '0');
        return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())} ${pad(dt.getHours())}:${pad(dt.getMinutes())}:00`;
    }

    function toggleObservacoes(id) {
        const el = document.getElementById('obs-' + id);
        if (el) el.style.display = (el.style.display === 'none' || el.style.display === '') ? 'block' : 'none';
    }

    function visualizarAnexos(id) {
        window.open((window.SGA_URL||String)('/visualizar_anexos?consulta_id=' + id), '_blank');
    }


    // ======================
    // Toggle do container de reagendamento
    // ======================
    function toggleReagendamento() {
        const status = document.getElementById('modal-status').value;
        const container = document.getElementById('reagendamento-container');

        if (status === 'reagendar') {
            container.style.display = 'block';
            if (!fpReagendar) {
                // Flatpickr apenas para data
                fpReagendar = flatpickr("#nova-data", { dateFormat: "Y-m-d" });
            }
        } else {
            container.style.display = 'none';
            if (fpReagendar) { fpReagendar.destroy(); fpReagendar = null; }
        }
    }

    // ======================
    // Carrega horários disponíveis
    // ======================
    function carregarHorarios() {
        const data = document.getElementById('nova-data').value;
        const orientador = document.getElementById('novo-orientador').value;
        const selectHora = document.getElementById('nova-hora');

        if (!data || !orientador) {
            selectHora.innerHTML = '<option value="">Selecione horário</option>';
            return;
        }

        fetch(`/get_horarios/${orientador}/${data}`)
            .then(res => res.json())
            .then(horarios => {
                selectHora.innerHTML = '<option value="">Selecione horário</option>';
                horarios.forEach(h => {
                    const opt = document.createElement('option');
                    opt.value = h;
                    opt.textContent = h;
                    selectHora.appendChild(opt);
                });
            });
    }

    // ======================
    // Abrir modal de finalizar/reagendar
    // ======================
    function abrirModalFinalizar(agendamentoId) {
        modalAgendamentoId = agendamentoId;
        document.getElementById('modal-finalizar').style.display = 'flex'; // Block
        document.getElementById('modal-status').value = '';
        document.getElementById('nova-data').value = '';
        document.getElementById('nova-hora').innerHTML = '<option value="">Selecione horário</option>';
        toggleReagendamento();
    }

    // ======================
    // Fechar modal
    // ======================
    function fecharModal(id) {
        document.getElementById(id).style.display = 'none';
        if (id === 'modal-finalizar' && fpReagendar) {
            fpReagendar.destroy();
            fpReagendar = null;
        }
    }

    // ======================
    // Salvar finalização ou reagendamento
    // ======================
    function salvarFinalizar(event) {
        if (event) event.preventDefault(); // evita reload se estiver dentro de form
        const status = document.getElementById('modal-status').value;
        if (!status) { alert("Selecione um status!"); return; }

        if (status === 'reagendar') {
            const nova_data = document.getElementById('nova-data').value;
            const novo_orientador = document.getElementById('novo-orientador').value;
            const nova_hora = document.getElementById('nova-hora').value;

            if (!nova_data || !novo_orientador || !nova_hora) {
                alert("Escolha a nova data, orientador e horário antes de salvar!");
                return;
            }

            fetch("/reagendar", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    agendamento_id: modalAgendamentoId,
                    nova_data: nova_data,
                    nova_hora: nova_hora,
                    novo_orientador: novo_orientador
                })
            })
                .then(r => r.json())
                .then(data => {
                    if (data.status === "ok") {
                        fecharModal('modal-finalizar');
                        alert("Agendamento reagendado com sucesso!");
                        // 🔹 Atualiza a página inteira para refletir o novo agendamento
                        location.reload();
                    } else {
                        alert("Erro no reagendamento: " + (data.msg || 'Erro desconhecido'));
                    }
                })
                .catch(e => alert("Erro na requisição: " + e));

        } else {
            // Finalização de outros status
            fetch("/finalizar_agendamento", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ agendamento_id: modalAgendamentoId, status: status })
            })
                .then(r => r.json())
                .then(data => {
                    if (data.status === "ok") {
                        const card = document.querySelector(`.card[data-agendamento="${modalAgendamentoId}"]`);
                        if (card) {
                            card.querySelector('.status').innerText = data.novo_status;
                            card.classList.remove(...Array.from(card.classList).filter(c => c.startsWith('status-')));
                            card.classList.add('status-' + data.novo_status.toLowerCase().replace(' ', '-'), 'bloqueado');
                        }
                        fecharModal('modal-finalizar');
                    } else {
                        alert("Erro ao finalizar: " + (data.msg || 'Erro desconhecido'));
                    }
                })
                .catch(e => alert("Erro na requisição: " + e));
        }
    }

    // ======================
    // Atualiza cards após reagendamento
    // ======================
    function atualizarCardsReagendamento(data, nova_data_hora) {
        // Remove o card antigo
        const oldCard = document.querySelector(`.card[data-agendamento="${modalAgendamentoId}"]`);
        if (oldCard) oldCard.remove();

        // Cria novo card
        const novo = data.novo_agendamento || {};
        const novoCard = document.createElement('div');
        novoCard.className = "card status-agendado bloqueado";
        novoCard.dataset.agendamento = novo.AgendamentoID || '';
        novoCard.dataset.paciente = (novo.PacienteNome || '').toLowerCase();

        novoCard.innerHTML = `
        <strong>${novo.PacienteID || ''} - ${novo.PacienteNome || ''}</strong>
        Médico: ${novo.MedicoNome || ''}<br>
        Telefone: ${novo.Telefone || ''}<br>
        Procedimento: ${novo.ProcedimentoNome || ''}<br>
        Orientador: ${novo.OrientadorNome || ''}<br>
        <small>${novo.DataAgendamento || nova_data_hora}</small><br>
        Status: <span class="status">${novo.StatusAgendamento || 'Agendado'}</span>
        <div style="margin-top:10px;">
            <button type="button" class="btn btn-anexo" onclick="visualizarAnexos('${novo.SolicitacaoID || ''}')">Anexos (${novo.qtd_anexos || 0})</button>
            <button type="button" class="btn btn-obs" onclick="abrirModalObs('${novo.AgendamentoID || ''}')">Observações</button>
            <button type="button" class="btn btn-finalizar" onclick="abrirModalFinalizar('${novo.AgendamentoID || ''}')">Finalizar / Reagendar</button>
        </div>
    `;

        document.querySelector('.agenda-cards').prepend(novoCard);
    }



    // ======================
    // 🔔 Toast Notificações
    // ======================
    function showToast(message, type = "info", duration = 3500) {
        let container = document.querySelector(".toast-container");
        if (!container) {
            container = document.createElement("div");
            container.className = "toast-container";
            document.body.appendChild(container);
        }

        const toast = document.createElement("div");
        toast.className = `toast ${type}`;
        toast.textContent = message;
        container.appendChild(toast);

        // Anima entrada
        setTimeout(() => {
            toast.style.animation = "toast-fade-out 0.5s ease forwards";
            setTimeout(() => toast.remove(), 500);
        }, duration);
    }
}


// async por causa do confirmar(): a caixa do sistema é desenhada em HTML e
// só devolve a resposta quando o usuário clica.
async function moverParaStatus17(solicitacaoID) {
    // O motivo é obrigatório (o servidor recusa sem ele).
    const motivo = ((await perguntar({ titulo: "Marcar como 'Não Realizará'", texto: "Qual o motivo?" })) || "").trim();
    if (!motivo) return;

    const form = document.createElement('form');
    form.method = 'POST';
    form.action = '/mover_status';

    const inputSolicitacao = document.createElement('input');
    inputSolicitacao.type = 'hidden';
    inputSolicitacao.name = 'SolicitacaoID';
    inputSolicitacao.value = solicitacaoID;
    form.appendChild(inputSolicitacao);

    const inputStatus = document.createElement('input');
    inputStatus.type = 'hidden';
    inputStatus.name = 'StatusID';
    inputStatus.value = 17;  // Status “Não Realizará”
    form.appendChild(inputStatus);

    const inputMotivo = document.createElement('input');
    inputMotivo.type = 'hidden';
    inputMotivo.name = 'MotivoNaoRealiza';
    inputMotivo.value = motivo;
    form.appendChild(inputMotivo);

    document.body.appendChild(form);
    form.submit();
}

async function moverParaStatus18(solicitacaoId) {
    if (!await confirmar("Marcar como 'Faltou'?")) return;

    // Criando um form dinamicamente
    const form = document.createElement("form");
    form.method = "POST";
    form.action = "/mover_status";

    const inputId = document.createElement("input");
    inputId.type = "hidden";
    inputId.name = "SolicitacaoID";
    inputId.value = solicitacaoId;
    form.appendChild(inputId);

    const inputStatus = document.createElement("input");
    inputStatus.type = "hidden";
    inputStatus.name = "StatusID";
    inputStatus.value = 18; // Status "Faltou"
    form.appendChild(inputStatus);

    document.body.appendChild(form);
    form.submit(); // envia o formulário
}
