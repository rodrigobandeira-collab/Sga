// ===================================================
// 🔹 Configurações globais
// ===================================================
let currentSolicitacaoID = null;
let currentPacienteID = null;

const FETCH_URL = '/listar_anexos';
const POST_URL  = '/anexar_documentos_v2';
const MAX_NOME_ARQUIVO = 40;

// ===================================================
// 🔹 Abrir modal e carregar anexos
// ===================================================
function abrirModalAnexar(solicitacaoID, pacienteNome = '') {
    if (!solicitacaoID) {
        console.error('❌ SolicitacaoID indefinido');
        return;
    }

    currentSolicitacaoID = solicitacaoID;

    const modalEl = document.getElementById('modalAnexar');
    if (!modalEl) return;
    modalEl.style.display = 'flex';

    const titulo = document.getElementById('modalAnexarTitulo');
    if (titulo) {
        titulo.textContent = `📎 Anexos ${pacienteNome ? `- ${pacienteNome}` : ''}`;
    }

    const anexosContainer = document.getElementById('anexosContainer');
    anexosContainer.innerHTML = '<p>⏳ Carregando anexos...</p>';

    fetch(`${FETCH_URL}/${solicitacaoID}`)
        .then(res => res.json())
        .then(lista => {
            anexosContainer.innerHTML = '';

            if (!Array.isArray(lista) || lista.length === 0) {
                anexosContainer.innerHTML =
                    '<p style="color:#777;">Nenhum anexo encontrado.</p>';
                atualizarContagemAnexos(solicitacaoID, 0);
                return;
            }

            atualizarContagemAnexos(solicitacaoID, lista.length);

            lista.forEach((anexo, index) => {
                const nomeOriginal = anexo.AnexoNome || 'Sem nome';
                const nomeExibido =
                    nomeOriginal.length > MAX_NOME_ARQUIVO
                        ? nomeOriginal.substring(0, MAX_NOME_ARQUIVO - 3) + '...'
                        : nomeOriginal;

                const linha = document.createElement('div');
                linha.className = 'linha-anexo';
                linha.style.display = 'flex';
                linha.style.alignItems = 'center';
                linha.style.gap = '8px';
                linha.style.marginBottom = '6px';

                // 🔗 Abrir / visualizar
                const link = document.createElement('a');
                link.href = `/visualizar_anexo/${anexo.AnexoSolicitacaoID}`;
                link.textContent = `${index + 1}. ${nomeExibido}`;
                link.target = '_blank';
                link.title = nomeOriginal;
                link.style.flex = '1';
                link.style.textDecoration = 'none';
                link.style.color = '#0d6efd';
                link.style.whiteSpace = 'nowrap';
                link.style.overflow = 'hidden';
                link.style.textOverflow = 'ellipsis';

                // ✏️ Renomear
                const btnEdit = document.createElement('button');
                btnEdit.textContent = '✏️';
                btnEdit.title = 'Renomear';
                btnEdit.className = 'btn-acao';
                btnEdit.onclick = () =>
                    editarAnexo(anexo.AnexoSolicitacaoID, nomeOriginal);

                // 🗑️ Remover
                const btnDel = document.createElement('button');
                btnDel.textContent = '🗑️';
                btnDel.title = 'Excluir';
                btnDel.className = 'btn-acao';
                btnDel.onclick = () =>
                    removerAnexo(anexo.AnexoSolicitacaoID);

                linha.appendChild(link);
                linha.appendChild(btnEdit);
                linha.appendChild(btnDel);

                anexosContainer.appendChild(linha);
            });
        })
        .catch(err => {
            console.error('❌ Erro ao listar anexos:', err);
            anexosContainer.innerHTML =
                '<p style="color:red;">Erro ao carregar anexos.</p>';
        });
}

// ===================================================
// 🔹 Atualizar contagem de anexos
// ===================================================
function atualizarContagemAnexos(solicitacaoID, quantidade) {
    document.querySelectorAll('.btn-anexar, .btn-anexo-verde').forEach(btn => {
        const idBtn = btn.dataset.autorizacao || btn.dataset.solicitacao;
        if (String(idBtn) === String(solicitacaoID)) {
            const span = btn.querySelector('.qtd-anexos');
            if (span) span.textContent = quantidade;
        }
    });
}

// ===================================================
// 🔹 Enviar arquivos
// ===================================================
function enviarArquivos() {
    const input = document.getElementById('arquivos');
    if (!input || input.files.length === 0) {
        alert('⚠️ Selecione ao menos um arquivo.');
        return;
    }

    const formData = new FormData();
    formData.append('SolicitacaoID', currentSolicitacaoID);

    Array.from(input.files).forEach(file =>
        formData.append('arquivos', file)
    );

    fetch(POST_URL, { method: 'POST', body: formData })
        .then(res => res.json())
        .then(resp => {
            if (resp.status === 'ok') {
                alert('✅ Arquivos enviados com sucesso!');
                input.value = '';
                abrirModalAnexar(currentSolicitacaoID);
            } else {
                alert('❌ Erro: ' + (resp.msg || 'Falha no envio'));
            }
        })
        .catch(err => {
            console.error('❌ Erro no upload:', err);
            alert('Erro ao enviar arquivos.');
        });
}

// ===================================================
// 🔹 Renomear anexo
// ===================================================
async function editarAnexo(anexoId, nomeAntigo) {
    const novoNome = window.perguntar
        ? await window.perguntar({ titulo: "Novo nome do anexo", valor: nomeAntigo || "", linhas: 1, ok: "Renomear" })
        : prompt('Novo nome do anexo:', nomeAntigo);
    if (!novoNome || !novoNome.trim()) return;

    fetch(`/editar_anexo/${anexoId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ nome: novoNome.trim() })
    })
        .then(res => res.json())
        .then(resp => {
            if (resp.status === 'ok') {
                alert('✅ Nome alterado!');
                abrirModalAnexar(currentSolicitacaoID);
            } else {
                alert('❌ Erro: ' + (resp.msg || 'Não foi possível renomear'));
            }
        })
        .catch(err => console.error('Erro ao renomear:', err));
}

// ===================================================
// 🔹 Remover anexo
// ===================================================
async function removerAnexo(anexoId) {
    if (!await confirmar('Remover este anexo?')) return;

    fetch(`/remover_anexo/${anexoId}`, { method: 'DELETE' })
        .then(res => res.json())
        .then(resp => {
            if (resp.status === 'ok') {
                alert('🗑️ Anexo removido!');
                abrirModalAnexar(currentSolicitacaoID);
            } else {
                alert('❌ Erro: ' + (resp.msg || 'Falha ao excluir'));
            }
        })
        .catch(err => console.error('Erro ao excluir:', err));
}

// ===================================================
// 🔹 Fechar modal
// ===================================================
document.addEventListener('click', e => {
    const modalEl = document.getElementById('modalAnexar');
    if (!modalEl) return;

    if (e.target.id === 'fecharBtn' || e.target === modalEl) {
        modalEl.style.display = 'none';
    }
});

// ===================================================
// 🔹 Inicialização
// ===================================================
document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('.btn-anexar').forEach(btn => {
        btn.addEventListener('click', () => {
            const solicitacaoID = btn.dataset.autorizacao || btn.dataset.solicitacao;
            const pacienteNome = btn.dataset.pacienteNome || '';
            abrirModalAnexar(solicitacaoID, pacienteNome);
        });
    });

    const enviarBtn = document.getElementById('enviarBtn');
    if (enviarBtn) enviarBtn.addEventListener('click', enviarArquivos);
});
