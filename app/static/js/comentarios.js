// ============================
// Modal de Comentários
// ============================
async function openComentarioModal(statusId) {
    if (!statusId) { alert("Status inválido!"); return; }

    // Fecha modal de encaixe se existir
    const encaixeModal = document.getElementById('encaixeModal');
    if (encaixeModal) encaixeModal.style.display = 'none';

    try {
        const res = await fetch(`/comentarios/${statusId}`);
        if (!res.ok) throw new Error("Erro ao carregar comentários");

        const html = await res.text();
        const modal = document.getElementById('comentarioModal');
        modal.innerHTML = html;
        modal.dataset.statusId = statusId;
        modal.style.display = 'flex';

        const closeBtn = modal.querySelector('#closeComentarioModal');
        const cancelBtn = modal.querySelector('#cancelComentario');

        function closeComentario() {
            const historico = modal.querySelector('#comentariosHistorico');
            let count = 0;

            if (historico) {
                // Conta apenas comentários válidos (ignora placeholders)
                // Conta os itens de comentário pela classe, não os filhos do
                // container: o estado vazio também é um filho, e antes entrava
                // na conta — abrir e fechar sem escrever marcava "(1)".
                count = historico.querySelectorAll('.comentario-item').length;
            }

            modal.style.display = 'none';
            modal.innerHTML = '';

            const btn = document.querySelector(`.btn-comentar[data-status="${statusId}"]`);
            if (btn) {
                const spanQtd = btn.querySelector('.qtd-comentarios');
                if (spanQtd) {
                    spanQtd.textContent = count;
                } else {
                    btn.textContent = btn.textContent.replace(/\(\s*\d+\s*\)/, `(${count})`);
                }
            }
        }

        [closeBtn, cancelBtn].forEach(btn => { if (btn) btn.addEventListener('click', closeComentario); });

        const oldForm = modal.querySelector('#formComentario');
        if (oldForm) {
            const form = oldForm.cloneNode(true);
            oldForm.replaceWith(form);

            // Depois do clone, e não antes: cloneNode não copia event listeners,
            // então preparar o editor antes deixaria o contador sem o 'input'.
            prepararEditorComentario(modal);

            // Submissão de comentário
            form.addEventListener('submit', async function (ev) {
                ev.preventDefault();
                const formData = new FormData(this);
                try {
                    const res = await fetch("/comentarios/salvar", { method: "POST", body: formData });
                    const data = await res.json();

                    if (data.success) {
                        const statusId = formData.get('status_historico_id');
                        const listRes = await fetch(`/comentarios/${statusId}`);
                        const tempDiv = document.createElement('div');
                        tempDiv.innerHTML = await listRes.text();

                        const newList = tempDiv.querySelector('#comentariosHistorico');
                        modal.querySelector('#comentariosHistorico').innerHTML = newList.innerHTML;
                        this.comentario_texto.value = '';

                        // Atualiza contagem no botão
                        const validComments = newList.querySelectorAll('.comentario-item').length;

                        // O badge do cabeçalho vive fora de #comentariosHistorico,
                        // então não vinha junto na troca de innerHTML.
                        atualizarBadgeModal(modal, validComments);
                        // Contador e trava voltam ao estado inicial do campo vazio.
                        prepararEditorComentario(modal);

                        const btn = document.querySelector(`.btn-comentar[data-status="${statusId}"]`);
                        if (btn) {
                            const spanQtd = btn.querySelector('.qtd-comentarios');
                            if (spanQtd) {
                                spanQtd.textContent = validComments;
                            } else {
                                btn.textContent = btn.textContent.replace(/\(\s*\d+\s*\)/, `(${validComments})`);
                            }
                        }
                    } else {
                        alert(data.error || "Erro ao salvar comentário");
                    }
                } catch {
                    alert("Erro ao salvar comentário");
                }
            });

            // Botão histórico completo
            const btnHistorico = form.querySelector('#btnHistoricoCompleto');
            if (btnHistorico) {
                const solicitacaoId = document.querySelector(`.btn-comentar[data-status="${statusId}"]`).dataset.solicitacao;
                btnHistorico.dataset.solicitacao = solicitacaoId;
                btnHistorico.addEventListener('click', () => openHistoricoModal(solicitacaoId));
            }
        }

        async function atualizarListaComentarios(statusId) {
            const listRes = await fetch(`/comentarios/${statusId}`);
            const tempDiv = document.createElement('div');
            tempDiv.innerHTML = await listRes.text();
            const newList = tempDiv.querySelector('#comentariosHistorico');
            if (newList) {
                modal.querySelector('#comentariosHistorico').innerHTML = newList.innerHTML;
            }
            return newList;
        }

        function atualizarContadorBotao(statusId, newList) {
            if (!newList) return;
            const validComments = newList.querySelectorAll('.comentario-item').length;
            const btn = document.querySelector(`.btn-comentar[data-status="${statusId}"]`);
            if (btn) {
                const spanQtd = btn.querySelector('.qtd-comentarios');
                if (spanQtd) {
                    spanQtd.textContent = validComments;
                } else {
                    btn.textContent = btn.textContent.replace(/\(\s*\d+\s*\)/, `(${validComments})`);
                }
            }
        }

        modal.addEventListener('click', async (e) => {
            const editarBtn = e.target.closest('.btn-editar-comentario');
            const excluirBtn = e.target.closest('.btn-excluir-comentario');
            const salvarBtn = e.target.closest('.btn-salvar-comentario');
            const cancelarBtn = e.target.closest('.btn-cancelar-comentario');
            const item = e.target.closest('.comentario-item');
            if (!item) return;

            const comentarioId = item.dataset.comentarioId;
            if (editarBtn) {
                const textoAtual = item.querySelector('.comentario-texto')?.textContent?.trim() || "";
                const textarea = item.querySelector('.comentario-edit-textarea');
                if (textarea) {
                    textarea.value = textoAtual;
                    item.classList.add('is-editing');
                    textarea.focus();
                }
                return;
            }

            if (cancelarBtn) {
                item.classList.remove('is-editing');
                return;
            }

            if (salvarBtn) {
                const textarea = item.querySelector('.comentario-edit-textarea');
                const textoAtual = item.querySelector('.comentario-texto')?.textContent?.trim() || "";
                const novoTexto = (textarea?.value || "").trim();
                if (!novoTexto) {
                    alert("Comentário não pode ficar vazio.");
                    return;
                }
                if (novoTexto === textoAtual) {
                    item.classList.remove('is-editing');
                    return;
                }

                const formData = new FormData();
                formData.append("comentario_id", comentarioId);
                formData.append("comentario_texto", novoTexto);
                const resp = await fetch("/comentarios/editar", { method: "POST", body: formData });
                const data = await resp.json();
                if (!data.success) {
                    alert(data.error || "Erro ao editar comentário");
                    return;
                }
                const newList = await atualizarListaComentarios(statusId);
                atualizarContadorBotao(statusId, newList);
                return;
            }

            if (excluirBtn) {
                if (!await confirmar("Excluir este comentário?")) return;
                const formData = new FormData();
                formData.append("comentario_id", comentarioId);
                const resp = await fetch("/comentarios/excluir", { method: "POST", body: formData });
                const data = await resp.json();
                if (!data.success) {
                    alert(data.error || "Erro ao excluir comentário");
                    return;
                }
                const newList = await atualizarListaComentarios(statusId);
                atualizarContadorBotao(statusId, newList);
            }
        });

    } catch {
        alert("Erro ao carregar comentários");
    }
}

// ============================
// Modal de Histórico Completo
// ============================
async function openHistoricoModal(solicitacaoId) {
    if (!solicitacaoId) {
        alert("Solicitação inválida!");
        return;
    }

    try {
        const res = await fetch(`/comentarios/historico/${solicitacaoId}`);
        if (!res.ok) {
            const text = await res.text();
            console.error("Erro na rota:", text);
            throw new Error("Erro ao carregar histórico completo");
        }

        const html = await res.text();

        let modal = document.getElementById('historicoModal');
        if (!modal) {
            modal = document.createElement('div');
            modal.id = 'historicoModal';
            modal.className = 'modal';
            document.body.appendChild(modal);
        }

        // Mesma moldura do modal de comentários da etapa (classes cmt-*), para
        // as duas telas não parecerem de sistemas diferentes.
        modal.innerHTML = `
            <div class="modal-content cmt cmt-hist">
                <header class="cmt-head">
                    <div>
                        <h3 class="cmt-titulo">Histórico de comentários</h3>
                        <p class="cmt-sub">Solicitação ${solicitacaoId}</p>
                    </div>
                    <button type="button" id="closeHistoricoModal" class="cmt-fechar"
                            aria-label="Fechar">&times;</button>
                </header>
                <div class="historico-list cmt-lista">${html}</div>
            </div>
        `;
        modal.style.display = 'flex';
        modal.dataset.solicitacaoId = solicitacaoId;

        // O histórico abre POR CIMA do modal de comentários, que continua ali
        // para o usuário voltar ao fechar. Sem isto os dois escurecimentos se
        // somavam e o fundo ficava quase preto.
        const modalComentario = document.getElementById('comentarioModal');
        if (modalComentario) modalComentario.classList.add('is-atras');

        function fecharHistorico() {
            modal.style.display = 'none';
            modal.innerHTML = '';
            if (modalComentario) modalComentario.classList.remove('is-atras');
        }

        async function atualizarHistoricoCompleto() {
            const listRes = await fetch(`/comentarios/historico/${modal.dataset.solicitacaoId}`);
            const newHtml = await listRes.text();
            const list = modal.querySelector('.historico-list');
            if (list) {
                list.innerHTML = newHtml;
            }
        }

        if (!modal.dataset.editBound) {
            modal.addEventListener('click', async (e) => {
                const editarBtn = e.target.closest('.btn-editar-comentario');
                const excluirBtn = e.target.closest('.btn-excluir-comentario');
                const salvarBtn = e.target.closest('.btn-salvar-comentario');
                const cancelarBtn = e.target.closest('.btn-cancelar-comentario');
                const item = e.target.closest('.comentario-item');
                if (!item) return;

                const comentarioId = item.dataset.comentarioId;
                if (editarBtn) {
                    const textoAtual = item.querySelector('.comentario-texto')?.textContent?.trim() || "";
                    const textarea = item.querySelector('.comentario-edit-textarea');
                    if (textarea) {
                        textarea.value = textoAtual;
                        item.classList.add('is-editing');
                        textarea.focus();
                    }
                    return;
                }

                if (cancelarBtn) {
                    item.classList.remove('is-editing');
                    return;
                }

                if (salvarBtn) {
                    const textarea = item.querySelector('.comentario-edit-textarea');
                    const textoAtual = item.querySelector('.comentario-texto')?.textContent?.trim() || "";
                    const novoTexto = (textarea?.value || "").trim();
                    if (!novoTexto) {
                        alert("Comentário não pode ficar vazio.");
                        return;
                    }
                    if (novoTexto === textoAtual) {
                        item.classList.remove('is-editing');
                        return;
                    }

                    const formData = new FormData();
                    formData.append("comentario_id", comentarioId);
                    formData.append("comentario_texto", novoTexto);
                    const resp = await fetch("/comentarios/editar", { method: "POST", body: formData });
                    const data = await resp.json();
                    if (!data.success) {
                        alert(data.error || "Erro ao editar comentário");
                        return;
                    }
                    await atualizarHistoricoCompleto();
                    return;
                }

                if (excluirBtn) {
                    if (!await confirmar("Excluir este comentário?")) return;
                    const formData = new FormData();
                    formData.append("comentario_id", comentarioId);
                    const resp = await fetch("/comentarios/excluir", { method: "POST", body: formData });
                    const data = await resp.json();
                    if (!data.success) {
                        alert(data.error || "Erro ao excluir comentário");
                        return;
                    }
                    await atualizarHistoricoCompleto();
                }
            });
            modal.dataset.editBound = "1";
        }

        modal.querySelector('#closeHistoricoModal')
             .addEventListener('click', fecharHistorico);

        modal.addEventListener('click', e => {
            if (e.target === modal) fecharHistorico();
        });

    } catch (err) {
        console.error(err);
        alert("Erro ao carregar histórico completo");
    }
}

// ============================
// Fecha modal de comentários clicando fora
// ============================
function initComentarioClose() {
    document.addEventListener('click', function (e) {
        const modal = document.getElementById('comentarioModal');
        if (modal && modal.style.display === 'flex') {
            const isInside = modal.contains(e.target);
            // Mesmo motivo do handler de abertura: o clique pode cair num
            // filho do botão, e aí classList no alvo não encontra a classe —
            // o modal fecharia no mesmo clique que o reabriu.
            const isBtnComentar = !!(e.target.closest && e.target.closest('.btn-comentar'));

            if (!isInside && !isBtnComentar) {
                const historico = modal.querySelector('#comentariosHistorico');
                let count = 0;

                if (historico) {
                    count = historico.querySelectorAll('.comentario-item').length;
                }

                const statusId = modal.dataset.statusId;
                modal.style.display = 'none';
                modal.innerHTML = '';

                const btn = document.querySelector(`.btn-comentar[data-status="${statusId}"]`);
                if (btn) {
                    const spanQtd = btn.querySelector('.qtd-comentarios');
                    if (spanQtd) {
                        spanQtd.textContent = count;
                    } else {
                        btn.textContent = btn.textContent.replace(/\(\s*\d+\s*\)/, `(${count})`);
                    }
                }
            }
        }
    });
}


// ======================================================
// Editor de comentário: contador e trava do botão
// ======================================================
function prepararEditorComentario(modal) {
    /* Fica aqui, e não no template, porque o modal é injetado com innerHTML —
       script dentro do HTML injetado não é executado pelo navegador. */
    const texto = modal.querySelector('#cmtTexto');
    const contador = modal.querySelector('#cmtContador');
    const enviar = modal.querySelector('#cmtEnviar');
    if (!texto || !enviar) { return; }

    const limite = parseInt(texto.getAttribute('maxlength'), 10) || 500;

    function atualizar() {
        const n = texto.value.length;
        if (contador) {
            contador.textContent = n + ' / ' + limite;
            contador.classList.toggle('is-limite', n >= limite);
        }
        // Só espaço em branco não conta como comentário.
        enviar.disabled = texto.value.trim().length === 0;
    }

    texto.addEventListener('input', atualizar);

    // Ctrl+Enter envia: quem registra vários recados seguidos não larga o teclado.
    texto.addEventListener('keydown', function (ev) {
        if ((ev.ctrlKey || ev.metaKey) && ev.key === 'Enter' && !enviar.disabled) {
            const form = modal.querySelector('#formComentario');
            if (form) { form.requestSubmit ? form.requestSubmit() : form.submit(); }
        }
    });

    atualizar();
    texto.focus();
}


// ======================================================
// Badge de contagem no cabeçalho do modal
// ======================================================
function atualizarBadgeModal(modal, total) {
    const badge = modal.querySelector('.cmt-badge');
    if (badge) { badge.textContent = total; }
}
