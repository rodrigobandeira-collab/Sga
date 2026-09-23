document.addEventListener('DOMContentLoaded', () => {
    // Evita erro caso o modal ainda não exista
    const modal = document.getElementById('modalAnexar');
    if (!modal) {
        console.warn('⚠️ Modal de anexos (#modalAnexar) não encontrado no DOM.');
        return;
    }

    let modalAtual = {
        id: null,
        urlChecklist: '',
        urlUpload: ''
    };

    const checklistContainer = modal.querySelector('#checklistContainer');
    const inputArquivos = modal.querySelector('#arquivos');
    const btnFechar = modal.querySelector('#fecharBtn');
    const btnEnviar = modal.querySelector('#enviarBtn');
    const btnCloseHeader = modal.querySelector('.close-btn');

    // --- Abre o modal e carrega o checklist ---
    window.abrirModalAnexar = function (id, urlChecklist, urlUpload) {
        modalAtual.id = id;
        modalAtual.urlChecklist = urlChecklist;
        modalAtual.urlUpload = urlUpload;

        modal.classList.add('active');
        carregarChecklist(id, urlChecklist);
    };

    // --- Fecha o modal ---
    function fecharModal() {
        modal.classList.remove('active');
        checklistContainer.innerHTML = '';
        inputArquivos.value = '';
        modalAtual.id = null;
        modalAtual.urlChecklist = '';
        modalAtual.urlUpload = '';
    }

    if (btnFechar) btnFechar.addEventListener('click', fecharModal);
    if (btnCloseHeader) btnCloseHeader.addEventListener('click', fecharModal);

    // --- Carrega o checklist via fetch ---
    function carregarChecklist(id, urlChecklist) {
        fetch(`${urlChecklist}${id}`)
            .then(res => res.json())
            .then(data => {
                checklistContainer.innerHTML = '';
                data.forEach(categoria => {
                    const catDiv = document.createElement('div');
                    catDiv.innerHTML = `<strong>${categoria.CategoriaNome}</strong>`;
                    categoria.Checklists.forEach(check => {
                        const chk = document.createElement('div');
                        chk.innerHTML = `
                            <label>
                                <input type="checkbox" name="checklist" value="${check.ChecklistAutID}">
                                ${check.ChecklistNome}
                            </label>
                        `;
                        catDiv.appendChild(chk);
                    });
                    checklistContainer.appendChild(catDiv);
                });
            })
            .catch(err => console.error('Erro ao carregar checklist:', err));
    }

    // --- Envia os arquivos e checklist selecionados ---
    if (btnEnviar) {
        btnEnviar.addEventListener('click', function () {
            if (!modalAtual.id) return alert("ID não informado");

            const arquivos = inputArquivos.files;
            const checklistSelecionado = Array.from(checklistContainer.querySelectorAll('input[name="checklist"]:checked')).map(c => c.value);

            const formData = new FormData();
            formData.append("AutorizacaoID", modalAtual.id);
            for (let i = 0; i < arquivos.length; i++) {
                formData.append("arquivos", arquivos[i]);
            }
            formData.append("checklist", JSON.stringify(checklistSelecionado));

            fetch(modalAtual.urlUpload, {
                method: "POST",
                body: formData
            })
                .then(res => res.json())
                .then(data => {
                    alert(data.msg);
                    if (data.status === "ok") fecharModal();
                })
                .catch(err => console.error('Erro ao enviar arquivos:', err));
        });
    }

    // --- Gerencia múltiplos botões de anexo por card ---
    document.querySelectorAll('.btn-anexar').forEach(btn => {
        const modalCard = btn.nextElementSibling;
        if (!modalCard) {
            console.warn('⚠️ Modal não encontrado após botão:', btn);
            return;
        }

        const listaArquivos = modalCard.querySelector('.lista-arquivos');
        const inputArquivos = modalCard.querySelector('.input-anexos');
        const spanQtd = btn.querySelector('.qtd-anexos');
        const pacienteId = btn.dataset.paciente;
        const solicitacaoId = btn.dataset.solicitacao;
        const autorizacaoId = btn.dataset.autorizacao;

        // 🔹 Função local: carrega e mostra anexos no modal e contador individual
        function carregarArquivos() {
            // Usa a rota correta de listar anexos
            const controller = new AbortController();
            const timeoutId = setTimeout(() => controller.abort(), 5000); // Timeout de 5 segundos
            
            fetch(`/listar_anexos/${solicitacaoId}`, { 
                signal: controller.signal 
            })
                .then(res => {
                    clearTimeout(timeoutId);
                    if (!res.ok) {
                        throw new Error(`HTTP ${res.status}`);
                    }
                    return res.json();
                })
                .then(data => {
                    listaArquivos.innerHTML = '';
                    if (!data || !data.length) {
                        listaArquivos.innerHTML = '<li><i>Nenhum arquivo anexado.</i></li>';
                        spanQtd.textContent = 0;
                    } else {
                        data.forEach(a => {
                            const basename = (a.CaminhoAnexo || "").split(/[\\/]/).pop() || "";
                            const nome = a.AnexoNome || basename;
                            listaArquivos.innerHTML += `<li><a href="/anexos/ver_anexo?paciente_id=${pacienteId}&solicitacao_id=${solicitacaoId}&nome=${encodeURIComponent(basename)}" target="_blank">${nome}</a></li>`;
                        });
                        spanQtd.textContent = data.length;
                    }
                })
                .catch(err => {
                    clearTimeout(timeoutId);
                    if (err.name === 'AbortError') {
                        console.warn('⚠️ Timeout ao carregar anexos');
                    } else {
                        console.error('❌ Erro ao carregar arquivos:', err);
                    }
                    listaArquivos.innerHTML = '<li>Erro ao carregar anexos.</li>';
                    spanQtd.textContent = 0;
                });
        }

        // 🔹 Função global: atualiza todos os contadores na página (sem abrir modais)
        window.atualizarTodosContadoresAnexos = function () {
            const botoes = document.querySelectorAll('.btn-anexar');
            if (botoes.length === 0) return;
            
            // Limita a 10 requisições simultâneas para evitar sobrecarga
            let index = 0;
            const maxConcurrent = 10;
            const processarLote = () => {
                const lote = Array.from(botoes).slice(index, index + maxConcurrent);
                lote.forEach(btnInterno => {
                    const spanQtdInterno = btnInterno.querySelector('.qtd-anexos');
                    const solicitacao = btnInterno.dataset.solicitacao;
                    
                    if (!solicitacao || !spanQtdInterno) return;
                    
                    const controller = new AbortController();
                    const timeoutId = setTimeout(() => controller.abort(), 3000); // Timeout de 3 segundos
                    
                    fetch(`/listar_anexos/${solicitacao}`, { 
                        signal: controller.signal 
                    })
                        .then(res => {
                            clearTimeout(timeoutId);
                            if (!res.ok) {
                                throw new Error(`HTTP ${res.status}`);
                            }
                            return res.json();
                        })
                        .then(data => {
                            spanQtdInterno.textContent = (data && data.length) ? data.length : 0;
                        })
                        .catch(err => {
                            clearTimeout(timeoutId);
                            // Silenciosamente falha - não polui o console
                            spanQtdInterno.textContent = 0;
                        });
                });
                index += maxConcurrent;
                if (index < botoes.length) {
                    setTimeout(processarLote, 100); // Processa próximo lote após 100ms
                }
            };
            processarLote();
        };

        // Eventos principais
        btn.addEventListener('click', () => {
            modalCard.classList.add('active');
            carregarArquivos();
        });

        modalCard.querySelector('.btn-fechar-anexos')?.addEventListener('click', () => {
            modalCard.classList.remove('active');
            window.atualizarTodosContadoresAnexos(); // 🔁 Atualiza todos ao fechar modal
        });

        modalCard.querySelector('.btn-adicionar-anexo')?.addEventListener('click', () => inputArquivos.click());

        inputArquivos?.addEventListener('change', () => {
            const arquivos = inputArquivos.files;
            if (!arquivos.length) return;

            const formData = new FormData();
            formData.append('autorizacao_id', autorizacaoId);
            formData.append('paciente_id', pacienteId);
            formData.append('solicitacao_id', solicitacaoId);
            for (let i = 0; i < arquivos.length; i++) formData.append('arquivos', arquivos[i]);

            fetch('/anexar_documentos_autorizacao', { method: 'POST', body: formData })
                .then(res => res.json())
                .then(data => {
                    if (data.status === 'ok') {
                        inputArquivos.value = '';
                        carregarArquivos(); // Atualiza o modal atual
                        window.atualizarTodosContadoresAnexos(); // 🔁 Atualiza todos globalmente
                    } else {
                        alert('❌ Erro: ' + (data.msg || 'Falha ao enviar arquivos.'));
                    }
                })
                .catch(err => {
                    console.error('❌ Erro ao enviar arquivos:', err);
                    alert('Erro ao enviar arquivos.');
                });
        });

        // 🔹 NÃO carrega automaticamente - só quando o modal for aberto
        // carregarArquivos(); // REMOVIDO para evitar travamentos
    });

    // 🔹 Atualiza todos os contadores depois que a página carregar completamente
    // Com delay para não sobrecarregar o servidor
    window.addEventListener('load', () => {
        setTimeout(() => {
            if (typeof window.atualizarTodosContadoresAnexos === 'function') {
                console.log('📦 Atualizando contadores globais de anexos...');
                window.atualizarTodosContadoresAnexos();
            }
        }, 2000); // Aguarda 2 segundos após o carregamento completo
    });
});
