// =========================================================
// 🔹 Inicialização (Correção do erro de Race Condition aqui)
// =========================================================
document.addEventListener("DOMContentLoaded", () => {
    // Inicializa na aba vinda da URL (?aba=usuarios|orientadores); padrão: usuarios.
    const abaInicial = new URLSearchParams(location.search).get("aba") || "usuarios";
    abrirAba(document.getElementById(abaInicial) ? abaInicial : "usuarios");

    // Configura o fechamento dos modais ao clicar no fundo
    const modais = ["modalUsuario", "modalOrientador", "modalAutorizador", "modalMedico", "modalPerfil", "modalStatus", "modalIncluirDestino", "modalTela", "modalMenuEtapa"];
    modais.forEach(modalId => {
        const modal = document.getElementById(modalId);
        if (modal) {
            modal.addEventListener("click", e => {
                if (e.target === modal) {
                    const fecharFn = window[`fechar${modalId.charAt(5).toUpperCase() + modalId.slice(6)}`];
                    if (fecharFn) fecharFn();
                }
            });
        }
    });
});

// =========================================================
// 🔹 Pesquisa nas abas (por nome ou ID)
// =========================================================
const TABELA_MAP = {
    usuarios: "tabelaUsuarios",
    orientadores: "tabelaOrientadores",
    autorizadores: "tabelaAutorizadores",
    medicos: "tabelaMedicos",
    perfis: "tabelaPerfis"
};

function filtrarTabela(abaId) {
    const inputId = "search" + abaId.charAt(0).toUpperCase() + abaId.slice(1);
    const input = document.getElementById(inputId);
    const tabelaId = TABELA_MAP[abaId];
    if (!input || !tabelaId) return;

    const termo = (input.value || "").trim().toLowerCase();
    const tabela = document.getElementById(tabelaId);
    if (!tabela) return;

    // Filtro opcional por marca (select filtroMarca<Aba>) e contador (<aba>Contagem).
    const marca = document.getElementById("filtroMarca" + inputId.slice(6))?.value || "";
    const linhas = Array.from(tabela.querySelectorAll("tbody tr")).filter(tr => !tr.querySelector(".empty-state"));
    let visiveis = 0;
    linhas.forEach(tr => {
        const texto = tr.textContent || "";
        const okTermo = !termo || texto.toLowerCase().includes(termo);
        const okMarca = !marca || (tr.dataset.marcas || "").split(", ").includes(marca);
        const match = okTermo && okMarca;
        tr.style.display = match ? "" : "none";
        if (match) visiveis++;
    });

    const cont = document.getElementById(abaId + "Contagem");
    if (cont) cont.textContent = visiveis === linhas.length
        ? `${linhas.length} registro${linhas.length !== 1 ? "s" : ""}`
        : `Mostrando ${visiveis} de ${linhas.length}`;
}

function filtrarPorTexto(containerId, inputId) {
    const input = document.getElementById(inputId);
    const container = document.getElementById(containerId);
    if (!input || !container) return;

    const termo = (input.value || "").trim().toLowerCase();
    const itens = container.querySelectorAll(".fluxo-card, .menu-etapa-card, .tela-card, .card-item, .menu-etapa-item, [data-searchable]");
    if (itens.length > 0) {
        itens.forEach(el => {
            const texto = el.textContent || "";
            el.style.display = !termo || texto.toLowerCase().includes(termo) ? "" : "none";
        });
    } else {
        const filhos = container.children;
        for (let i = 0; i < filhos.length; i++) {
            const el = filhos[i];
            if (el.classList && el.classList.contains("empty-state")) continue;
            const texto = el.textContent || "";
            el.style.display = !termo || texto.toLowerCase().includes(termo) ? "" : "none";
        }
    }
}

function filtrarVinculos() {
    const input = document.getElementById("searchVinculos");
    const termo = (input.value || "").trim().toLowerCase();
    const selects = ["usuarioOrientador", "orientadorSelect", "usuarioAutorizador", "autorizadorSelect", "usuarioMedico", "medicoSelect", "usuarioSecretaria"];
    selects.forEach(id => {
        const sel = document.getElementById(id);
        if (!sel) return;
        Array.from(sel.options).forEach(opt => {
            if (opt.value === "") {
                opt.style.display = "";
                return;
            }
            const texto = (opt.text || "").toLowerCase();
            opt.style.display = !termo || texto.includes(termo) ? "" : "none";
        });
    });
}

// =========================================================
// 🔹 Abas (Tabs)
// =========================================================
function abrirAba(id) {
    document.querySelectorAll(".aba").forEach(a => a.classList.remove("active"));
    document.querySelectorAll(".tabs .tab").forEach(t => t.classList.remove("active"));

    const abaAtiva = document.getElementById(id);
    const botaoAtivo = document.getElementById("tab-" + id) || document.querySelector(".tab[onclick*=\"" + id + "\"]");

    if (abaAtiva) abaAtiva.classList.add("active");
    if (botaoAtivo) botaoAtivo.classList.add("active");

    document.querySelectorAll(".tabs .tab").forEach(t => t.setAttribute("aria-selected", "false"));
    if (botaoAtivo) botaoAtivo.setAttribute("aria-selected", "true");
}

// =========================================================
// 🔹 Modal de Usuário
// =========================================================
// Usuários agora são só locais (login + senha do SGI): sem acesso por domínio
// (AD) e sem marcas por usuário — as marcas vêm do perfil no login. As marcas
// que um usuário já tinha continuam gravadas: o editar guarda e o salvar
// reenvia, porque o backend apaga e regrava usuario_marcas a cada PUT.
let marcasUsuarioAtuais = [];
function marcarAreasUsuario(marcas) {
    document.querySelectorAll("input[name='areaUsuario']").forEach(c => { c.checked = marcas.includes(c.value); });
}

function toggleLoginTipoUsuario() {
    const senhaInput = document.getElementById("senhaUsuario");
    const hintSenha = document.getElementById("hintSenhaUsuario");
    const isEdit = !!document.getElementById("usuarioId")?.value;
    const tinhaSenha = senhaInput?.dataset.tinhaSenha === "1";

    if (senhaInput) {
        senhaInput.required = !isEdit || !tinhaSenha;
        senhaInput.placeholder = isEdit && tinhaSenha ? "Deixe em branco para manter" : "Senha de acesso";
    }
    if (hintSenha) hintSenha.textContent = !isEdit
        ? "Obrigatória no cadastro."
        : tinhaSenha
            ? "Preencha só para trocar a senha."
            : "Este usuário ainda não tem senha local: defina uma para ele conseguir entrar.";
}

function abrirModalUsuario() {
    const form = document.getElementById("formUsuario");
    if (!form) return console.error("❌ Formulário de usuário não encontrado.");

    form.reset();
    document.getElementById("usuarioId").value = "";
    document.getElementById("tituloModalUsuario").innerText = "Novo usuário";
    document.getElementById("senhaUsuario").dataset.tinhaSenha = "0";
    marcasUsuarioAtuais = [];
    marcarAreasUsuario(["MAX DAY OFTALMO"]);   // usuário novo: oftalmologia, como sempre foi
    toggleLoginTipoUsuario();
    // Formulário limpo: o login volta a ser sugerido pelo nome.
    if (window.__loginSugeridoReiniciar) window.__loginSugeridoReiniciar(false);
    // Sem perfil escolhido, o bloco de acesso fica escondido.
    if (window.__acessoPerfilRecarregar) window.__acessoPerfilRecarregar();

    const modal = document.getElementById("modalUsuario");
    if (modal) modal.style.display = "flex";
}

function fecharModalUsuario() {
    const modal = document.getElementById("modalUsuario");
    if (modal) modal.style.display = "none";
}

// =========================================================
// 🔹 Modal de Orientador (com correção definitiva)
// =========================================================
function abrirModalOrientador() {
    const modal = document.getElementById("modalOrientador");
    const form = document.getElementById("formOrientador");

    if (!modal || !form) {
        console.error("❌ Modal ou formulário de orientador não encontrado!");
        return;
    }

    form.reset();
    document.getElementById("orientadorId").value = "";
    document.getElementById("tituloModalOrientador").innerText = "Novo orientador";
    modal.style.display = "flex";
}

function fecharModalOrientador() {
    const modal = document.getElementById("modalOrientador");
    if (modal) modal.style.display = "none";
}

// =========================================================
// 🔹 CRUD de Usuários
// =========================================================
async function editarUsuario(id) {
    try {
        const resp = await fetch(`/configuracoes/usuario/${id}`);
        const data = await resp.json();
        if (!data.success) return alert("Erro ao carregar usuário.");

        const u = data.usuario;
        document.getElementById("usuarioId").value = u.UsuarioID;
        document.getElementById("nomeUsuario").value = u.Nome || "";
        document.getElementById("emailUsuario").value = u.Email || "";
        document.getElementById("telefoneUsuario").value = u.Telefone || "";
        document.getElementById("perfilUsuario").value = u.PerfilID || "";
        document.getElementById("loginUsuario").value = u.Login || "";
        const campoMV = document.getElementById("usuarioMV");
        if (campoMV) campoMV.value = u.UsuarioMV || "";
        document.getElementById("senhaUsuario").value = "";
        document.getElementById("senhaUsuario").dataset.tinhaSenha = u.TemLocal ? "1" : "0";
        marcasUsuarioAtuais = Array.isArray(data.marcas) ? data.marcas : [];
        // Sem marca gravada o login assume MAX DAY OFTALMO: a tela mostra o mesmo.
        marcarAreasUsuario(marcasUsuarioAtuais.length ? marcasUsuarioAtuais : ["MAX DAY OFTALMO"]);
        toggleLoginTipoUsuario();

        // Edição: o login existente manda, e corrigir o nome não pode trocá-lo.
        if (window.__loginSugeridoReiniciar) window.__loginSugeridoReiniciar(true);
        // O perfil foi preenchido por código: o "change" não dispara sozinho.
        if (window.__acessoPerfilRecarregar) window.__acessoPerfilRecarregar();

        document.getElementById("tituloModalUsuario").innerText = "Editar usuário";
        document.getElementById("modalUsuario").style.display = "flex";
    } catch (err) {
        console.error("❌ Erro ao editar usuário:", err);
        alert("Erro ao carregar usuário.");
    }
}

async function salvarUsuario(e) {
    e.preventDefault();

    const id = document.getElementById("usuarioId").value;
    const nome = document.getElementById("nomeUsuario").value;
    const email = document.getElementById("emailUsuario").value;
    const telefone = document.getElementById("telefoneUsuario").value;
    const perfil = document.getElementById("perfilUsuario").value;
    // Áreas de cirurgia saem dos checkboxes; as outras marcas (SUS etc.) ficam como estavam.
    const AREAS = ["MAX DAY OFTALMO", "MAX DAY HOSPITAL"];
    const areas = [...document.querySelectorAll("input[name='areaUsuario']:checked")].map(c => c.value);
    if (!areas.length) return alert("Marque ao menos uma área de cirurgia (Oftalmologia ou Cirurgia geral).");
    const marcas = [...new Set(marcasUsuarioAtuais.filter(m => !AREAS.includes(m)).concat(areas))];
    const temAD = false;
    const temLocal = true;
    const login = document.getElementById("loginUsuario").value.trim();
    const senha = document.getElementById("senhaUsuario").value;

    const method = id ? "PUT" : "POST";
    const url = id ? `/configuracoes/usuario/${id}` : `/configuracoes/usuario`;

    if (!login) return alert("Informe o login.");

    const usuarioMV = (document.getElementById("usuarioMV")?.value || "").trim();

    const body = { Nome: nome, Email: email, Telefone: telefone, PerfilID: perfil, Marcas: marcas, TemAD: temAD, TemLocal: temLocal, Login: login, UsuarioMV: usuarioMV };
    if (senha) body.Senha = senha;

    try {
        const resp = await fetch(url, {
            method,
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body)
        });

        const data = await resp.json();
        if (data.success) {
            // Usuário novo: grava os vínculos (médico, orientador, autorizador) marcados no mesmo formulário.
            if (!id && data.usuario_id && window.__vinculosDoNovoUsuario) {
                await window.__vinculosDoNovoUsuario(data.usuario_id);
            }
            alert("✅ Usuário salvo!");
            fecharModalUsuario();
            location.reload();
        } else {
            alert("Erro: " + (data.error || "Falha desconhecida."));
        }
    } catch (err) {
        console.error("❌ Erro ao salvar usuário:", err);
        alert("Falha na comunicação com o servidor.");
    }
}

async function desativarUsuario(id) {
    if (!await confirmar("Desativar este usuário? Ele deixará de aparecer na lista.")) return;
    try {
        const resp = await fetch(`/configuracoes/usuario/${id}/desativar`, { method: "POST" });
        const data = await resp.json();
        if (data.success) {
            alert("✅ Usuário desativado.");
            location.reload();
        } else alert(data.error || "Erro ao desativar usuário.");
    } catch (err) {
        console.error("❌ Erro ao desativar usuário:", err);
        alert("Falha na comunicação com o servidor.");
    }
}

// =========================================================
// 🔹 CRUD de Orientadores
// =========================================================
async function salvarOrientador(e) {
    e.preventDefault();

    const id = document.getElementById("orientadorId").value;
    const nome = document.getElementById("nomeOrientador").value;
    const marcas = [...document.querySelectorAll("input[name='marcasOrientador']:checked")].map(x => x.value);

    const payload = { OrientadorNome: nome, Marcas: marcas };
    const url = id ? `/configuracoes/orientador/${id}` : `/configuracoes/orientador`;
    const method = id ? "PUT" : "POST";

    try {
        const resp = await fetch(url, {
            method,
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });
        const data = await resp.json();

        if (data.success) {
            alert("✅ Orientador salvo com sucesso!");
            fecharModalOrientador();
            location.reload();
        } else {
            alert("❌ Erro ao salvar orientador: " + (data.error || ""));
        }
    } catch (err) {
        console.error("❌ Erro ao salvar orientador:", err);
        alert("Falha na comunicação com o servidor.");
    }
}

async function editarOrientador(id) {
    try {
        const resp = await fetch(`/configuracoes/orientador/${id}`);
        const data = await resp.json();
        if (!data.success) return alert("Erro ao carregar orientador.");

        const o = data.orientador;
        document.getElementById("orientadorId").value = o.OrientadorID;
        document.getElementById("nomeOrientador").value = o.OrientadorNome;

        document.querySelectorAll("input[name='marcasOrientador']").forEach(chk => {
            chk.checked = data.marcas.includes(chk.value);
        });

        document.getElementById("tituloModalOrientador").innerText = "Editar orientador";
        document.getElementById("modalOrientador").style.display = "flex";
    } catch (err) {
        console.error("❌ Erro ao editar orientador:", err);
        alert("Erro ao carregar dados do orientador.");
    }
}

async function desativarOrientador(id) {
    if (!await confirmar("Desativar este orientador? Ele deixará de aparecer na lista.")) return;

    try {
        const resp = await fetch(`/configuracoes/orientador/${id}/desativar`, { method: "POST" });
        const data = await resp.json();

        if (data.success) {
            alert("✅ Orientador desativado.");
            location.reload();
        } else {
            alert(data.error || "Erro ao desativar orientador.");
        }
    } catch (err) {
        console.error("❌ Erro ao desativar orientador:", err);
        alert("Falha na comunicação com o servidor.");
    }
}

// =========================================================
// 🔹 Vínculos (Orientador / Autorizador / Médico)
// =========================================================
async function salvarVinculo(e, tipo) {
    e.preventDefault();
    const usuarioSelect = tipo === "orientador" ? document.getElementById("usuarioOrientador") : document.getElementById("usuarioAutorizador");
    const destinoSelect = tipo === "orientador" ? document.getElementById("orientadorSelect") : document.getElementById("autorizadorSelect");
    
    if (!usuarioSelect || !destinoSelect) {
        console.error("Campos de vínculo não encontrados:", { usuarioSelect, destinoSelect });
        return alert("Campos de vínculo não encontrados.");
    }

    const usuario = usuarioSelect.value;
    const destino = destinoSelect.value;
    
    if (!usuario || !destino) {
        return alert("Selecione um usuário e um " + (tipo === "orientador" ? "orientador" : "autorizador") + ".");
    }
    
    const url = tipo === "orientador" ? "/configuracoes/vinculo_orientador" : "/configuracoes/vinculo_autorizador";
    const nome = tipo === "orientador" ? "Orientador" : "Autorizador";

    try {
        console.log(`[VINCULO] Enviando vínculo ${tipo}:`, { UsuarioID: usuario, DestinoID: destino });
        const resp = await fetch(url, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ UsuarioID: parseInt(usuario), DestinoID: parseInt(destino) })
        });
        const data = await resp.json();
        console.log(`[VINCULO] Resposta do servidor:`, data);
        
        if (data.success) {
            alert(`✅ ${nome} vinculado com sucesso.`);
            location.reload();
        } else {
            alert(data.error || `Erro ao vincular ${nome.toLowerCase()}.`);
        }
    } catch (err) {
        console.error("❌ Erro ao salvar vínculo:", err);
        alert("Falha na comunicação com o servidor: " + err.message);
    }
}

async function removerVinculo(tipo) {
    let usuarioSelect, nome;
    if (tipo === "orientador") {
        usuarioSelect = document.getElementById("usuarioOrientador");
        nome = "Orientador";
    } else if (tipo === "autorizador") {
        usuarioSelect = document.getElementById("usuarioAutorizador");
        nome = "Autorizador";
    } else if (tipo === "medico") {
        usuarioSelect = document.getElementById("usuarioMedico");
        nome = "Médico";
    } else {
        return alert("Tipo de vínculo inválido.");
    }

    if (!usuarioSelect || !usuarioSelect.value) {
        return alert("Selecione um usuário primeiro.");
    }

    const usuarioId = usuarioSelect.value;
    
    if (!await confirmar(`Remover vínculo de ${nome.toLowerCase()} deste usuário?`)) {
        return;
    }

    try {
        let url;
        if (tipo === "medico") {
            url = "/configuracoes/vinculo_medico/remover";
        } else {
            url = tipo === "orientador" ? "/configuracoes/vinculo_orientador/remover" : "/configuracoes/vinculo_autorizador/remover";
        }

        console.log(`[REMOVER_VINCULO] Removendo vínculo ${tipo} para usuário ${usuarioId}`);
        const resp = await fetch(url, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ UsuarioID: parseInt(usuarioId) })
        });
        const data = await resp.json();
        console.log(`[REMOVER_VINCULO] Resposta do servidor:`, data);
        
        if (data.success) {
            alert(`✅ Vínculo de ${nome.toLowerCase()} removido com sucesso.`);
            location.reload();
        } else {
            alert(data.error || `Erro ao remover vínculo de ${nome.toLowerCase()}.`);
        }
    } catch (err) {
        console.error("❌ Erro ao remover vínculo:", err);
        alert("Falha na comunicação com o servidor: " + err.message);
    }
}

// Preenche selects com valores existentes ao selecionar usuário
document.addEventListener("DOMContentLoaded", () => {
    const usuarioOrientador = document.getElementById("usuarioOrientador");
    const orientadorSelect = document.getElementById("orientadorSelect");
    if (usuarioOrientador && orientadorSelect) {
        usuarioOrientador.addEventListener("change", function() {
            const option = this.options[this.selectedIndex];
            if (option && option.hasAttribute("data-orientador")) {
                orientadorSelect.value = option.getAttribute("data-orientador");
            } else {
                orientadorSelect.value = "";
            }
        });
    }

    const usuarioAutorizador = document.getElementById("usuarioAutorizador");
    const autorizadorSelect = document.getElementById("autorizadorSelect");
    if (usuarioAutorizador && autorizadorSelect) {
        usuarioAutorizador.addEventListener("change", function() {
            const option = this.options[this.selectedIndex];
            if (option && option.hasAttribute("data-autorizador")) {
                autorizadorSelect.value = option.getAttribute("data-autorizador");
            } else {
                autorizadorSelect.value = "";
            }
        });
    }

    const usuarioMedico = document.getElementById("usuarioMedico");
    const medicoSelect = document.getElementById("medicoSelect");
    if (usuarioMedico && medicoSelect) {
        usuarioMedico.addEventListener("change", function() {
            const option = this.options[this.selectedIndex];
            if (option && option.hasAttribute("data-medico")) {
                medicoSelect.value = option.getAttribute("data-medico");
            } else {
                medicoSelect.value = "";
            }
        });
    }
});

// =========================================================
// 🔹 Secretária de médico: um usuário, vários médicos
// =========================================================
function _caixasSecretaria() {
    return Array.from(document.querySelectorAll("#secretariaMedicos input[type=checkbox]"));
}

function contarMedicosSecretaria() {
    const n = _caixasSecretaria().filter(c => c.checked).length;
    const qtd = document.getElementById("secretariaQtd");
    if (qtd) qtd.textContent = n ? `· ${n} marcado${n > 1 ? "s" : ""}` : "";
}

function filtrarMedicosSecretaria(termo) {
    const t = (termo || "").trim().toLowerCase();
    document.querySelectorAll("#secretariaMedicos label[data-nome]").forEach(l => {
        // Marcado sempre à vista: filtrar não pode esconder o que vai ser salvo.
        const marcado = l.querySelector("input")?.checked;
        l.style.display = !t || marcado || l.dataset.nome.includes(t) ? "" : "none";
    });
}

function _carregarMedicosSecretaria() {
    const sel = document.getElementById("usuarioSecretaria");
    const opt = sel && sel.options[sel.selectedIndex];
    const cods = ((opt && opt.dataset.medicos) || "").split(",").filter(Boolean);
    _caixasSecretaria().forEach(c => { c.checked = cods.includes(c.value); });
    contarMedicosSecretaria();
    filtrarMedicosSecretaria(document.getElementById("secretariaBuscaMedico")?.value);
}

document.addEventListener("DOMContentLoaded", () => {
    document.getElementById("usuarioSecretaria")?.addEventListener("change", _carregarMedicosSecretaria);
});

async function _enviarVinculoSecretaria(usuarioId, cods) {
    try {
        const resp = await fetch("/configuracoes/vinculo_secretaria", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ UsuarioID: parseInt(usuarioId), MedicoCods: cods })
        });
        const data = await resp.json().catch(() => ({}));
        if (resp.ok && data.success) {
            alert((cods.length ? `✅ ${cods.length} médico(s) vinculado(s).` : "✅ Vínculos removidos.")
                  + (data.aviso ? "\n\n" + data.aviso : ""));
            location.reload();
        } else {
            alert(data.error || "Erro ao salvar os médicos da secretária.");
        }
    } catch (err) {
        console.error("❌ Erro ao vincular médicos da secretária:", err);
        alert("Falha na comunicação com o servidor: " + err.message);
    }
}

async function salvarVinculoSecretaria(e) {
    e.preventDefault();
    const usuarioId = document.getElementById("usuarioSecretaria")?.value;
    if (!usuarioId) return alert("Selecione um usuário.");
    const cods = _caixasSecretaria().filter(c => c.checked).map(c => c.value);
    if (!cods.length) return alert("Marque ao menos um médico (ou use Remover todos).");
    await _enviarVinculoSecretaria(usuarioId, cods);
}

async function limparVinculoSecretaria() {
    const usuarioId = document.getElementById("usuarioSecretaria")?.value;
    if (!usuarioId) return alert("Selecione um usuário.");
    if (!confirm("Remover todos os médicos deste usuário?")) return;
    await _enviarVinculoSecretaria(usuarioId, []);
}

async function salvarMedico(e) {
    e.preventDefault();
    const cod = document.getElementById("medicoCod")?.value?.trim();
    const nome = document.getElementById("medicoNome")?.value?.trim();
    if (!cod || !nome) return alert("Preencha código e nome do médico.");

    try {
        const resp = await fetch("/configuracoes/medico", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ MedicoCod: cod, MedicoNome: nome })
        });
        const data = await resp.json();
        if (data.success) {
            alert("✅ Médico cadastrado.");
            location.reload();
        } else {
            alert(data.error || "Erro ao cadastrar médico.");
        }
    } catch (err) {
        console.error("❌ Erro ao cadastrar médico:", err);
        alert("Falha na comunicação com o servidor.");
    }
}

async function salvarVinculoMedico(e) {
    e.preventDefault();
    const usuarioId = document.getElementById("usuarioMedico")?.value;
    const medicoCod = document.getElementById("medicoSelect")?.value?.trim();
    
    if (!usuarioId) {
        return alert("Selecione um usuário.");
    }
    if (!medicoCod) {
        return alert("Selecione um médico.");
    }

    try {
        console.log("[VINCULO] Enviando vínculo médico:", { UsuarioID: usuarioId, MedicoCod: medicoCod });
        const resp = await fetch("/configuracoes/vinculo_medico", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ UsuarioID: parseInt(usuarioId), MedicoCod: medicoCod })
        });
        const data = await resp.json();
        console.log("[VINCULO] Resposta do servidor:", data);
        
        if (data.success) {
            alert("✅ Médico vinculado com sucesso.");
            location.reload();
        } else {
            alert(data.error || "Erro ao vincular médico.");
        }
    } catch (err) {
        console.error("❌ Erro ao vincular médico:", err);
        alert("Falha na comunicação com o servidor: " + err.message);
    }
}

// =========================================================
// 🔹 CRUD de Autorizadores
// =========================================================
function abrirModalAutorizador() {
    const form = document.getElementById("formAutorizador");
    if (!form) return console.error("❌ Formulário de autorizador não encontrado.");
    form.reset();
    document.getElementById("autorizadorId").value = "";
    document.getElementById("tituloModalAutorizador").innerHTML = '<i class="fa-solid fa-user-check"></i> Novo Autorizador';
    document.getElementById("modalAutorizador").style.display = "flex";
}

function fecharModalAutorizador() {
    document.getElementById("modalAutorizador").style.display = "none";
}

async function editarAutorizador(id) {
    try {
        const resp = await fetch(`/configuracoes/autorizador/${id}`);
        const data = await resp.json();
        if (!data.success) return alert("Erro ao carregar autorizador.");
        const a = data.autorizador;
        document.getElementById("autorizadorId").value = a.AutorizadorID;
        document.getElementById("nomeAutorizador").value = a.AutorizadorNome;
        document.getElementById("tituloModalAutorizador").innerHTML = '<i class="fa-solid fa-user-check"></i> Editar Autorizador';
        document.getElementById("modalAutorizador").style.display = "flex";
    } catch (err) {
        console.error("❌ Erro ao editar autorizador:", err);
        alert("Erro ao carregar autorizador.");
    }
}

async function salvarAutorizador(e) {
    e.preventDefault();
    const id = document.getElementById("autorizadorId").value;
    const nome = document.getElementById("nomeAutorizador").value.trim();
    if (!nome) return alert("Nome do autorizador é obrigatório.");
    const method = id ? "PUT" : "POST";
    const url = id ? `/configuracoes/autorizador/${id}` : `/configuracoes/autorizador`;
    try {
        const resp = await fetch(url, {
            method,
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ AutorizadorNome: nome })
        });
        const data = await resp.json();
        if (data.success) {
            alert("✅ Autorizador salvo!");
            fecharModalAutorizador();
            location.reload();
        } else {
            alert("Erro: " + (data.error || "Falha desconhecida."));
        }
    } catch (err) {
        console.error("❌ Erro ao salvar autorizador:", err);
        alert("Falha na comunicação com o servidor.");
    }
}

async function desativarAutorizador(id) {
    if (!await confirmar("Desativar este autorizador?")) return;
    try {
        const resp = await fetch(`/configuracoes/autorizador/${id}/desativar`, { method: "POST" });
        const data = await resp.json();
        if (data.success) {
            alert("✅ Autorizador desativado.");
            location.reload();
        } else alert(data.error || "Erro ao desativar autorizador.");
    } catch (err) {
        console.error("❌ Erro ao desativar autorizador:", err);
        alert("Falha na comunicação com o servidor.");
    }
}

// =========================================================
// 🔹 CRUD de Médicos (Modal)
// =========================================================
// O médico é escolhido no cadastro de prestadores do MV (/buscar_medico):
// grava o CD_PRESTADOR e o nome como estão lá — os mesmos das solicitações,
// que é por onde o modo médico filtra o Histórico.
let medicoBuscaTimer = null;
let medicoBuscaSeq = 0;

function medicoEscolher(m) {
    document.getElementById("medicoCodMV").value = m ? String(m.MedicoCod) : "";
    document.getElementById("medicoNomeModal").value = m ? (m.MedicoNome || "").trim() : "";
    const caixa = document.getElementById("medicoEscolhido");
    caixa.hidden = !m;
    if (m) {
        document.getElementById("medicoEscolhidoNome").textContent = (m.MedicoNome || "").trim();
        document.getElementById("medicoEscolhidoInfo").textContent =
            "código MV " + m.MedicoCod + (m.MedicoConselho ? " · CRM " + m.MedicoConselho : "");
    }
}

function medicoFecharLista() {
    const lista = document.getElementById("medicoListaMV");
    lista.hidden = true;
    lista.replaceChildren();
    document.getElementById("medicoBuscaMV").setAttribute("aria-expanded", "false");
}

async function medicoBuscar(termo) {
    const estado = document.getElementById("medicoEstadoMV");
    const lista = document.getElementById("medicoListaMV");
    const seq = ++medicoBuscaSeq;
    if (termo.length < 2) {
        medicoFecharLista();
        estado.textContent = "Digite ao menos 2 letras do nome, ou o código.";
        return;
    }
    estado.textContent = "Buscando no MV…";
    try {
        const resp = await fetch("/buscar_medico?q=" + encodeURIComponent(termo));
        if (!resp.ok) throw new Error();
        const itens = await resp.json();
        if (seq !== medicoBuscaSeq) return;      // chegou depois de uma busca mais nova
        lista.replaceChildren();
        itens.forEach((m, i) => {
            const li = document.createElement("li");
            li.setAttribute("role", "option");
            li.id = "medicoOpc" + i;
            const nome = document.createElement("strong");
            nome.textContent = (m.MedicoNome || "").trim();
            const info = document.createElement("span");
            info.textContent = "cód. " + m.MedicoCod + (m.MedicoConselho ? " · CRM " + m.MedicoConselho : "");
            li.append(nome, info);
            li.addEventListener("mousedown", ev => { ev.preventDefault(); medicoEscolher(m); medicoFecharLista();
                document.getElementById("medicoBuscaMV").value = ""; estado.textContent = "Médico escolhido. Salve para cadastrar."; });
            lista.appendChild(li);
        });
        lista.hidden = !itens.length;
        document.getElementById("medicoBuscaMV").setAttribute("aria-expanded", itens.length ? "true" : "false");
        estado.textContent = itens.length ? itens.length + " encontrado(s). Clique para escolher." : "Nenhum médico ativo no MV com esse nome ou código.";
    } catch (err) {
        if (seq === medicoBuscaSeq) estado.textContent = "Não foi possível consultar o MV agora. Tente de novo.";
    }
}

function medicoPrepararBusca() {
    const campo = document.getElementById("medicoBuscaMV");
    if (!campo || campo.dataset.ligado) return;
    campo.dataset.ligado = "1";
    campo.addEventListener("input", () => {
        clearTimeout(medicoBuscaTimer);
        medicoBuscaTimer = setTimeout(() => medicoBuscar(campo.value.trim()), 250);
    });
    campo.addEventListener("keydown", ev => {
        const lista = document.getElementById("medicoListaMV");
        const opcs = [...lista.querySelectorAll("li")];
        if (!opcs.length) return;
        let i = opcs.findIndex(o => o.classList.contains("is-ativo"));
        if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
            ev.preventDefault();
            i = ev.key === "ArrowDown" ? Math.min(i + 1, opcs.length - 1) : Math.max(i - 1, 0);
            opcs.forEach((o, j) => o.classList.toggle("is-ativo", j === i));
            campo.setAttribute("aria-activedescendant", opcs[i].id);
        } else if (ev.key === "Enter" && i >= 0) {
            ev.preventDefault();
            opcs[i].dispatchEvent(new MouseEvent("mousedown"));
        } else if (ev.key === "Escape") {
            medicoFecharLista();
        }
    });
    campo.addEventListener("blur", () => setTimeout(medicoFecharLista, 150));
}

function abrirModalMedico() {
    const form = document.getElementById("formMedico");
    if (!form) return console.error("❌ Formulário de médico não encontrado.");
    form.reset();
    document.getElementById("medicoCodEdit").value = "";
    medicoEscolher(null);
    medicoPrepararBusca();
    medicoFecharLista();
    document.getElementById("medicoEstadoMV").textContent = "Busca no cadastro de prestadores ativos do MV.";
    document.getElementById("tituloModalMedico").innerHTML = '<i class="fa-solid fa-user-nurse"></i> Novo Médico';
    document.getElementById("modalMedico").style.display = "flex";
    document.getElementById("medicoBuscaMV").focus();
}

function fecharModalMedico() {
    document.getElementById("modalMedico").style.display = "none";
}

async function editarMedico(cod) {
    try {
        const resp = await fetch(`/configuracoes/medico/${cod}`);
        const data = await resp.json();
        if (!data.success) return alert("Erro ao carregar médico.");
        const m = data.medico;
        abrirModalMedico();
        document.getElementById("medicoCodEdit").value = m.MedicoCod;
        const doMV = /^\d+$/.test(String(m.MedicoCod));
        medicoEscolher(doMV ? { MedicoCod: m.MedicoCod, MedicoNome: m.MedicoNome } : null);
        if (!doMV) {
            // Cadastro antigo, só com nome: já busca no MV para ligar ao código.
            document.getElementById("medicoBuscaMV").value = m.MedicoNome || "";
            medicoBuscar((m.MedicoNome || "").trim());
        }
        document.getElementById("tituloModalMedico").innerHTML = '<i class="fa-solid fa-user-nurse"></i> Editar Médico';
    } catch (err) {
        console.error("❌ Erro ao editar médico:", err);
        alert("Erro ao carregar médico.");
    }
}

async function salvarMedicoModal(e) {
    e.preventDefault();
    const codEdit = document.getElementById("medicoCodEdit").value;
    const codMV = document.getElementById("medicoCodMV").value;
    const nome = document.getElementById("medicoNomeModal").value.trim();
    if (!codMV || !nome) {
        document.getElementById("medicoEstadoMV").textContent = "Escolha o médico na lista do MV antes de salvar.";
        document.getElementById("medicoBuscaMV").focus();
        return;
    }
    const method = codEdit ? "PUT" : "POST";
    const url = codEdit ? `/configuracoes/medico/${encodeURIComponent(codEdit)}` : `/configuracoes/medico`;
    try {
        const resp = await fetch(url, {
            method,
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ MedicoCod: codMV, MedicoNome: nome })
        });
        const data = await resp.json();
        if (data.success) {
            fecharModalMedico();
            location.hash = "profissionais";
            location.reload();
        } else {
            alert("Erro: " + (data.error || "Falha desconhecida."));
        }
    } catch (err) {
        console.error("❌ Erro ao salvar médico:", err);
        alert("Falha na comunicação com o servidor.");
    }
}

async function excluirMedico(cod) {
    if (!await confirmar(`Excluir o médico ${cod}?`)) return;
    try {
        const resp = await fetch(`/configuracoes/medico/${cod}`, { method: "DELETE" });
        const data = await resp.json();
        if (data.success) {
            alert("✅ Médico excluído.");
            location.reload();
        } else alert(data.error || "Erro ao excluir médico.");
    } catch (err) {
        console.error("❌ Erro ao excluir médico:", err);
        alert("Falha na comunicação com o servidor.");
    }
}

// =========================================================
// 🔹 Modal de Perfil
// =========================================================
function abrirModalPerfil() {
    const modal = document.getElementById("modalPerfil");
    const form = document.getElementById("formPerfil");

    if (!modal || !form) {
        console.error("❌ Modal ou formulário de perfil não encontrado!");
        return;
    }

    form.reset();
    document.getElementById("perfilId").value = "";
    document.getElementById("tituloModalPerfil").innerText = "➕ Novo Perfil";
    modal.style.display = "flex";
}

function fecharModalPerfil() {
    const modal = document.getElementById("modalPerfil");
    if (modal) modal.style.display = "none";
}

// =========================================================
// 🔹 CRUD de Perfis
// =========================================================
async function editarPerfil(id) {
    try {
        const resp = await fetch(`/configuracoes/perfil/${id}`);
        const data = await resp.json();
        if (!data.success) return alert("Erro ao carregar perfil.");

        const p = data.perfil;
        document.getElementById("perfilId").value = p.PerfilID;
        document.getElementById("nomePerfil").value = p.PerfilNome;

        document.querySelectorAll("input[name='modulosPerfil']").forEach(chk => {
            chk.checked = (data.perfil.Modulos || []).includes(chk.value);
        });

        document.querySelectorAll("input[name='marcasPerfil']").forEach(chk => {
            chk.checked = (data.perfil.Marcas || []).includes(chk.value);
        });

        document.getElementById("tituloModalPerfil").innerText = "✏️ Editar Perfil";
        document.getElementById("modalPerfil").style.display = "flex";
    } catch (err) {
        console.error("❌ Erro ao editar perfil:", err);
        alert("Erro ao carregar dados do perfil.");
    }
}

async function salvarPerfil(e) {
    e.preventDefault();
    const id = document.getElementById("perfilId").value;
    const nome = document.getElementById("nomePerfil").value.trim();
    const modulos = Array.from(document.querySelectorAll("input[name='modulosPerfil']:checked")).map(c => c.value);

    if (!nome) return alert("Nome do perfil é obrigatório.");

    const method = id ? "PUT" : "POST";
    const url = id ? `/configuracoes/perfil/${id}` : `/configuracoes/perfil`;

    try {
        const resp = await fetch(url, {
            method,
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ PerfilNome: nome, Modulos: modulos })
        });
        const data = await resp.json();

        if (data.success) {
            alert("✅ Perfil salvo!");
            fecharModalPerfil();
            location.reload();
        } else {
            alert("Erro: " + (data.error || "Falha desconhecida."));
        }
    } catch (err) {
        console.error("❌ Erro ao salvar perfil:", err);
        alert("Falha na comunicação com o servidor.");
    }
}

async function desativarPerfil(id) {
    if (!await confirmar("Desativar este perfil? Ele deixará de aparecer na lista.")) return;

    try {
        const resp = await fetch(`/configuracoes/perfil/${id}/desativar`, { method: "POST" });
        const data = await resp.json();

        if (data.success) {
            alert("✅ Perfil desativado.");
            location.reload();
        } else {
            alert(data.error || "Erro ao desativar perfil.");
        }
    } catch (err) {
        console.error("❌ Erro ao desativar perfil:", err);
        alert("Falha na comunicação com o servidor.");
    }
}

/* Matrícula do MV: sugere enquanto digita, buscando em DBASGU.USUARIOS.
   Um <datalist> basta aqui — a lista é curta e o campo aceita digitar direto,
   que é como quem já sabe a própria matrícula trabalha. */
(function () {
  const campo = document.getElementById("usuarioMV");
  const lista = document.getElementById("listaUsuariosMV");
  if (!campo || !lista) return;
  let timer = null;
  campo.addEventListener("input", function () {
    const termo = campo.value.trim();
    clearTimeout(timer);
    if (termo.length < 2) { lista.innerHTML = ""; return; }
    timer = setTimeout(function () {
      fetch("/configuracoes/usuarios_mv?q=" + encodeURIComponent(termo))
        .then(function (r) { return r.json(); })
        .then(function (itens) {
          lista.innerHTML = (itens || []).map(function (u) {
            return '<option value="' + u.codigo + '">' + u.codigo + " — " + u.nome + "</option>";
          }).join("");
        })
        .catch(function () { lista.innerHTML = ""; });
    }, 250);
  });
})();

/* Abre a aba pedida na URL (?aba=perfis).

   Os links de Convênios e Tipos de anexo voltam para cá apontando a aba que o
   usuário tinha aberto; o servidor já marca o botão certo, mas quem mostra o
   painel é o abrirAba. Sem isto, voltar de Convênios caía sempre em Usuários. */
document.addEventListener('DOMContentLoaded', function () {
  const aba = new URLSearchParams(location.search).get('aba');
  if (aba && document.getElementById(aba)) abrirAba(aba);
});

/* Login sugerido a partir do nome.

   "WALDIR NASCIMENTO SILVA PEREIRA" → waldir.pereira. Quem monta é o servidor
   (/configuracoes/usuario/login-sugerido), não este arquivo: a parte difícil
   não é o texto, é garantir que o login ainda não exista — e só o banco sabe
   disso. Sugerir um já ocupado empurraria a pessoa para o erro "Já existe
   usuário com este login" no fim do cadastro.

   Só sugere quando o campo está intocado. Assim que alguém digita o login à
   mão, o automático se cala: o nome pode mudar depois (correção de grafia) e
   não pode levar junto um login já escolhido de propósito.

   Na EDIÇÃO não age. Trocar o login de quem já usa o sistema tira o acesso da
   pessoa, e ninguém espera que corrigir um acento no nome faça isso. */
(function () {
  const nome = document.getElementById("nomeUsuario");
  const login = document.getElementById("loginUsuario");
  const hint = document.getElementById("hintLoginUsuario");
  if (!nome || !login) return;

  const HINT_PADRAO = hint ? hint.textContent : "";
  let manual = false;
  let timer = null;
  let pedido = 0;

  function rota(u) { return window.SGA_URL ? window.SGA_URL(u) : u; }

  function dizer(texto, sugerido) {
    if (!hint) return;
    hint.textContent = texto || HINT_PADRAO;
    hint.classList.toggle("is-sugerido", !!sugerido);
    // Na tela nova a dica nasce com [hidden]; mostrar só quando há o que dizer.
    hint.hidden = !sugerido;
  }

  // Chamado pelo abrirModalUsuario/editarUsuario via evento (ver abaixo).
  function reiniciar(editando) {
    manual = !!editando || !!login.value.trim();
    dizer(null, false);
  }
  window.__loginSugeridoReiniciar = reiniciar;

  login.addEventListener("input", function () {
    manual = login.value.trim() !== "";
    if (!manual) sugerir();
  });

  nome.addEventListener("input", function () {
    if (manual) return;
    clearTimeout(timer);
    timer = setTimeout(sugerir, 350);
  });

  function sugerir() {
    if (manual) return;
    if (document.getElementById("usuarioId")?.value) return;   // edição
    const valor = nome.value.trim();
    if (valor.length < 3) { login.value = ""; dizer(null, false); return; }

    const meu = ++pedido;
    fetch(rota("/configuracoes/usuario/login-sugerido?nome=" + encodeURIComponent(valor)),
          { headers: { "X-Requested-With": "fetch" } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (meu !== pedido || manual) return;      // digitou mais, ou assumiu o campo
        if (!d || !d.success || !d.login) return;
        login.value = d.login;
        dizer(d.alternativo
          ? "Sugerido: " + d.base + " já está em uso, então usamos " + d.login + "."
          : "Sugerido pelo nome. Pode editar.", true);
      })
      .catch(function () { /* sem rede: a pessoa digita o login, como antes */ });
  }
})();

/* Acesso a Cirurgias / Exames dentro do cadastro de usuário.

   As duas caixas refletem os módulos do PERFIL escolhido ("Solicitacao" liga
   Cirurgias, "Exames" liga Exames — ver app/utils/modo.py). Na aba Perfis isso
   está no meio de treze caixinhas; na hora de cadastrar alguém, a pergunta
   prática é só "trabalha com cirurgias, com exames, ou com os dois?".

   O que se mexe aqui vale para TODOS os usuários do mesmo perfil. O aviso diz
   quantos são, e a confirmação só aparece quando há mais de um — para um
   perfil de uma pessoa só, perguntar seria ruído.

   Gravação à parte do formulário, no clique: o "Salvar" do usuário grava o
   usuário. Misturar as duas coisas faria cancelar o cadastro desfazer, ou não,
   uma mudança de perfil — e ninguém saberia qual das duas. */
(function () {
  const perfil = document.getElementById("perfilUsuario");
  const grupo = document.getElementById("grupoAcessoUsuario");
  const cir = document.getElementById("acessoCirurgias");
  const exa = document.getElementById("acessoExames");
  const hint = document.getElementById("hintAcessoUsuario");
  if (!perfil || !grupo || !cir || !exa) return;

  let estado = null;      // o que está gravado, para reverter e para comparar
  let pedido = 0;

  function rota(u) { return window.SGA_URL ? window.SGA_URL(u) : u; }

  function dizer(texto, erro) {
    if (!hint) return;
    hint.textContent = texto;
    hint.classList.toggle("is-erro", !!erro);
  }

  function pintar(d) {
    estado = d;
    if (ehSecretaria()) { grupo.hidden = true; return; }
    grupo.hidden = false;
    cir.checked = !!d.cirurgias;
    exa.checked = !!d.exames;
    cir.disabled = exa.disabled = false;
    const n = d.usuarios || 0;
    dizer(n > 1
      ? "Vale para os " + n + " usuários com o perfil " + (d.perfil_nome || "") +
        ". Os demais acessos ficam na aba Perfis."
      : "Vale para quem usa o perfil " + (d.perfil_nome || "") +
        ". Os demais acessos ficam na aba Perfis.");
  }

  function ehSecretaria() {
    const opt = perfil.selectedOptions[0];
    return !!(opt && opt.value) && opt.textContent.trim().toLowerCase()
      .normalize("NFD").replace(/[\u0300-\u036f]/g, "") === "secretaria";
  }

  function carregar() {
    const id = perfil.value;
    // Secretária vê pelo menu próprio; Cirurgias/Exames não se aplicam.
    if (!id || ehSecretaria()) {
      grupo.hidden = true;
      estado = null;
      return;
    }
    grupo.hidden = false;
    cir.disabled = exa.disabled = true;
    dizer("Carregando acesso do perfil…");

    const meu = ++pedido;
    fetch(rota("/configuracoes/perfil/" + encodeURIComponent(id) + "/acessos"),
          { headers: { "X-Requested-With": "fetch" } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (meu !== pedido) return;
        if (!d || !d.success) { dizer("Não foi possível ler o acesso do perfil.", true); return; }
        pintar(d);
      })
      .catch(function () { if (meu === pedido) dizer("Falha de rede ao ler o acesso.", true); });
  }

  async function gravar(caixa, chave) {
    if (!estado) return;
    const id = perfil.value;
    const quer = caixa.checked;

    if ((estado.usuarios || 0) > 1) {
      const acao = quer ? "liberar" : "bloquear";
      const alvo = chave === "cirurgias" ? "Cirurgias" : "Exames";
      var msg = { titulo: "Isto vai " + acao + " " + alvo + " para os " + estado.usuarios +
                          " usuários do perfil " + (estado.perfil_nome || "") + ".",
                  texto: "Confirma?", ok: quer ? "Liberar" : "Bloquear", perigo: !quer };
      var ok = window.confirmar ? await window.confirmar(msg) : confirm(msg.titulo + "\n\n" + msg.texto);
      if (!ok) {
        caixa.checked = !quer;         // volta ao que estava gravado
        return;
      }
    }

    cir.disabled = exa.disabled = true;
    dizer("Salvando…");
    const corpo = {}; corpo[chave] = quer;

    fetch(rota("/configuracoes/perfil/" + encodeURIComponent(id) + "/acessos"),
          { method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify(corpo) })
      .then(function (r) { return r.json().catch(function () { return null; }); })
      .then(function (d) {
        if (!d || !d.success) {
          caixa.checked = !quer;
          dizer((d && d.error) || "Não foi possível salvar.", true);
          cir.disabled = exa.disabled = false;
          return;
        }
        pintar(d);
      })
      .catch(function () {
        caixa.checked = !quer;
        dizer("Falha de rede ao salvar.", true);
        cir.disabled = exa.disabled = false;
      });
  }

  perfil.addEventListener("change", carregar);
  cir.addEventListener("change", function () { gravar(cir, "cirurgias"); });
  exa.addEventListener("change", function () { gravar(exa, "exames"); });

  // Chamado por abrirModalUsuario/editarUsuario, que trocam o perfil por código
  // (o "change" não dispara sozinho quando o valor muda por script).
  window.__acessoPerfilRecarregar = carregar;
})();
