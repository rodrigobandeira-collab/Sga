// ======================================================
// 🔹 Função para autocomplete
// ======================================================
function aplicarAutocomplete(input) {
  const tipo = input.dataset.tipo;
  let rota = '';

  if (tipo === 'medico') rota = '/buscar_medico';
  if (tipo === 'convenio') rota = '/buscar_convenio_externo';
  if (tipo === 'procedimento') rota = '/buscar_procedimento';
  if (tipo === 'cirurgia') rota = '/buscar_cirurgia';   // catálogo CIRURGIA do MV (CD_CIRURGIA)
  if (tipo === 'cid') rota = '/buscar_cid';

  const lista = document.createElement('div');
  lista.classList.add('autocomplete-list');
  input.parentNode.appendChild(lista);

  let debounceId;
  input.addEventListener('input', () => {
    clearTimeout(debounceId);
    debounceId = setTimeout(async () => {
      const termo = input.value.trim();
      lista.innerHTML = '';
      if (termo.length < 2) return;

      try {
        const res = await fetch(`${rota}?q=${encodeURIComponent(termo)}`);
        const dados = await res.json();

        dados.forEach(item => {
          const nome = item.MedicoNome || item.ConvenioNome || item.ProcedimentoNome || item.CidNome;
          const cod = item.MedicoCod || item.ConvenioCod || item.ProcedimentoID || item.CidCodigo;
          const div = document.createElement('div');
          div.classList.add('autocomplete-item');
          div.textContent = `${cod} - ${nome}`;
          div.onclick = () => {
            input.value = `${cod} - ${nome}`;
            lista.innerHTML = '';
          };
          lista.appendChild(div);
        });
      } catch (err) {
        console.error("Erro ao buscar autocomplete:", err);
      }
    }, 350);
  });

  document.addEventListener('click', e => {
    if (!input.parentNode.contains(e.target)) lista.innerHTML = '';
  });
}

// ======================================================
// 🔹 Toast de feedback (sucesso / erro)
// ======================================================
function exibirToast(msg, tipo = "sucesso") {
  const toast = document.createElement("div");
  toast.className = `toast ${tipo}`;
  toast.textContent = msg;
  document.body.appendChild(toast);
  setTimeout(() => toast.classList.add("show"), 50);
  setTimeout(() => {
    toast.classList.remove("show");
    setTimeout(() => toast.remove(), 300);
  }, 3000);
}

// ======================================================
// 🔹 Inicialização da página
// ======================================================
function initAgendarCirurgia() {
  if (document.body?.dataset?.agendarCirurgiaInit === "1") return;
  if (document.body) document.body.dataset.agendarCirurgiaInit = "1";

  // Garante que o campo origem está preenchido corretamente
  const origemInput = document.getElementById('origemInput');
  if (origemInput) {
    // Sempre tenta pegar da URL primeiro (mais confiável)
    const urlParams = new URLSearchParams(window.location.search);
    const origemFromUrl = urlParams.get('origem');
    if (origemFromUrl) {
      origemInput.value = decodeURIComponent(origemFromUrl);
      console.log(`[AGENDAR_CIRURGIA] ✅ Origem definida da URL: ${origemInput.value}`);
    } else if (!origemInput.value || origemInput.value.trim() === '') {
      // Se não tem valor nem na URL, tenta detectar pelo referrer
      const referrer = document.referrer || '';
      console.log(`[AGENDAR_CIRURGIA] Referrer: ${referrer}`);
      
      if (referrer.includes('sus_orientador') || referrer.includes('autorizacao_sus')) {
        // Detecta se veio de autorização SUS
        const referrerUrl = new URL(referrer);
        origemInput.value = referrerUrl.pathname + (referrerUrl.search || '');
        console.log(`[AGENDAR_CIRURGIA] ✅ Origem detectada do referrer SUS: ${origemInput.value}`);
      } else if (referrer.includes('orientador') && !referrer.includes('sus')) {
        // Detecta se veio de autorização orientador normal
        const referrerUrl = new URL(referrer);
        origemInput.value = referrerUrl.pathname + (referrerUrl.search || '');
        console.log(`[AGENDAR_CIRURGIA] ✅ Origem detectada do referrer Orientador: ${origemInput.value}`);
      } else {
        // Fallback: usa o pathname atual
        origemInput.value = window.location.pathname + (window.location.search || '');
        console.log(`[AGENDAR_CIRURGIA] ⚠️ Origem definida do pathname (fallback): ${origemInput.value}`);
      }
    } else {
      console.log(`[AGENDAR_CIRURGIA] Origem já tinha valor: ${origemInput.value}`);
    }
  }

  const container = document.getElementById('procedimentosContainer');
  const btnAdd = document.getElementById('btnAddProcedimento');
  const btnCancelar = document.getElementById('btnCancelarCirurgia');
  const form = document.getElementById('formCirurgia');
  const solicitacaoId = form?.dataset?.solicitacao || "";
  const telefoneInput = document.getElementById("telefonePaciente");

  const modal = document.getElementById("modalComentariosAgendamento");
  const btnAbrir = document.getElementById("btnSelecionarComentarios");
  const btnCancelarComentarios = document.getElementById("btnCancelarComentariosAgendamento");
  const btnConfirmar = document.getElementById("btnConfirmarComentariosAgendamento");
  const contador = document.getElementById("contadorComentarios");

  // Aplica autocomplete aos campos existentes
  document.querySelectorAll('.autocomplete').forEach(aplicarAutocomplete);

  // Limita telefone carregado a 11 dígitos
  if (telefoneInput) {
    const apenasNumeros = telefoneInput.value.replace(/\D/g, "").slice(0, 11);
    telefoneInput.value = apenasNumeros;
  }

  // CEP → ViaCEP: preenche endereço/bairro/IBGE do cadastro de paciente novo.
  const cepInput = document.getElementById("cep");
  if (cepInput) {
    cepInput.addEventListener("blur", async () => {
      const cep = (cepInput.value || "").replace(/\D/g, "");
      if (cep.length !== 8) return;
      try {
        const r = await fetch(`https://viacep.com.br/ws/${cep}/json/`);
        const d = await r.json();
        if (d && !d.erro) {
          const set = (id, v) => { const el = document.getElementById(id); if (el && v) el.value = v; };
          set("endereco", d.logradouro);
          set("bairro", d.bairro);
          set("ibge", d.ibge);
        }
      } catch (e) { console.warn("ViaCEP indisponível:", e); }
    });
  }

  // ======================================================
  // 🔹 Modal de comentários
  // ======================================================
  // Limpar esvazia o campo inteiro (comentários incluídos e texto digitado).
  document.getElementById("btnLimparObservacao")?.addEventListener("click", () => {
    const obs = document.getElementById("observacao");
    if (!obs) return;
    obs.value = "";
    obs.dispatchEvent(new Event("input"));
    if (contador) {
      contador.textContent = "Observações limpas";
      contador.style.color = "#8a919d";
    }
    obs.focus();
  });

  // Os marcados entram no fim de "Observações do médico", que é o que vai ao
  // aviso do MV (e ao mapa impresso). Texto que já está no campo não repete.
  if (modal && btnAbrir && btnCancelarComentarios && btnConfirmar && contador) {
    const obs = document.getElementById("observacao");
    const fechar = () => { modal.hidden = true; };

    btnAbrir.addEventListener("click", () => {
      modal.querySelectorAll(".chkComentarioAgendamento").forEach(cb => { cb.checked = false; });
      modal.hidden = false;
    });
    btnCancelarComentarios.addEventListener("click", fechar);
    modal.addEventListener("click", (e) => { if (e.target === modal) fechar(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !modal.hidden) fechar(); });

    modal.querySelectorAll(".sca-cmt-todos").forEach(btn => btn.addEventListener("click", () => {
      const caixas = btn.closest(".sca-cmt-grupo").querySelectorAll(".chkComentarioAgendamento");
      const marcar = Array.from(caixas).some(cb => !cb.checked);
      caixas.forEach(cb => { cb.checked = marcar; });
    }));

    btnConfirmar.addEventListener("click", () => {
      const atual = (obs?.value || "").trim();
      const novos = Array.from(modal.querySelectorAll(".chkComentarioAgendamento:checked"))
        .map(cb => (cb.dataset.texto || "").trim())
        .filter((t, i, todos) => t && todos.indexOf(t) === i && !atual.includes(t));
      if (obs && novos.length) {
        obs.value = [atual, ...novos].filter(Boolean).join("\n");
        obs.dispatchEvent(new Event("input"));
      }
      contador.textContent = novos.length
        ? `${novos.length} comentário(s) incluído(s) nas observações`
        : "Nenhum comentário novo incluído";
      contador.style.color = novos.length ? "#28a745" : "#8a919d";
      fechar();
      obs?.focus();
    });
  }

  // ======================================================
  // 🔹 Botão Voltar — retorna à etapa Liberada
  // ======================================================
  if (btnCancelar) {
    btnCancelar.addEventListener('click', (e) => {
      e.preventDefault();
      // Voltar sem agendar: a solicitação continua em Liberada (12) — o status só
      // muda ao Finalizar. Retorna à visão Liberada, não à de Agendada.
      // Veio de um quadro próprio (Fluxo Particular, Fluxo Geral): volta para ele.
      const origem = (document.getElementById('origemInput')?.value || '').trim();
      if (origem.charAt(0) === '/' && /^(\/[\w-]+)?\/(fluxo_particular|fluxo_geral)(\/|\?|$)/.test(origem)) {
        window.location.href = SGA_URL(origem);
        return;
      }
      window.location.href = SGA_URL('/autorizacao_orientador?status_id=12');
    });
  }

  // ======================================================
  // 🔹 Adicionar novas linhas de procedimento
  // ======================================================
  if (btnAdd) {
    btnAdd.addEventListener('click', () => {
      const linha = document.createElement('div');
      linha.className = 'procedimento-row';
      linha.dataset.tipo = 'novo';
      linha.innerHTML = `
        <input type="text" name="procedimentoSolicitado" value="(Novo procedimento)" readonly>
        <label>Procedimento cirúrgico (MV):</label>
        <div class="campo-busca">
          <input type="text" class="autocomplete" data-tipo="cirurgia"
                 name="procedimentoVinculado" placeholder="Buscar no catálogo de cirurgias do MV...">
          <button type="button" class="btn-clear" onclick="this.previousElementSibling.value=''">×</button>
        </div>
        <div class="linha-tempo" style="margin-top:8px;">
          <div>
            <label>Lateralidade:</label>
            <select name="lateralidadeItem">
              <option value="">—</option>
              <option value="D">Direito</option>
              <option value="E">Esquerdo</option>
              <option value="A">Ambos</option>
              <option value="N">Não se aplica</option>
            </select>
          </div>
          <div class="nao-enviar" style="align-self:end;">
            <input type="checkbox" name="particularItem" value="1">
            <label>Particular</label>
          </div>
        </div>
        <div class="procedimento-actions">
          <div class="nao-enviar">
            <input type="checkbox" name="naoEnviar" value="1">
            <label>Não enviar para agendamento</label>
          </div>
          <button type="button" class="btn-remove"
                  onclick="this.closest('.procedimento-row').remove()">🗑️ Remover</button>
        </div>
      `;
      container.appendChild(linha);
      linha.querySelectorAll('.autocomplete').forEach(aplicarAutocomplete);
    });
  }

  // ======================================================
  // 🔹 Submeter formulário via fetch (com toasts)
  // ======================================================
  form?.addEventListener('submit', async (e) => {
    e.preventDefault();

    const comentariosSelecionados = Array.from(
      document.querySelectorAll('.chkComentarioAgendamento:checked')
    ).map(cb => {
      return {
        UsuarioNome: cb.dataset.usuario || 'Usuário',
        DataRegistro: cb.dataset.data || '',
        ComentarioTexto: cb.dataset.texto || ''
      };
    }).filter(Boolean);

    const telefonePacienteRaw = form.telefonePaciente?.value || "";
    const telefonePaciente = telefonePacienteRaw.replace(/\D/g, "").slice(0, 11);

    // Captura origem do campo hidden (garante que está atualizado)
    const origemInputElement = document.getElementById('origemInput');
    let origemValue = origemInputElement?.value || "";
    console.log(`[AGENDAR_CIRURGIA] ========== CAPTURA DE ORIGEM NO ENVIO ==========`);
    console.log(`[AGENDAR_CIRURGIA] Valor do campo hidden: '${origemValue}'`);
    console.log(`[AGENDAR_CIRURGIA] URL atual: '${window.location.href}'`);
    console.log(`[AGENDAR_CIRURGIA] Referrer atual: '${document.referrer}'`);
    
    // Se não tem origem no campo, tenta detectar pela URL atual ou referrer
    if (!origemValue || origemValue.trim() === '') {
      // Primeiro tenta pegar da URL atual
      const urlParams = new URLSearchParams(window.location.search);
      const origemFromUrl = urlParams.get('origem');
      if (origemFromUrl) {
        origemValue = decodeURIComponent(origemFromUrl);
        console.log(`[AGENDAR_CIRURGIA] ✅ Origem capturada da URL: '${origemValue}'`);
      } else {
        // Se não tem na URL, tenta detectar pelo referrer
        const referrer = document.referrer || '';
        console.log(`[AGENDAR_CIRURGIA] ⚠️ Origem vazia, verificando referrer: ${referrer}`);
        
        // IMPORTANTE: Verifica SUS primeiro
        if (referrer.includes('sus_orientador') || referrer.includes('autorizacao_sus')) {
          try {
            const referrerUrl = new URL(referrer);
            origemValue = referrerUrl.pathname + (referrerUrl.search || '');
            console.log(`[AGENDAR_CIRURGIA] ✅✅✅ Origem detectada do referrer SUS: ${origemValue}`);
          } catch (e) {
            origemValue = '/autorizacao_sus_orientador';
            console.log(`[AGENDAR_CIRURGIA] ✅ Origem definida como SUS (fallback): ${origemValue}`);
          }
        } else if (referrer.includes('orientador') && !referrer.includes('sus')) {
          try {
            const referrerUrl = new URL(referrer);
            origemValue = referrerUrl.pathname + (referrerUrl.search || '');
            console.log(`[AGENDAR_CIRURGIA] ✅ Origem detectada do referrer Orientador: ${origemValue}`);
          } catch (e) {
            origemValue = '/autorizacao_orientador';
            console.log(`[AGENDAR_CIRURGIA] ✅ Origem definida como Orientador (fallback): ${origemValue}`);
          }
        } else {
          // Se não conseguir detectar, usa a URL atual como fallback
          origemValue = window.location.pathname + (window.location.search || '');
          console.log(`[AGENDAR_CIRURGIA] ⚠️ Origem definida da URL atual (fallback): ${origemValue}`);
        }
      }
    }
    
    console.log(`[AGENDAR_CIRURGIA] 📍 Origem final capturada: '${origemValue}'`);
    console.log(`[AGENDAR_CIRURGIA] ==========================================`);
    
    const data = {
      solicitacaoId,
      pacienteCodigo: form.pacienteCodigo.value,
      pacienteNome: form.pacienteNome.value,
      telefonePaciente,
      convenioCodigo: (form.convenio.value.split(' - ')[0] || '').trim(),
      dataCirurgia: form.dataCirurgia.value,
      horaInicio: form.horaInicio.value,
      horaFim: form.horaFim.value,
      salaCodigo: form.salaCodigo?.value || "01",
      anestesiaCodigo: form.anestesiaCodigo?.value || "",
      lateralidade: form.lateralidade?.value || "",
      cirurgiao: form.cirurgiao?.value || "",
      anestesista: form.anestesista?.value || "",
      observacao: form.observacao.value,
      // Campos novos (tela simplificada): buscados/derivados do MV
      cid: form.cid?.value || "",
      carater: form.carater?.value || "",
      duracao: form.duracao?.value || "",
      reservaUti: form.reservaUti?.value || "",
      congelacao: form.congelacao?.value || "",
      email: form.emailPaciente?.value || "",
      celular: form.celular?.value || "",
      // Campos do formato simplificado (o backend usa o que reconhece; extras são ignorados)
      canal: form.canal?.value || "",
      plano: form.plano?.value || "",
      regime: form.regime?.value || "",
      diarias: form.diarias?.value || "",
      reservaSangue: form.reservaSangue?.checked ? "1" : "",
      // Cadastro do paciente no MV (só usado se o paciente ainda não existir lá).
      // O mv_cadastro espera nascimento em dd/mm/aaaa; o input date dá aaaa-mm-dd.
      cpf: form.cpf?.value || "",
      nascimento: (function () {
        const v = form.nascimentoInput?.value || "";
        const m = v.match(/^(\d{4})-(\d{2})-(\d{2})$/);
        return m ? `${m[3]}/${m[2]}/${m[1]}` : v;
      })(),
      sexo: form.sexo?.value || "",
      mae: form.mae?.value || "",
      cep: form.cep?.value || "",
      numero: form.numero?.value || "",
      endereco: form.endereco?.value || "",
      bairro: form.bairro?.value || "",
      ibge: form.ibge?.value || "",
      origem: origemValue, // Usa o campo hidden do formulário que contém a URL completa de origem
      procedimentos: [],
      comentariosSelecionados
    };
    
    console.log(`[AGENDAR_CIRURGIA] 📦 Dados a serem enviados:`);
    console.log(`[AGENDAR_CIRURGIA]   - origem: '${data.origem}'`);
    console.log(`[AGENDAR_CIRURGIA]   - referrer atual: '${document.referrer}'`);
    console.log(`[AGENDAR_CIRURGIA]   - URL atual: '${window.location.href}'`);

    document.querySelectorAll('.procedimento-row').forEach(row => {
      const solicitado = row.querySelector('[name="procedimentoSolicitado"]')?.value || "";
      const vinculado = row.querySelector('[name="procedimentoVinculado"]')?.value || "";
      const naoEnviar = row.querySelector('[name="naoEnviar"]')?.checked || false;
      const lateralidade = row.querySelector('[name="lateralidadeItem"]')?.value || "";
      const particular = row.querySelector('[name="particularItem"]')?.checked || false;
      data.procedimentos.push({ solicitado, vinculado, naoEnviar, lateralidade, particular });
    });

    console.log("📦 Enviando dados:", data);

    try {
      const res = await fetch('/cirurgia/inserir', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data)
      });

      let resposta;
      try {
        resposta = await res.json();
      } catch {
        throw new Error("Resposta inválida do servidor");
      }

      console.log("📥 Resposta:", resposta);
      console.log(`[AGENDAR_CIRURGIA] 🔄 Redirect recebido do servidor: '${resposta.redirect}'`);

      if (resposta.status === 'ok') {
        const match = resposta.msg && resposta.msg.match(/n[º°]?\s*(\d+)/i);
        const toastMsg = match
          ? `✅ Cirurgia nº ${match[1]} agendada.`
          : "✅ Cirurgia agendada.";
        exibirToast(toastMsg, "sucesso");

        // Determina URL de redirect
        let redirectUrl = resposta.redirect;
        console.log(`[AGENDAR_CIRURGIA] ========== DETERMINANDO REDIRECT ==========`);
        console.log(`[AGENDAR_CIRURGIA] Redirect recebido do servidor: '${redirectUrl}'`);
        console.log(`[AGENDAR_CIRURGIA] Referrer atual: '${document.referrer}'`);
        console.log(`[AGENDAR_CIRURGIA] URL atual: '${window.location.href}'`);
        console.log(`[AGENDAR_CIRURGIA] Origem que foi enviada: '${origemValue}'`);
        
        // SEMPRE verifica se o redirect é padrão ou se precisa ser corrigido
        // Prioridade: origem enviada > referrer > redirect do servidor
        const redirectEhPadrao = !redirectUrl || redirectUrl === "/autorizacao_orientador?status_id=14";
        
        if (redirectEhPadrao || (origemValue && origemValue.includes('sus_orientador'))) {
          console.log(`[AGENDAR_CIRURGIA] ⚠️ Redirect é padrão ou origem indica SUS, verificando...`);
          
          // Primeiro tenta usar a origem que foi enviada (mais confiável)
          if (origemValue && (origemValue.includes('sus_orientador') || origemValue.includes('autorizacao_sus'))) {
            redirectUrl = "/autorizacao_sus_orientador?status_id=14";
            console.log(`[AGENDAR_CIRURGIA] ✅✅✅ Redirect DEFINIDO como SUS pela origem enviada: ${redirectUrl}`);
          } else if (origemValue && origemValue.includes('orientador') && !origemValue.includes('sus')) {
            redirectUrl = "/autorizacao_orientador?status_id=14";
            console.log(`[AGENDAR_CIRURGIA] ✅ Redirect definido como Orientador pela origem enviada: ${redirectUrl}`);
          } else {
            // Se não tem origem enviada válida, tenta detectar pelo referrer
            const referrer = document.referrer || '';
            console.log(`[AGENDAR_CIRURGIA] Verificando referrer: ${referrer}`);
            
            // IMPORTANTE: Verifica SUS primeiro
            if (referrer.includes('sus_orientador') || referrer.includes('autorizacao_sus')) {
              redirectUrl = "/autorizacao_sus_orientador?status_id=14";
              console.log(`[AGENDAR_CIRURGIA] ✅✅✅ Redirect DEFINIDO como SUS pelo referrer: ${redirectUrl}`);
            } else if (referrer.includes('orientador') && !referrer.includes('sus')) {
              redirectUrl = "/autorizacao_orientador?status_id=14";
              console.log(`[AGENDAR_CIRURGIA] ✅ Redirect definido como Orientador pelo referrer: ${redirectUrl}`);
            } else {
              // Se não conseguir detectar, mantém o que veio do servidor
              console.log(`[AGENDAR_CIRURGIA] ⚠️ Não foi possível detectar, mantendo: ${redirectUrl}`);
            }
          }
        } else {
          console.log(`[AGENDAR_CIRURGIA] ✅ Redirect do servidor será usado: ${redirectUrl}`);
        }
        
        console.log(`[AGENDAR_CIRURGIA] 🎯🎯🎯 REDIRECT FINAL DEFINIDO: ${redirectUrl}`);
        console.log(`[AGENDAR_CIRURGIA] ==========================================`);
        setTimeout(() => {
          window.location.href = redirectUrl;
        }, 5000);
      } else {
        exibirToast(`❌ Erro: ${resposta.msg || 'Falha ao registrar cirurgia.'}`, "erro");
      }

    } catch (err) {
      console.error("❌ Erro no envio:", err);
      exibirToast("❌ Erro ao enviar os dados da cirurgia.", "erro");
    }
  });
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initAgendarCirurgia);
} else {
  initAgendarCirurgia();
}

// ======================================================
// 🔹 Layout 1a: contador de pendências (banner + barra) e marcação de
//    obrigatórios vazios. Um único <form> — envio inalterado.
// ======================================================
function init1aCirurgia() {
  const form = document.getElementById('formCirurgia');
  if (!form) return;

  const OBRIG = [
    { nome: 'cirurgiao', rotulo: 'médico' },
    { nome: 'dataCirurgia', rotulo: 'data' },
    { nome: 'horaInicio', rotulo: 'hora' },
    { nome: 'salaCodigo', rotulo: 'bloco/sala' },
    { nome: 'cid', rotulo: 'CID' },
  ];
  const pendCount = document.getElementById('pendCount');
  const pendHint = document.getElementById('pendHint');
  const tocados = new Set();

  const valor = (n) => { const el = form.elements[n]; return el ? (el.value || '').trim() : ''; };

  function atualizar() {
    const faltando = OBRIG.filter(o => !valor(o.nome));
    // borda vermelha só nos campos já tocados
    OBRIG.forEach(o => {
      const campo = document.querySelector(`.sca-field[data-req="${o.nome}"]`);
      if (campo) campo.classList.toggle('req-missing', !valor(o.nome) && tocados.has(o.nome));
    });
    // contador no banner
    if (pendCount) pendCount.textContent = faltando.length ? `${faltando.length} pendente${faltando.length > 1 ? 's' : ''}` : 'Tudo preenchido';
    // texto da barra inferior
    if (pendHint) {
      if (!faltando.length) { pendHint.textContent = 'Pronto para enviar'; pendHint.style.color = '#1f8a5a'; }
      else {
        const nomes = faltando.map(o => o.rotulo);
        const txt = nomes.length > 1 ? nomes.slice(0, -1).join(', ') + ' e ' + nomes[nomes.length - 1] : nomes[0];
        pendHint.textContent = `${txt.charAt(0).toUpperCase() + txt.slice(1)} ainda ${faltando.length > 1 ? 'pendentes' : 'pendente'}`;
        pendHint.style.color = '';
      }
    }
  }

  OBRIG.forEach(o => {
    const el = form.elements[o.nome];
    if (!el) return;
    const marcar = () => { tocados.add(o.nome); atualizar(); };
    el.addEventListener('input', marcar);
    el.addEventListener('change', marcar);
    el.addEventListener('blur', marcar);
  });

  atualizar();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init1aCirurgia);
} else {
  init1aCirurgia();
}
