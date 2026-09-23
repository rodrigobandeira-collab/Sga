// ============================
// Seleção de elementos
// ============================
const buscaInput = document.getElementById('buscaInput');
const dataInicio = document.getElementById('dataInicio');
const dataFim = document.getElementById('dataFim');
const btnLimparDatas = document.getElementById('btnLimparDatas');
const btnLimparFiltros = document.getElementById('btnLimparFiltros');
const cards = Array.from(document.querySelectorAll('.card'));
const counter = document.querySelector('.counter-value');

const orientadorSelect = document.getElementById('orientador');
const horaSelect = document.getElementById('hora_agenda');
const dataAgendaInput = document.getElementById('data_agenda');
let selectedSolicitacaoId = null;

// ============================
// Util: normalização segura (acentos, espaços, maiúsc/minúsc)
// ============================
function norm(v) {
  return (v ?? "")
    .toString()
    .trim()
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "");
}

// ============================
// 🔹 Dropdown Multiselect Utils
// ============================
function toggleDropdown(prefix) {
  const box = document.getElementById(`${prefix}Dropdown`);
  const isVisible = box.style.display === "block";
  closeAllDropdowns();
  if (!isVisible) box.style.display = "block";
}

function closeAllDropdowns() {
  document.querySelectorAll(".checkboxes").forEach((el) => (el.style.display = "none"));
}

document.addEventListener("click", (e) => {
  if (!e.target.closest(".multiselect")) {
    const boxes = document.querySelectorAll(".checkboxes");
    const hadOpen = Array.from(boxes).some((el) => el.style.display === "block");
    closeAllDropdowns();
    if (hadOpen && typeof fetchFiltrosEAtualizarOpcoes === "function") fetchFiltrosEAtualizarOpcoes();
  }
});

function getCheckedValues(prefix) {
  return Array.from(document.querySelectorAll(`#${prefix}Dropdown input[type='checkbox']:checked`))
    .map((c) => norm(c.value));
}

function getCheckedValuesRaw(prefix) {
  return Array.from(document.querySelectorAll(`#${prefix}Dropdown input[type='checkbox']:checked`))
    .map((c) => c.value);
}

function preencherOpcoes(tipo, lista) {
  const dropdown = document.getElementById(tipo + "Dropdown");
  if (!dropdown) return;
  const selecionados = new Set(getCheckedValuesRaw(tipo));
  const label = document.querySelector("#" + tipo + "Filter .selected-text");
  const defaultLabel =
    tipo === "empresa" ? "Todas as Empresas"
    : tipo === "medico" ? "Todos os Médicos"
    : tipo === "convenio" ? "Todos os Convênios"
    : "Todas as Marcas";
  dropdown.innerHTML = "";
  if (!Array.isArray(lista) || lista.length === 0) {
    dropdown.innerHTML = "<label><em>Nenhum disponível</em></label>";
    if (label) label.textContent = defaultLabel;
    return;
  }
  lista.forEach((valor) => {
    const v = String(valor == null ? "" : valor);
    const lb = document.createElement("label");
    const checked = selecionados.has(v) ? " checked" : "";
    lb.innerHTML = "<input type=\"checkbox\" value=\"" + v.replace(/"/g, "&quot;") + "\" onchange=\"updateSelected('" + tipo + "')\"" + checked + "> " + v.replace(/</g, "&lt;").replace(/>/g, "&gt;");
    dropdown.appendChild(lb);
  });
  const sel = lista.filter((v) => selecionados.has(String(v == null ? "" : v)));
  if (label) label.textContent = sel.length ? sel.join(", ") : defaultLabel;
}

let _filtrosDebounce = null;

function fetchFiltrosEAtualizarOpcoes() {
  if (_filtrosDebounce) clearTimeout(_filtrosDebounce);
  _filtrosDebounce = setTimeout(() => {
    _filtrosDebounce = null;
    const params = new URLSearchParams();
    getCheckedValuesRaw("empresa").forEach((e) => params.append("empresa", e));
    getCheckedValuesRaw("medico").forEach((m) => params.append("medico", m));
    getCheckedValuesRaw("convenio").forEach((c) => params.append("convenio", c));
    getCheckedValuesRaw("marca").forEach((m) => params.append("marca", m));
    fetch("/solicitacao/api/filtros?" + params.toString(), { credentials: "same-origin" })
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((data) => {
        preencherOpcoes("empresa", data.empresas || []);
        preencherOpcoes("medico", data.medicos || []);
        preencherOpcoes("convenio", data.convenios || []);
        preencherOpcoes("marca", data.marcas || []);
        filterCards();
      })
      .catch(() => {});
  }, 280);
}

function updateSelected(prefix) {
  const selected = Array.from(document.querySelectorAll(`#${prefix}Dropdown input:checked`)).map(
    (c) => c.value
  );
  const label = document.querySelector(`#${prefix}Filter .selected-text`);
  if (selected.length) {
    label.textContent = selected.join(", ");
  } else {
    label.textContent =
      prefix === "empresa"
        ? "Todas as Empresas"
        : prefix === "medico"
        ? "Todos os Médicos"
        : prefix === "convenio"
        ? "Todos os Convênios"
        : "Todas as Marcas";
  }
  /* Filtro aplica só ao clicar fora do dropdown (ver handler de clique fora) */
}

function limparFiltros() {
  if (buscaInput) buscaInput.value = "";
  if (dataInicio) dataInicio.value = "";
  if (dataFim) dataFim.value = "";
  ["empresa", "medico", "convenio", "marca"].forEach((prefix) => {
    const inputs = document.querySelectorAll(`#${prefix}Dropdown input[type='checkbox']`);
    inputs.forEach((i) => (i.checked = false));
    const label = document.querySelector(`#${prefix}Filter .selected-text`);
    if (!label) return;
    label.textContent =
      prefix === "empresa" ? "Todas as Empresas"
      : prefix === "medico" ? "Todos os Médicos"
      : prefix === "convenio" ? "Todos os Convênios"
      : "Todas as Marcas";
  });
  filterCards();
  fetchFiltrosEAtualizarOpcoes();
}

// ============================
// Funções do Modal de Encaixe
// ============================
function openEncaixeModal(solicitacaoId, pacienteNome) {
  selectedSolicitacaoId = solicitacaoId;
  document.getElementById("modalPaciente").innerText = "Paciente: " + pacienteNome;

  const hoje = new Date();
  dataAgendaInput.value = hoje.toISOString().split("T")[0];
  horaSelect.value = "";

  fetch("/orientadores")
    .then((res) => res.json())
    .then((data) => {
      orientadorSelect.innerHTML =
        '<option value="" disabled selected>Selecione um orientador</option>';
      data.forEach((o) => {
        const opt = document.createElement("option");
        opt.value = o.OrientadorID;
        opt.textContent = o.OrientadorNome;
        orientadorSelect.appendChild(opt);
      });
    })
    .catch(() => alert("Erro ao carregar orientadores"));

  document.getElementById("encaixeModal").style.display = "flex";
}

function closeEncaixeModal() {
  document.getElementById("encaixeModal").style.display = "none";
  selectedSolicitacaoId = null;
}

function confirmEncaixe() {
  const hora = horaSelect.value;
  const orientador = orientadorSelect.value;
  if (!hora || !orientador) {
    alert("Escolha um horário e selecione o orientador.");
    return;
  }

  const datetime = dataAgendaInput.value + " " + hora;
  fetch(`/encaixe/${selectedSolicitacaoId}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ datetime: datetime, orientador_id: orientador }),
  })
    .then((res) => res.json())
    .then((data) => {
      alert(data.message);
      closeEncaixeModal();
      window.location.reload();
    })
    .catch(() => alert("Erro ao realizar encaixe."));
}

// ============================
// Função de filtro de cards (Multi Seleção)
// ============================
function filterCards() {
  const empresasSel = getCheckedValues("empresa");
  const medicosSel = getCheckedValues("medico");
  const conveniosSel = getCheckedValues("convenio");
  const marcasSel = getCheckedValues("marca");

  const buscaVal = norm(buscaInput.value);
  const inicioVal = (dataInicio.value || "").trim();
  const fimVal = (dataFim.value || "").trim();

  let visibleCount = 0;

  cards.forEach((card) => {
    const empresa = norm(card.dataset.empresa);
    const medico = norm(card.dataset.medico);
  const convenio = norm(card.dataset.convenio);
    const marca = norm(card.dataset.marca);
    const paciente = norm(card.dataset.paciente);
    const cod = norm(card.dataset.cod);
    const dataStr = (card.dataset.solicitacaoIso || "").trim();

    let show = true;

    if (empresasSel.length && !empresasSel.includes(empresa)) show = false;
    if (medicosSel.length && !medicosSel.includes(medico)) show = false;
  if (conveniosSel.length && !conveniosSel.includes(convenio)) show = false;
    if (marcasSel.length && !marcasSel.includes(marca)) show = false;

    if (buscaVal && !paciente.includes(buscaVal) && !cod.includes(buscaVal)) show = false;

    if (inicioVal && dataStr && dataStr < inicioVal) show = false;
    if (fimVal && dataStr && dataStr > fimVal) show = false;

    card.style.display = show ? "block" : "none";
    if (show) visibleCount++;
  });

  if (counter) counter.textContent = visibleCount;
  if (typeof atualizarContadores === "function") atualizarContadores();
}

// ============================
// Inicialização
// ============================
document.addEventListener("DOMContentLoaded", () => {
  // Botões de Encaixe
  document.querySelectorAll(".btn-encaixe").forEach((btn) => {
    btn.addEventListener("click", () =>
      openEncaixeModal(btn.dataset.id, btn.dataset.nome)
    );
  });

  // Botões de Comentar.
  // closest() em vez de classList no alvo: o botão tem elementos dentro (o
  // <span> do texto e o da contagem), e um clique que caia num filho deixava
  // e.target sem a classe — o modal simplesmente não abria.
  document.body.addEventListener("click", (e) => {
    const btn = e.target.closest && e.target.closest(".btn-comentar");
    if (btn) {
      e.preventDefault();
      e.stopPropagation();
      if (btn.classList.contains("is-disabled") || btn.classList.contains("disabled")) { return; }
      openComentarioModal(btn.dataset.status);
    }
  });

  // Fechamento do modal de comentário
  if (typeof initComentarioClose === "function") {
    initComentarioClose();
  }

  // Eventos de filtro (busca e datas)
  [buscaInput, dataInicio, dataFim].forEach((el) => {
    if (!el) return;
    el.addEventListener("input", filterCards);
    el.addEventListener("change", filterCards);
  });

  // Botão de limpar datas. O guard não é decorativo: na tela redesenhada esse
  // botão não existe mais (o "Limpar filtros" cobre tudo), e sem o if o
  // addEventListener em null lança TypeError e derruba todo o restante deste
  // bloco — inclusive os listeners de encaixe e comentário.
  if (btnLimparDatas) {
    btnLimparDatas.addEventListener("click", () => {
      if (dataInicio) dataInicio.value = "";
      if (dataFim) dataFim.value = "";
      filterCards();
    });
  }

  if (btnLimparFiltros) {
    btnLimparFiltros.addEventListener("click", limparFiltros);
  }

  // Inicializa contagem
  filterCards();
});
// ======================================================
// 🔹 Atualiza contadores conforme filtros
// ======================================================
function atualizarContadores() {
    const todosCards = document.querySelectorAll('.card');
    const cardsVisiveis = Array.from(todosCards).filter(c => c.style.display !== 'none');

    // Total de solicitações visíveis
    const totalSolicitacoes = cardsVisiveis.length;

    // Total de procedimentos (somando badges)
    let totalProcedimentos = 0;
    cardsVisiveis.forEach(card => {
        const badge = card.querySelector('.badge-proc');
        if (badge) {
            const qtd = parseInt(badge.textContent.trim()) || 0;
            totalProcedimentos += qtd;
        }
    });

    // Atualiza o HTML dos contadores
    const solicitacoesSpan = document.querySelector('#agenda-counter .badge');
    const procedimentosSpan = document.querySelector('#agenda-counter .badge-procedimentos');

    if (solicitacoesSpan) solicitacoesSpan.textContent = `Solicitações: ${totalSolicitacoes}`;
    if (procedimentosSpan) procedimentosSpan.textContent = `Procedimentos: ${totalProcedimentos}`;
}

// ======================================================
// 🔹 Observa mudanças de filtro
// ======================================================
function aplicarFiltros() {
    const busca = document.getElementById('buscaInput').value.toLowerCase();
    const empresas = Array.from(document.querySelectorAll('#empresaDropdown input:checked')).map(e => e.value);
    const medicos = Array.from(document.querySelectorAll('#medicoDropdown input:checked')).map(m => m.value);
    const convenios = Array.from(document.querySelectorAll('#convenioDropdown input:checked')).map(c => c.value);
    const marcas = Array.from(document.querySelectorAll('#marcaDropdown input:checked')).map(m => m.value);

    document.querySelectorAll('.card').forEach(card => {
        const paciente = card.dataset.paciente;
        const empresa = card.dataset.empresa;
        const medico = card.dataset.medico;
        const convenio = card.dataset.convenio;
        const marca = card.dataset.marca;

        let visivel = true;

        if (busca && !paciente.includes(busca)) visivel = false;
        if (empresas.length && !empresas.includes(empresa)) visivel = false;
        if (medicos.length && !medicos.includes(medico)) visivel = false;
        if (convenios.length && !convenios.includes(convenio)) visivel = false;
        if (marcas.length && !marcas.includes(marca)) visivel = false;

        card.style.display = visivel ? '' : 'none';
    });

    atualizarContadores();
}
