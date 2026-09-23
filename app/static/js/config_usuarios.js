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
    const selects = ["usuarioOrientador", "orientadorSelect", "usuarioAutorizador", "autorizadorSelect", "usuarioMedico", "medicoSelect"];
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
// Usuários agora são só locais (login + senha do SGA): sem acesso por domínio
// (AD) e sem marcas por usuário — as marcas vêm do perfil no login. As marcas
// que um usuário já tinha continuam gravadas: o editar guarda e o salvar
// reenvia, porque o backend apaga e regrava usuario_marcas a cada PUT.
let marcasUsuarioAtuais = [];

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
    toggleLoginTipoUsuario();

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
        document.getElementById("senhaUsuario").value = "";
        document.getElementById("senhaUsuario").dataset.tinhaSenha = u.TemLocal ? "1" : "0";
        marcasUsuarioAtuais = Array.isArray(data.marcas) ? data.marcas : [];
        toggleLoginTipoUsuario();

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
    const marcas = marcasUsuarioAtuais;
    const temAD = false;
    const temLocal = true;
    const login = document.getElementById("loginUsuario").value.trim();
    const senha = document.getElementById("senhaUsuario").value;

    const method = id ? "PUT" : "POST";
    const url = id ? `/configuracoes/usuario/${id}` : `/configuracoes/usuario`;

    if (!login) return alert("Informe o login.");

    const body = { Nome: nome, Email: email, Telefone: telefone, PerfilID: perfil, Marcas: marcas, TemAD: temAD, TemLocal: temLocal, Login: login };
    if (senha) body.Senha = senha;

    try {
        const resp = await fetch(url, {
            method,
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body)
        });

        const data = await resp.json();
        if (data.success) {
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
function abrirModalMedico() {
    const form = document.getElementById("formMedico");
    if (!form) return console.error("❌ Formulário de médico não encontrado.");
    form.reset();
    document.getElementById("medicoCodEdit").value = "";
    document.getElementById("tituloModalMedico").innerHTML = '<i class="fa-solid fa-user-nurse"></i> Novo Médico';
    document.getElementById("modalMedico").style.display = "flex";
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
        document.getElementById("medicoCodEdit").value = m.MedicoCod;
        document.getElementById("medicoNomeModal").value = m.MedicoNome;
        document.getElementById("tituloModalMedico").innerHTML = '<i class="fa-solid fa-user-nurse"></i> Editar Médico';
        document.getElementById("modalMedico").style.display = "flex";
    } catch (err) {
        console.error("❌ Erro ao editar médico:", err);
        alert("Erro ao carregar médico.");
    }
}

async function salvarMedicoModal(e) {
    e.preventDefault();
    const codEdit = document.getElementById("medicoCodEdit").value;
    const nome = document.getElementById("medicoNomeModal").value.trim();
    if (!nome) return alert("Nome é obrigatório.");
    const method = codEdit ? "PUT" : "POST";
    const url = codEdit ? `/configuracoes/medico/${codEdit}` : `/configuracoes/medico`;
    const body = codEdit ? { MedicoCod: codEdit, MedicoNome: nome } : { MedicoNome: nome };
    try {
        const resp = await fetch(url, {
            method,
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body)
        });
        const data = await resp.json();
        if (data.success) {
            alert("✅ Médico salvo!");
            fecharModalMedico();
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

