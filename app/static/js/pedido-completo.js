/* ============================================================================
   Nova solicitação completa (pedido/novo.html) — 5 etapas como o Neo:
   Paciente → Solicitação → Itens → Anexos → Resumo.
   Só se avança pelo "Próximo", que confere a etapa (as mesmas regras do
   wizard do Neo); voltar é livre. Os campos simples são [data-k] (a chave no
   JSON do pedido); as tabelas de itens ficam em `itens`. Salvar grava em
   /pedido/salvar e depois sobe os anexos pelo /salvar_anexos de sempre.
   ========================================================================== */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const form = $("pc_form");
  const cfg = window.PC || {};
  const avisar = (m) => (window.avisar ? window.avisar(m) : alert(m));
  const esc = (s) => { const d = document.createElement("div"); d.textContent = s == null ? "" : s; return d.innerHTML; };
  const campo = (k) => form.querySelector(`[data-k="${k}"]`);
  const val = (k) => { const el = campo(k); return el ? (el.type === "checkbox" ? el.checked : (el.value || "").trim()) : ""; };
  const pôr = (k, v) => { const el = campo(k); if (!el) return; if (el.type === "checkbox") el.checked = !!v; else el.value = v == null ? "" : v; };

  let atual = 1;
  // "completo" (5 etapas, regras do Neo) ou "simplificado" (uma página, só o essencial).
  let modo = localStorage.getItem("sga_pedido_modo") === "simplificado" ? "simplificado" : "completo";
  let rascunhoPronto = false, timerRascunho = null;   // rascunho (ver "rascunho (pré-salvo)")
  let salvo = false;           // depois de salvar, sair da página não pede confirmação
  let area = (cfg.areas && cfg.areas[0]) || "oftalmo";
  // Externa ou interna: sem escolha até o usuário marcar (o servidor só manda tipo para médico/secretária).
  let tipo = cfg.tipo === "interna" || cfg.tipo === "externa" ? cfg.tipo : null;
  try {
    const ultima = localStorage.getItem("sgi_pedido_area");
    if (ultima && (cfg.areas || []).includes(ultima) && !new URLSearchParams(location.search).get("area")) area = ultima;
  } catch { /* navegador sem armazenamento */ }
  const itens = { procedimentos: [], equipe: [], opme: [], equipamentos: [], sangue: [], caixas: [], exames: [], materiais: [], lentes: [] };
  let anexos = [];             // [{file, tipo, paginas, split}] — split: um tipo por página (PDF separado)
  // Tipos que um arquivo cobre: o dele, ou os das páginas quando o PDF foi separado.
  const tiposDe = (a) => (a.split ? a.split.filter(Boolean) : [a.tipo]).map(String);
  const temTipo = (id) => anexos.some((a) => tiposDe(a).includes(String(id)));
  let docs = { obrigatorios: [], tipos: [] };

  // ---------------------------------------------------------------- etapas
  function mostrar(n) {
    atual = n;
    if (modo === "simplificado") { mostrarSimplificado(); return; }
    document.querySelectorAll(".pc-passo").forEach((s) => { s.hidden = +s.dataset.passo !== n; });
    document.querySelectorAll(".pc-etapas [data-ir]").forEach((b) => {
      const i = +b.dataset.ir;
      b.setAttribute("aria-selected", i === n ? "true" : "false");
      b.classList.toggle("feita", i < n);
    });
    $("pc_anterior").hidden = n === 1;
    $("pc_proximo").hidden = n === 5;
    $("pc_salvar").hidden = n !== 5;
    if (n === 5) montarResumo();
    window.scrollTo({ top: 0, behavior: "smooth" });
    atualizarLado();
  }
  // Voltar por clique é livre; avançar só pelo Próximo (como no Neo).
  document.querySelectorAll(".pc-etapas [data-ir]").forEach((b) => b.addEventListener("click", () => {
    const n = +b.dataset.ir;
    if (n < atual) mostrar(n);
    else if (n === atual + 1) proximo();
  }));
  $("pc_anterior").addEventListener("click", () => mostrar(Math.max(1, atual - 1)));
  // Pendência na lateral: leva à etapa (para trás sempre; para a frente só a próxima).
  document.addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-ir-lado]"); if (!b) return;
    const n = +b.dataset.irLado;
    if (n <= atual) { mostrar(n); marcarErros(n); } else if (n === atual + 1) proximo();
    else avisar("Termine a etapa " + atual + " primeiro.");
  });
  $("pc_proximo").addEventListener("click", proximo);

  function proximo() {
    const erro = conferir(atual);
    marcarErros(atual);
    if (erro.length) { avisar(erro[0]); return; }
    mostrar(atual + 1);
  }

  // ---------------------------------------------------------------- modo simplificado
  // Como o Pedido Simplificado do Neo: tudo numa página, sem etapas. Obrigatório
  // só o que a guia do SGI não nasce sem: paciente, telefone, médico, convênio
  // e procedimento com lateralidade.
  function mostrarSimplificado() {
    document.querySelectorAll(".pc-passo").forEach((s) => { s.hidden = +s.dataset.passo === 5; });
    $("pc_anterior").hidden = true; $("pc_proximo").hidden = true; $("pc_salvar").hidden = false;
    atualizarLado();
  }
  // Todo arquivo precisa dizer o que é: o tipo dele, ou o de cada página quando o PDF foi separado.
  function conferirAnexos(e) {
    anexos.forEach((a) => {
      if (a.split) { if (a.split.some((t) => !t)) e.push(`Informe o documento de cada página de "${a.file.name}".`); }
      else if (!a.tipo) e.push(`Escolha o tipo do documento de "${a.file.name}".`);
    });
  }
  function conferirSimples() {
    const e = [];
    if (!tipo) e.push("Escolha se a solicitação é externa ou interna.");
    conferirPaciente(e);
    if (!val("telefone")) e.push("Informe: telefone.");
    if (!val("medico")) e.push("Escolha o médico na lista.");
    if (!val("convenio")) e.push("Escolha o convênio na lista.");
    if (!val("tipo_atendimento")) e.push("Informe: tipo de atendimento.");
    if (!itens.procedimentos.length) e.push("Inclua ao menos um procedimento.");
    itens.procedimentos.forEach((x) => { if (!x.lateralidade) e.push(`Lateralidade de ${x.codigo}.`); });
    conferirAnexos(e);
    return e;
  }
  // Paciente do MV, ou (cirurgia geral) sem cadastro: nome completo, nascimento e sexo M/F.
  function cpfValido(c) {
    c = String(c || "").replace(/\D/g, "");
    if (c.length !== 11 || /^(\d)\1{10}$/.test(c)) return false;
    const dv = (n) => { let s = 0; for (let i = 0; i < n; i++) s += +c[i] * (n + 1 - i); return (s * 10) % 11 % 10; };
    return dv(9) === +c[9] && dv(10) === +c[10];
  }
  function conferirCpf(e) {
    if (!val("cpf")) e.push("Informe: CPF do paciente.");
    else if (!cpfValido(val("cpf"))) e.push("CPF do paciente inválido: confira os números.");
  }
  function conferirPaciente(e) {
    conferirCpf(e);
    if (!semCadastro()) { if (!val("paciente_id")) e.push("Escolha o paciente na busca do MV."); return; }
    if (val("paciente_nome").split(/\s+/).filter(Boolean).length < 2) e.push("Informe o nome completo do paciente.");
    if (!val("nascimento")) e.push("Informe a data de nascimento do paciente.");
    if (!["Masculino", "Feminino"].includes(val("sexo"))) e.push("Paciente sem cadastro: sexo Masculino ou Feminino (o aviso do MV exige).");
  }
  function pendencias() { return modo === "simplificado" ? conferirSimples() : [1, 2, 3, 4].flatMap(conferir); }
  function aplicarModo(m) {
    modo = m === "simplificado" ? "simplificado" : "completo";
    localStorage.setItem("sga_pedido_modo", modo);
    document.body.classList.toggle("pc-simplificado", modo === "simplificado");
    document.querySelectorAll(".pc-modo [data-modo]").forEach((b) => b.setAttribute("aria-checked", b.dataset.modo === modo ? "true" : "false"));
    document.querySelectorAll(".pc-campo.erro").forEach((c) => c.classList.remove("erro"));
    mostrar(modo === "simplificado" ? 1 : Math.min(atual, 4));
  }
  document.querySelectorAll(".pc-modo [data-modo]").forEach((b) => b.addEventListener("click", () => aplicarModo(b.dataset.modo)));

  // ---------------------------------------------------------------- regras por etapa
  const hoje = () => new Date().toISOString().slice(0, 10);
  function conferir(n) {
    const e = [];
    const req = (k, rot) => { if (!val(k)) e.push(`Informe: ${rot}.`); };
    if (n === 1) {
      if (!tipo) e.push("Escolha se a solicitação é externa ou interna.");
      conferirPaciente(e);
      req("sexo", "sexo"); req("telefone", "telefone");
      if (!val("convenio")) e.push("Escolha o convênio na lista.");
      req("plano", "plano");
      if (val("tem_sub_plano") === "1") req("sub_plano", "subplano");
      if (val("necessidades_especiais") === "Sim") req("necessidade_especial", "qual necessidade especial");
      if (val("medicacao_continua") === "Sim") req("medicamento", "o medicamento em uso");
      if (val("nascimento") && val("nascimento") > hoje()) e.push("Data de nascimento precisa ser até hoje.");
      if (val("validade_guia") && val("validade_guia") <= hoje()) e.push("Validade da guia precisa ser posterior a hoje.");
      if (val("validade_carteira") && val("validade_carteira") <= hoje()) e.push("Validade da carteira precisa ser posterior a hoje.");
      if (val("peso") && +val("peso") > 9999.99) e.push("Peso inválido (até 9999,99).");
    }
    if (n === 2) {
      if (!val("medico")) e.push("Escolha o médico na lista.");
      req("bloco", "bloco"); req("reserva_leito", "reserva de leito");
      if (!val("cid_01")) e.push("Escolha o CID 01 na lista.");
      req("tipo_atendimento", "tipo de atendimento"); req("carater", "caráter"); req("regime", "regime");
      if (val("data_prevista") && val("data_prevista") < hoje()) e.push("Data da cirurgia precisa ser a partir de hoje.");
      if (val("data_internacao") && val("data_internacao") < hoje()) e.push("Data de internação não pode ser anterior a hoje.");
      if (val("congelacao") === "Sim") req("laboratorio_congelacao", "laboratório de congelação");
      if (val("origem_anestesia") === "EQUIPE" && !val("anestesista")) e.push("Origem EQUIPE: escolha o anestesista.");
      if (["CONSULTÓRIO/CLÍNICA", "MÉDICO CREDENCIADO"].includes(val("honorarios_medicos"))) req("codigo_referenciado", "código referenciado do médico");
      if (val("honorarios_anestesista") === "CONSULTÓRIO") req("codigo_referenciado_anestesista", "código referenciado do anestesista");
    }
    if (n === 3) {
      const p = itens.procedimentos;
      if (!p.length) e.push("Inclua ao menos um procedimento.");
      else if (!p.some((x) => x.principal)) e.push("Marque o procedimento principal.");
      p.forEach((x) => {
        if (!x.lateralidade) e.push(`Lateralidade de ${x.codigo}.`);
        else if (x.lateralidade !== "Não se aplica" && !x.regiao) e.push(`Região de ${x.codigo} (obrigatória com lateralidade).`);
      });
      if (val("possui_opme") === "Sim" && !itens.opme.length) e.push("Marcou que possui OPME: inclua a OPME.");
      if (val("possui_caixa") === "Sim" && !itens.caixas.length) e.push("Marcou que possui caixa: inclua ao menos uma caixa.");
      if (val("tipagem_reserva") && !itens.sangue.length) e.push("Reserva de sangue marcada: cadastre o hemocomponente.");
    }
    if (n === 4) {
      const faltam = docs.obrigatorios.filter((d) => !temTipo(d.id));
      if (faltam.length) e.push("Anexe os documentos obrigatórios: " + faltam.map((d) => d.nome).join(", ") + ".");
      conferirAnexos(e);
    }
    return e;
  }
  // Borda vermelha nos obrigatórios vazios da etapa.
  function marcarErros(n) {
    const passo = form.querySelector(`.pc-passo[data-passo="${n}"]`);
    passo.querySelectorAll("[data-req]").forEach((el) => {
      const k = el.dataset.k;
      // Busca: o visível é "<k>_nome", o que vale é o código em "<k>".
      const alvo = k && k.endsWith("_nome") && campo(k.slice(0, -5)) ? k.slice(0, -5) : k;
      el.closest(".pc-campo").classList.toggle("erro", !val(alvo));
    });
  }
  form.addEventListener("input", (ev) => { const c = ev.target.closest(".pc-campo.erro"); if (c) c.classList.remove("erro"); atualizarLado(); });
  form.addEventListener("change", atualizarLado);

  // ---------------------------------------------------------------- área
  // Oftalmologia usa o formulário do modal de sempre, aberto na página (#pc_oftalmo); cirurgia geral, as etapas.
  let oftalmoPronto = false;
  function mostrarFormulario() {
    const oft = area === "oftalmo" && !!$("pc_oftalmo");
    if ($("pc_oftalmo")) $("pc_oftalmo").hidden = !oft;
    $("pc_geral").hidden = oft;
    document.querySelectorAll(".pc-modo").forEach((x) => { x.hidden = oft; });
    if (oft && !oftalmoPronto && window.abrirModalInserirExterno) {
      oftalmoPronto = true;
      window.abrirModalInserirExterno(tipo || "externa");
      if (window.definirTipoInserirExterno) window.definirTipoInserirExterno(tipo);
    }
  }
  function escolherArea(a) {
    area = a === "geral" ? "geral" : "oftalmo";
    document.querySelectorAll("[data-area]").forEach((b) => b.setAttribute("aria-checked", b.dataset.area === area ? "true" : "false"));
    const marca = area === "geral" ? "MAX DAY HOSPITAL" : "MAX DAY OFTALMO";
    $("pc_marca_lbl").textContent = marca; $("pc_l_marca").textContent = marca;
    document.querySelectorAll(".pc-so-oftalmo").forEach((x) => { x.hidden = area !== "oftalmo"; });
    const bp = document.querySelector('.pc-busca-item[data-tabela="procedimentos"]');
    bp.dataset.url = area === "geral" ? "/buscar_procedimento?area=geral" : "/buscar_procedimento";
    if (itens.procedimentos.length) { itens.procedimentos = []; desenhar("procedimentos"); }
    carregarDocs(convDocs);
    mostrarFormulario();
  }
  document.querySelectorAll("[data-area]").forEach((b) => b.addEventListener("click", () => {
    escolherArea(b.dataset.area);
    try { localStorage.setItem("sgi_pedido_area", area); } catch { /* navegador sem armazenamento */ }
  }));

  // ---------------------------------------------------------------- interna / externa
  // Externa vem do consultório (E00001); interna é pedida no hospital (I00001). Muda o título e o número.
  window.SGI_APOS_INSERIR = () => { salvo = true; setTimeout(() => { location.href = cfg.voltar || "/solicitacao"; }, 600); };
  window.fecharModalInserirExterno = () => { location.href = cfg.voltar || "/solicitacao"; };
  async function escolherTipo(t) {
    tipo = t === "interna" ? "interna" : "externa";
    if (window.definirTipoInserirExterno) window.definirTipoInserirExterno(tipo);
    if ($("pc_tipo_dica")) {
      $("pc_tipo_dica").textContent = tipo === "interna" ? "Pedida no hospital" : "Vem do consultório";
      $("pc_tipo_dica").classList.remove("pc-escolha__dica--falta");
    }
    document.querySelectorAll("[data-tipo-sol]").forEach((b) => b.setAttribute("aria-checked", b.dataset.tipoSol === tipo ? "true" : "false"));
    $("pc_titulo").textContent = "Nova solicitação " + tipo;
    document.title = document.title.replace(/Nova solicitação \w+/, "Nova solicitação " + tipo);
    try {
      const j = await (await fetch("/prox_solicitacao_id" + (tipo === "interna" ? "?tipo=interna" : ""))).json();
      if (j.proximo_id) $("pc_codigo").textContent = j.proximo_id;
    } catch { /* fica o número anterior; o definitivo sai ao salvar */ }
  }
  document.querySelectorAll("[data-tipo-sol]").forEach((b) => b.addEventListener("click", () => {
    escolherTipo(b.dataset.tipoSol);
    form.dispatchEvent(new Event("input"));   // atualiza as pendências do assistente
  }));

  const LADOS = () => area === "oftalmo"
    ? ["Olho direito", "Olho esquerdo", "Ambos os olhos"]
    : ["Direito", "Esquerdo", "Bilateral", "Não se aplica", "Superior", "Inferior"];

  // ---------------------------------------------------------------- busca genérica
  // Cada endpoint devolve um formato; tudo vira {cod, nome, sub}.
  function norm(it) {
    if (it.cod !== undefined) return it;
    if (it.ConvenioCod !== undefined) return { cod: it.ConvenioCod, nome: it.ConvenioNome, sub: "cód. " + it.ConvenioCod };
    if (it.MedicoCod !== undefined) return { cod: it.MedicoCod, nome: it.MedicoNome, sub: it.MedicoConselho ? "CRM " + it.MedicoConselho : "" };
    if (it.CidCodigo !== undefined) return { cod: it.CidCodigo, nome: `${it.CidCodigo} - ${it.CidNome}`, sub: "" };
    if (it.ProcedimentoID !== undefined) return { cod: it.ProcedimentoID, nome: it.ProcedimentoNome, sub: "cód. " + it.ProcedimentoID };
    if (it.PacienteID !== undefined) return { cod: it.PacienteID, nome: it.PacienteNome,
      sub: ["cód. MV " + it.PacienteID, it.PacienteCPF && "CPF " + it.PacienteCPF, it.PacienteNascimento].filter(Boolean).join(" · "), bruto: it };
    return { cod: "", nome: String(it), sub: "" };
  }
  function autocompletar(input, lista, url, escolher, minimo = 2, aoVazio = null) {
    let timer, ultimo = [];
    input.addEventListener("input", () => {
      clearTimeout(timer);
      const t = input.value.trim();
      if (t.length < minimo) { lista.classList.remove("aberta"); return; }
      timer = setTimeout(async () => {
        try {
          const u = typeof url === "function" ? url() : url;
          const r = await fetch(`${u}${u.includes("?") ? "&" : "?"}q=${encodeURIComponent(t)}`);
          ultimo = (await r.json()).map(norm);
          lista.innerHTML = ultimo.length
            ? ultimo.map((x, i) => `<li data-i="${i}">${esc(x.nome)}${x.sub ? `<small>${esc(x.sub)}</small>` : ""}</li>`).join("")
            : (aoVazio ? `<li class="vazio pc-cadastrar" data-cadastrar="1">Paciente não encontrado · <b>Cadastrar paciente</b></li>`
                       : `<li class="vazio">Nada encontrado</li>`);
          lista.classList.add("aberta");
        } catch { lista.classList.remove("aberta"); }
      }, 260);
    });
    lista.addEventListener("click", (ev) => {
      if (aoVazio && ev.target.closest("li[data-cadastrar]")) { lista.classList.remove("aberta"); aoVazio(input.value.trim()); return; }
      const li = ev.target.closest("li[data-i]"); if (!li) return;
      lista.classList.remove("aberta");
      escolher(ultimo[+li.dataset.i]);
    });
    input.addEventListener("keydown", (ev) => {
      const lis = [...lista.querySelectorAll("li[data-i]")]; if (!lis.length) return;
      let i = lis.findIndex((x) => x.classList.contains("ativo"));
      if (ev.key === "ArrowDown") i = Math.min(i + 1, lis.length - 1);
      else if (ev.key === "ArrowUp") i = Math.max(i - 1, 0);
      else if (ev.key === "Enter" && i >= 0) { ev.preventDefault(); lis[i].click(); return; }
      else return;
      ev.preventDefault(); lis.forEach((x) => x.classList.remove("ativo")); lis[i].classList.add("ativo");
    });
  }
  document.addEventListener("click", (ev) => { if (!ev.target.closest(".pc-busca, .pc-busca-item, .pc-busca-paciente, .pc-medico")) document.querySelectorAll(".pc-opcoes.aberta").forEach((u) => u.classList.remove("aberta")); });

  // Campos .pc-busca: o nome fica no input visível, o código no hidden.
  document.querySelectorAll(".pc-busca").forEach((box) => {
    const k = box.dataset.busca, input = box.querySelector("input[type=text]");
    autocompletar(input, box.querySelector(".pc-opcoes"), box.dataset.url, (x) => {
      input.value = x.nome; pôr(k, x.cod);
      box.classList.remove("erro");
      if (k === "convenio") aoEscolherConvenio(x);
      atualizarLado();
    });
    input.addEventListener("input", () => pôr(k, ""));   // mexeu: a escolha deixa de valer
  });

  // ---------------------------------------------------------------- paciente
  autocompletar($("pc_paciente_busca"), $("pc_paciente_lista"), "/buscar_paciente", escolherPaciente, 2, cadastrarPaciente);
  // Nada achado: o cadastro do MV abre com o que foi digitado (CPF no CPF, o resto no nome).
  function cadastrarPaciente(digitado) {
    // Cirurgia geral: o paciente entra sem cadastro no MV (nome, nascimento, sexo e
    // telefone); a recepção cadastra e vincula na admissão. Mesmo caminho do botão.
    if (area === "geral" && $("pc_sem_cadastro_btn")) { $("pc_sem_cadastro_btn").click(); return; }
    if (!window.abrirCadastroPacienteMV) { avisar("Cadastro de paciente indisponível nesta tela."); return; }
    window.abrirCadastroPacienteMV({
      valor: digitado || $("pc_paciente_busca").value,
      aoCadastrar: (p) => escolherPaciente(norm(p)),
      // CPF que já existia: lista quem são em vez de escolher sozinho.
      aoDuplicado: (lista) => {
        if (lista.length === 1) { escolherPaciente(norm(lista[0])); return; }
        const ul = $("pc_paciente_lista"), itensDup = lista.map(norm);
        ul.innerHTML = itensDup.map((x, i) => `<li data-dup="${i}">${esc(x.nome)}<small>${esc(x.sub || "")}</small></li>`).join("");
        ul.classList.add("aberta");
        ul.querySelectorAll("li[data-dup]").forEach((li) => li.addEventListener("click", () => {
          ul.classList.remove("aberta"); escolherPaciente(itensDup[+li.dataset.dup]);
        }, { once: true }));
      },
    });
  }
  const br2iso = (s) => { const m = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(s || ""); return m ? `${m[3]}-${m[2]}-${m[1]}` : ""; };
  async function escolherPaciente(x) {
    modoSemCadastro(false);
    const b = x.bruto || {};
    pôr("paciente_id", x.cod); pôr("paciente_nome", x.nome);
    pôr("cpf", b.PacienteCPF || ""); pôr("telefone", (b.PacienteTelefone || "").replace(/\s{2,}/g, " ").replace(/\/\s*$/, ""));
    $("pc_paciente_busca").value = "";
    mostrarPaciente(true);
    try {
      const j = await (await fetch(`/paciente_mv/${x.cod}`)).json();
      if (j.encontrado) {
        const p = j.paciente;
        if (p.Sexo) pôr("sexo", p.Sexo);
        if (p.Nascimento) pôr("nascimento", br2iso(p.Nascimento));
        if (p.Mae) pôr("mae", p.Mae);
        if (p.Email) pôr("email", p.Email);
        if (p.CPF) pôr("cpf", p.CPF);
        if (p.Telefone && !val("telefone")) pôr("telefone", p.Telefone);
        if (p.TelefoneFixo && p.Telefone && p.TelefoneFixo !== p.Telefone) pôr("celular", p.Telefone);
      }
    } catch { /* cadastro do MV indisponível: segue com o que a busca trouxe */ }
    guiasAbertas(x.cod);
    cartaoPaciente();
    sincronizarSN(); condicionais();
    atualizarLado();
    campo(val("telefone") ? "sexo" : "telefone")?.focus();
    guardarRascunho();
  }
  function mostrarPaciente(escolhido) {
    $("pc_busca_bloco").hidden = escolhido;
    $("pc_paciente_cartao").hidden = !escolhido;
    $("pc_paciente_campos").hidden = !escolhido;
  }
  function idade(iso) {
    if (!iso) return "";
    const n = new Date(iso + "T00:00:00"), h = new Date();
    let a = h.getFullYear() - n.getFullYear();
    if (h < new Date(h.getFullYear(), n.getMonth(), n.getDate())) a--;
    return a >= 0 ? `${a} anos` : "";
  }
  function cartaoPaciente() {
    const nome = val("paciente_nome");
    $("pc_paciente_titulo").textContent = nome || (semCadastro() ? "Nome do paciente" : "");
    $("pc_avatar").textContent = nome.split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0]).join("");
    const nasc = val("nascimento");
    $("pc_paciente_meta").textContent = [semCadastro() ? "Sem cadastro no MV" : "Cód. MV " + val("paciente_id"), val("cpf") && "CPF " + val("cpf"),
      nasc && "Nasc. " + nasc.split("-").reverse().join("/") + " (" + idade(nasc) + ")", val("sexo")].filter(Boolean).join(" · ");
  }
  // ---------------------------------------------------------------- paciente sem cadastro no MV
  // Só cirurgia geral (o bloco das etapas é dela). Nome digitado, nascimento e sexo
  // obrigatórios; o servidor confere de novo e a guia nasce sem prontuário.
  function semCadastro() { return val("sem_cadastro") === "1"; }
  function modoSemCadastro(ligar) {
    pôr("sem_cadastro", ligar ? "1" : "");
    const nome = campo("paciente_nome");
    if (nome) { nome.readOnly = !ligar; }
    $("pc_sem_cadastro_aviso").hidden = !ligar;
    const rotNasc = campo("nascimento")?.closest(".pc-campo")?.querySelector("label");
    if (rotNasc) {
      let ast = rotNasc.querySelector(".pc-req-semcad");
      if (ligar && !ast) { ast = document.createElement("b"); ast.className = "pc-req pc-req-semcad"; ast.textContent = " *"; rotNasc.appendChild(ast); }
      if (!ligar && ast) ast.remove();
    }
  }
  $("pc_sem_cadastro_btn").addEventListener("click", () => {
    const digitado = $("pc_paciente_busca").value.trim();
    ["paciente_id", "sexo", "nascimento", "cpf", "telefone", "celular", "email", "mae"].forEach((k) => pôr(k, ""));
    pôr("paciente_nome", /\d/.test(digitado) ? "" : digitado.toUpperCase());
    $("pc_paciente_busca").value = "";
    $("pc_paciente_lista").classList.remove("aberta");
    $("pc_guias_abertas").hidden = true;
    modoSemCadastro(true);
    mostrarPaciente(true);
    cartaoPaciente(); sincronizarSN(); condicionais(); atualizarLado();
    campo(val("paciente_nome") ? "sexo" : "paciente_nome")?.focus();
  });
  campo("paciente_nome")?.addEventListener("input", () => {
    if (!semCadastro()) return;
    const el = campo("paciente_nome"), pos = el.selectionStart;
    el.value = el.value.toUpperCase(); el.setSelectionRange(pos, pos);
    cartaoPaciente();
  });
  campo("nascimento")?.addEventListener("change", () => { if (semCadastro()) cartaoPaciente(); });
  campo("sexo")?.addEventListener("change", () => { if (semCadastro()) cartaoPaciente(); });

  $("pc_trocar_paciente").addEventListener("click", () => {
    modoSemCadastro(false);
    ["paciente_id", "paciente_nome", "sexo", "nascimento", "cpf", "telefone", "celular", "email", "mae"].forEach((k) => pôr(k, ""));
    $("pc_guias_abertas").hidden = true;
    mostrarPaciente(false); sincronizarSN(); atualizarLado();
    $("pc_paciente_busca").focus();
  });
  async function guiasAbertas(id) {
    const box = $("pc_guias_abertas"); box.hidden = true;
    try {
      const g = await (await fetch(`/solicitacao/guias_do_paciente?paciente=${encodeURIComponent(id)}`)).json();
      if (!Array.isArray(g) || !g.length) return;
      box.innerHTML = `<strong>Este paciente já tem ${g.length === 1 ? "uma guia" : g.length + " guias"} em andamento.</strong> Confira se não é a mesma cirurgia:<ul>` +
        g.map((x) => `<li><b>${esc(x.id)}</b> · ${esc(x.etapa)} · ${esc(x.procedimentos)} <small>(${esc(x.data)})</small></li>`).join("") + "</ul>";
      box.hidden = false;
    } catch { /* sem aviso */ }
  }

  // ---------------------------------------------------------------- convênio → plano e documentos
  async function aoEscolherConvenio(x) {
    pôr("convenio_nome", x.nome);
    const sel = $("pc_plano");
    sel.innerHTML = '<option value="">Carregando…</option>';
    limparSubplano();
    try {
      const planos = await (await fetch(`/pedido/planos/${encodeURIComponent(x.cod)}`)).json();
      sel.innerHTML = '<option value="">Selecione</option>' + planos.map((p) => `<option value="${p.cd_con_pla}">${esc(p.nome)}</option>`).join("");
      if (planos.length === 1) { sel.value = planos[0].cd_con_pla; $("pc_plano_nome").value = planos[0].nome; carregarSubplanos(); }
    } catch { sel.innerHTML = '<option value="">Não foi possível ler os planos do MV</option>'; }
    carregarDocs(x.cod);
  }
  $("pc_plano").addEventListener("change", (ev) => {
    $("pc_plano_nome").value = ev.target.value ? (ev.target.selectedOptions[0]?.text || "") : "";
    carregarSubplanos();
  });
  // Subplano (DBAMV.SUB_PLANO): só aparece — e só é exigido — quando o plano escolhido tem subplanos no MV.
  function limparSubplano() {
    $("pc_sub_plano").innerHTML = '<option value="">Selecione</option>';
    pôr("sub_plano", ""); pôr("sub_plano_nome", ""); pôr("tem_sub_plano", "");
    mostrarSubplano();
  }
  function mostrarSubplano() {
    const tem = val("tem_sub_plano") === "1";
    $("pc_sub_plano_campo").hidden = !tem;
    $("pc_sub_plano").toggleAttribute("data-req", tem);
  }
  async function carregarSubplanos() {
    limparSubplano();
    const conv = val("convenio"), plano = val("plano");
    if (!conv || !plano) return;
    let subs = [];
    try { subs = await (await fetch(`/pedido/subplanos/${encodeURIComponent(conv)}/${encodeURIComponent(plano)}`)).json(); } catch { subs = []; }
    if (val("plano") !== plano || !subs.length) return;
    const sel = $("pc_sub_plano");
    sel.innerHTML = '<option value="">Selecione</option>' + subs.map((s) => `<option value="${esc(s.cd_sub_plano)}">${esc(s.nome)}</option>`).join("");
    pôr("tem_sub_plano", "1");
    if (subs.length === 1) { sel.value = subs[0].cd_sub_plano; pôr("sub_plano_nome", subs[0].nome); }
    mostrarSubplano(); atualizarLado();
  }
  $("pc_sub_plano").addEventListener("change", (ev) => { pôr("sub_plano_nome", ev.target.value ? (ev.target.selectedOptions[0]?.text || "") : ""); });

  // Documentos: um lugar por tipo (como no NEOH). Arrastar o arquivo em cima do documento ou
  // "Anexar" já marca o tipo; os obrigatórios (Geral: os do NEOH; Oftalmo: por convênio) vêm primeiro.
  let convDocs = "";
  async function carregarDocs(conv) {
    convDocs = conv;
    try { docs = await (await fetch(`/pedido/docs_obrigatorios?convenio=${encodeURIComponent(conv)}&area=${area}`)).json(); }
    catch { docs = { obrigatorios: [], tipos: [] }; }
    desenharDocs(); desenharAnexos();
  }
  function desenharDocs() {
    const ul = $("pc_docs");
    const tipos = docs.tipos || [];
    const obrig = new Set((docs.obrigatorios || []).map((d) => String(d.id)));
    const tit = $("pc_docs_tit");
    if (!tipos.length) { ul.innerHTML = '<li class="pc-dica">Carregando a lista de documentos…</li>'; return; }
    const pend = [...obrig].filter((id) => !temTipo(id)).length;
    if (tit) tit.innerHTML = "Documentos " + (obrig.size
      ? (pend ? `<span class="pc-docs-selo">${pend} obrigatório${pend > 1 ? "s" : ""} pendente${pend > 1 ? "s" : ""}</span>` : '<span class="pc-docs-selo ok">obrigatórios completos</span>')
      : `<span class="pc-docs-selo neutro">${convDocs ? "nenhum obrigatório para este convênio" : "escolha o convênio para ver os obrigatórios"}</span>`);
    const ordem = [...tipos].sort((a, b) => (obrig.has(String(b.id)) ? 1 : 0) - (obrig.has(String(a.id)) ? 1 : 0));
    ul.innerHTML = ordem.map((d) => {
      const doTipo = anexos.filter((a) => tiposDe(a).includes(String(d.id)));
      const n = doTipo.length;
      const ob = obrig.has(String(d.id));
      const cls = n ? "ok" : (ob ? "falta" : "");
      const info = n ? "Anexado: " + doTipo.map((a) => esc(a.file.name) + (a.split ? " (páginas)" : "")).join(", ")
        : (ob ? "pendente" : "sem arquivo");
      return `<li class="pc-doc ${cls}" data-tipo="${d.id}" title="Arraste o arquivo aqui para anexar como ${esc(d.nome)}">
        <span class="pc-doc-ico" aria-hidden="true">${n ? "✓" : (ob ? "!" : "+")}</span>
        <span class="pc-doc-txt"><b>${esc(d.nome)}${ob ? ' <span class="pc-doc-tag">obrigatório</span>' : ""}</b><small>${info}</small></span>
        <button type="button" class="pc-doc-anexar" data-tipo="${d.id}">${n ? "+ Mais" : "Anexar"}</button></li>`;
    }).join("");
  }
  // escolher arquivos já com o tipo do documento
  const inpTipo = document.createElement("input");
  inpTipo.type = "file"; inpTipo.multiple = true; inpTipo.hidden = true;
  inpTipo.accept = ".pdf,.jpg,.jpeg,.png,.tif,.tiff,.doc,.docx";
  document.body.appendChild(inpTipo);
  inpTipo.addEventListener("change", () => { adicionarArquivos([...inpTipo.files], inpTipo.dataset.tipo); inpTipo.value = ""; });
  $("pc_docs").addEventListener("click", (ev) => {
    const b = ev.target.closest(".pc-doc-anexar"); if (!b) return;
    inpTipo.dataset.tipo = b.dataset.tipo; inpTipo.click();
  });
  ["dragenter", "dragover"].forEach((e) => $("pc_docs").addEventListener(e, (ev) => {
    const li = ev.target.closest(".pc-doc"); if (!li) return;
    ev.preventDefault();
    $("pc_docs").querySelectorAll(".pc-doc.sobre").forEach((x) => { if (x !== li) x.classList.remove("sobre"); });
    li.classList.add("sobre");
  }));
  $("pc_docs").addEventListener("dragleave", (ev) => {
    const li = ev.target.closest(".pc-doc"); if (li && !li.contains(ev.relatedTarget)) li.classList.remove("sobre");
  });
  $("pc_docs").addEventListener("drop", (ev) => {
    const li = ev.target.closest(".pc-doc");
    $("pc_docs").querySelectorAll(".pc-doc.sobre").forEach((x) => x.classList.remove("sobre"));
    if (!li || !ev.dataTransfer?.files.length) return;
    ev.preventDefault(); adicionarArquivos([...ev.dataTransfer.files], li.dataset.tipo);
  });

  // ---------------------------------------------------------------- médico
  const fixos = cfg.medicos_fixos;
  if (Array.isArray(fixos)) {
    const inp = $("pc_medico"), sel = $("pc_medico_sel");
    const usar = (m) => { pôr("medico", m ? m.MedicoCod : ""); inp.value = m ? m.MedicoNome : ""; atualizarLado(); };
    if (fixos.length > 1) {
      inp.hidden = true; sel.hidden = false;
      sel.innerHTML = '<option value="">Escolha o médico</option>' + fixos.map((m, i) => `<option value="${i}">${esc(m.MedicoNome)}</option>`).join("");
      sel.onchange = () => usar(fixos[sel.value] || null);
    } else { inp.readOnly = true; usar(fixos[0] || null); }
  } else {
    autocompletar($("pc_medico"), $("pc_medico_lista"), "/buscar_medico", (x) => { $("pc_medico").value = x.nome; pôr("medico", x.cod); atualizarLado(); });
    $("pc_medico").addEventListener("input", () => pôr("medico", ""));
  }

  // ---------------------------------------------------------------- bloco → salas; tipos de anestesia do MV
  campo("bloco").addEventListener("change", async () => {
    const sel = $("pc_sala");
    if (!val("bloco")) { sel.innerHTML = '<option value="">Escolha o bloco</option>'; return; }
    sel.innerHTML = '<option value="">Carregando…</option>';
    try {
      const s = await (await fetch(`/pedido/salas?bloco=${encodeURIComponent(val("bloco"))}`)).json();
      sel.innerHTML = '<option value="">Sem sala definida</option>' + s.map((x) => `<option value="${x.cod}">${esc(x.nome)}${x.centro ? " · " + esc(x.centro) : ""}</option>`).join("");
    } catch { sel.innerHTML = '<option value="">Salas do MV indisponíveis</option>'; }
  });
  $("pc_sala").addEventListener("change", (ev) => { $("pc_sala_nome").value = ev.target.value ? ev.target.selectedOptions[0].text : ""; });
  (async () => {
    try {
      const t = await (await fetch("/pedido/tipos_anestesia")).json();
      if (!t.length) return;
      const sel = campo("tipo_anestesia");
      const antes = sel.value;
      sel.innerHTML = '<option value="">Selecione</option>' + t.map((x) => `<option data-cod="${x.cod}">${esc(x.nome)}</option>`).join("");
      if (antes) sel.value = antes;
    } catch { /* fica a lista fixa */ }
  })();

  // ---------------------------------------------------------------- tabelas de itens
  const ATIV = ["1 AUXILIAR", "2 AUXILIAR", "3 AUXILIAR", "OUTROS AUXILIARES", "CLINICO", "PERFUNSIONISTA", "INSTRUMENTADOR",
    "CONSULTOR", "ANESTESISTA AUXILIAR", "PEDIATRA NA SALA DE PARTO", "AUXILIAR SADT", "INTENSIVISTA", "ENFERMAGEM"];
  const opts = (lista, v) => '<option value="">—</option>' + lista.map((o) => `<option${o === v ? " selected" : ""}>${esc(o)}</option>`).join("");
  const qtd = (v) => `<input type="number" min="1" data-c="qtd" value="${esc(v || 1)}" class="pc-qtd">`;
  const rem = '<button type="button" class="pc-rem" data-rem title="Remover" aria-label="Remover">&times;</button>';
  const COLS = {
    procedimentos: (x, i) => `
      <td><input type="radio" name="pc_principal" data-c="principal" ${x.principal ? "checked" : ""} aria-label="Principal"></td>
      <td><b class="pc-cod">${esc(x.codigo)}</b> ${esc(x.nome)}</td><td>${qtd(x.qtd)}</td>
      <td><select data-c="lateralidade">${opts(LADOS(), x.lateralidade)}</select></td>
      <td><input type="text" data-c="regiao" value="${esc(x.regiao || "")}" placeholder="${area === "oftalmo" ? "Olho" : "Ex.: joelho"}"></td>
      <td><input type="checkbox" data-c="particular" ${x.particular ? "checked" : ""} aria-label="Particular"></td><td>${rem}</td>`,
    equipe: (x) => `<td>${esc(x.nome)}</td><td><select data-c="atividade">${opts(ATIV, x.atividade)}</select></td><td>${rem}</td>`,
    opme: (x) => `<td><b class="pc-cod">${esc(x.codigo)}</b> ${esc(x.nome)}</td><td>${qtd(x.qtd)}</td>
      <td><input type="text" data-c="fornecedor" value="${esc(x.fornecedor || "")}"></td>
      <td><input type="checkbox" data-c="retirada" ${x.retirada ? "checked" : ""} aria-label="OPME de retirada"></td><td>${rem}</td>`,
    equipamentos: (x) => `<td>${esc(x.nome)}</td><td>${qtd(x.qtd)}</td><td><input type="text" data-c="obs" value="${esc(x.obs || "")}"></td><td>${rem}</td>`,
    sangue: (x) => `<td>${esc(x.nome)}</td><td>${qtd(x.qtd)}</td><td>${rem}</td>`,
    caixas: (x) => `<td>${esc(x.nome)}</td><td>${qtd(x.qtd)}</td><td><input type="text" data-c="obs" value="${esc(x.obs || "")}"></td><td>${rem}</td>`,
    exames: (x) => `<td><b class="pc-cod">${esc(x.codigo)}</b> ${esc(x.nome)}</td><td>${qtd(x.qtd)}</td><td>${rem}</td>`,
    materiais: (x) => `<td><b class="pc-cod">${esc(x.codigo)}</b> ${esc(x.nome)}</td><td>${qtd(x.qtd)}</td><td>${rem}</td>`,
    lentes: (x) => `<td><b class="pc-cod">${esc(x.codigo)}</b> ${esc(x.nome)}</td><td><input type="text" data-c="dioptria" value="${esc(x.dioptria || "")}" placeholder="+21,5"></td><td>${qtd(x.qtd)}</td><td>${rem}</td>`,
  };
  function desenhar(t) {
    const tb = $(`pc_t_${t}`).querySelector("tbody");
    tb.innerHTML = itens[t].length ? itens[t].map((x, i) => `<tr data-i="${i}">${COLS[t](x, i)}</tr>`).join("")
      : `<tr class="vazio"><td colspan="9">Nenhum item.</td></tr>`;
    $(`pc_t_${t}`).closest(".pc-tabela-wrap").classList.toggle("vazia", !itens[t].length);
    atualizarLado();    guardarRascunho();
  }
  Object.keys(itens).forEach((t) => {
    desenhar(t);
    const tb = $(`pc_t_${t}`).querySelector("tbody");
    tb.addEventListener("input", (ev) => sincronizar(t, ev));
    tb.addEventListener("change", (ev) => sincronizar(t, ev));
    tb.addEventListener("click", (ev) => {
      if (!ev.target.closest("[data-rem]")) return;
      const i = +ev.target.closest("tr").dataset.i;
      itens[t].splice(i, 1);
      if (t === "procedimentos" && itens[t].length && !itens[t].some((x) => x.principal)) itens[t][0].principal = true;
      desenhar(t);
    });
  });
  function sincronizar(t, ev) {
    const el = ev.target, c = el.dataset.c, tr = el.closest("tr"); if (!c || !tr) return;
    const x = itens[t][+tr.dataset.i];
    if (c === "principal") { itens[t].forEach((y) => { y.principal = false; }); x.principal = true; }
    else x[c] = el.type === "checkbox" ? el.checked : el.value;
    atualizarLado();
  }
  function adicionar(t, x) {
    const novo = { codigo: String(x.cod || ""), nome: x.nome, qtd: 1 };
    if (t === "procedimentos") {
      if (itens[t].some((y) => y.codigo === novo.codigo)) { avisar("Este procedimento já está na lista."); return; }
      novo.principal = !itens[t].length;
      if (area === "oftalmo") novo.regiao = "Olho";
    }
    if (t === "equipe" && itens[t].some((y) => y.codigo === novo.codigo)) { avisar("Este médico já está na equipe."); return; }
    itens[t].push(novo); desenhar(t);
  }
  document.querySelectorAll(".pc-busca-item").forEach((box) => {
    const input = box.querySelector("input");
    autocompletar(input, box.querySelector(".pc-opcoes"), () => box.dataset.url, (x) => { adicionar(box.dataset.tabela, x); input.value = ""; input.focus(); });
  });
  $("pc_add_sangue").addEventListener("change", (ev) => {
    if (!ev.target.value) return;
    if (!itens.sangue.some((y) => y.nome === ev.target.value)) { itens.sangue.push({ nome: ev.target.value, qtd: 1 }); desenhar("sangue"); }
    ev.target.value = "";
  });
  $("pc_add_caixa").addEventListener("keydown", (ev) => {
    if (ev.key !== "Enter") return; ev.preventDefault();
    const n = ev.target.value.trim(); if (!n) return;
    itens.caixas.push({ nome: n, qtd: 1 }); desenhar("caixas"); ev.target.value = "";
  });

  // ---------------------------------------------------------------- anexos
  const tamanho = (b) => b > 1048576 ? (b / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1024)) + " KB";
  // Tipo sugerido pelo nome do arquivo (confere-se na tabela).
  const PISTAS = [
    [/PEDIDO|SOLICITA|\bSOL\b|SADT|REQUISI/, /PEDIDO/],
    [/CARTEIR|CARTAO|CARTÃO|\bCART\b/, /CARTEIR/],
    [/GUIA.*AUTORI|AUTORIZA|SENHA/, /GUIA AUTORIZADA/],
    [/OR[CÇ]AMENTO/, /OR[CÇ]AMENTO/],
    [/COTA[CÇ]/, /COTA[CÇ][AÃ]O OPME/],
    [/EXAME|LAUDO|RELAT|RESSON|TOMOG|RAIO|ULTRA|\bUSG\b|\bRX\b|\bRM\b|\bTC\b/, /RELAT|EXAME/],
  ];
  function sugerir(nomeArq) {
    const n = nomeArq.toUpperCase().replace(/[_\-.]+/g, " ");
    const tipos = docs.tipos || [];
    for (const [arq, tipo] of PISTAS) {
      if (!arq.test(n)) continue;
      const cands = tipos.filter((t) => tipo.test(t.nome.toUpperCase()));
      const livre = cands.find((t) => !temTipo(t.id));
      const t = livre || cands[0];
      if (t) return String(t.id);
    }
    return "";
  }
  function adicionarArquivos(files, tipo) {
    files.forEach((f) => {
      const a = { file: f, tipo: tipo ? String(tipo) : sugerir(f.name), paginas: null, split: null, viaTipo: !!tipo };
      anexos.push(a);
      if (/\.pdf$/i.test(f.name)) contarPaginas(a);
    });
    desenharAnexos(); atualizarLado(); guardarRascunho();
  }
  $("pc_arquivos").addEventListener("change", (ev) => { adicionarArquivos([...ev.target.files]); ev.target.value = ""; });
  const upl = document.querySelector(".pc-upload");
  ["dragenter", "dragover"].forEach((e) => upl.addEventListener(e, (ev) => { ev.preventDefault(); upl.classList.add("sobre"); }));
  ["dragleave", "drop"].forEach((e) => upl.addEventListener(e, () => upl.classList.remove("sobre")));
  upl.addEventListener("drop", (ev) => { ev.preventDefault(); if (ev.dataTransfer?.files.length) adicionarArquivos([...ev.dataTransfer.files]); });
  // Ctrl+V na etapa de anexos: arquivo copiado ou print da tela
  document.addEventListener("paste", (ev) => {
    const passo = document.querySelector('.pc-passo[data-passo="4"]');
    if (!passo || passo.hidden || ev.target.closest?.("input[type=text], textarea")) return;
    const fs = ev.clipboardData?.files; if (!fs?.length) return;
    ev.preventDefault();
    const carimbo = new Date().toISOString().slice(0, 19).replace(/[-:T]/g, "");
    adicionarArquivos([...fs].map((f, i) => (f.name && f.name !== "image.png") ? f
      : new File([f], `colado-${carimbo}${i ? "-" + i : ""}.${(f.type.split("/")[1] || "png").replace("jpeg", "jpg")}`, { type: f.type })));
  });
  // PDF com mais de uma página pode ser SEPARADO: cada página recebe o seu documento e as do mesmo
  // tipo viram um anexo só (o mesmo /dividir_anexo_pdf do modal de anexos), ao salvar a solicitação.
  async function contarPaginas(a) {
    a.paginas = 0;   // verificando
    try {
      const fd = new FormData(); fd.append("arquivo", a.file);
      const ctrl = new AbortController(); const teto = setTimeout(() => ctrl.abort(), 25000);
      const info = await (await fetch("/pdf_info", { method: "POST", body: fd, signal: ctrl.signal })).json();
      clearTimeout(teto);
      a.paginas = info && info.ok ? info.paginas : -1;
    } catch { a.paginas = -1; }   // -1: não deu para contar; o botão tenta de novo
    desenharAnexos();
    // anexado direto num documento e com várias páginas: leva a pessoa à pergunta "é tudo isso?"
    if (a.viaTipo && a.paginas > 1) {
      const tr = $("pc_t_anexos").querySelector(`tr[data-i="${anexos.indexOf(a)}"]`);
      tr?.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }
  function opcoesTipos(sel, vazio) {
    return `<option value="">${vazio}</option>` + (docs.tipos || []).map((t) =>
      `<option value="${t.id}"${String(t.id) === String(sel) ? " selected" : ""}>${esc(t.nome)}</option>`).join("");
  }
  // Visualização da página escolhida (o próprio leitor de PDF do navegador, sem mandar nada ao servidor).
  const urls = new WeakMap();
  function urlPagina(a, pg) {
    if (!urls.has(a.file)) urls.set(a.file, URL.createObjectURL(a.file));
    return `${urls.get(a.file)}#page=${pg + 1}&toolbar=0&navpanes=0&view=FitH`;
  }
  function mostrarPagina(i, pg) {
    const a = anexos[i]; if (!a || !a.split) return;
    a.verPg = pg;
    const box = $("pc_t_anexos").querySelector(`tr.pc-pgs[data-i="${i}"]`); if (!box) return;
    box.querySelectorAll(".pc-pg2").forEach((x) => x.classList.toggle("ativa", +x.dataset.pgl === pg));
    const ver = box.querySelector(".pc-sepbox__ver");
    ver.querySelector(".pc-sepbox__rot").innerHTML = `Página <b>${pg + 1}</b> de ${a.split.length}`;
    const novo = document.createElement("iframe");          // iframe novo: o leitor só troca de página recarregando
    novo.title = `Página ${pg + 1}`; novo.src = urlPagina(a, pg);
    ver.querySelector("iframe").replaceWith(novo);
  }
  // "Vai virar: PEDIDO MÉDICO (pág. 1) · RELATÓRIO/EXAMES (pág. 2–3)"
  function resumoSeparacao(a) {
    const nome = (id) => (docs.tipos || []).find((t) => String(t.id) === String(id))?.nome || "";
    const grupos = new Map();
    a.split.forEach((t, pg) => { if (t) { if (!grupos.has(t)) grupos.set(t, []); grupos.get(t).push(pg + 1); } });
    const faixa = (l) => l.reduce((acc, n) => {
      const u = acc[acc.length - 1];
      if (u && n === u[1] + 1) u[1] = n; else acc.push([n, n]);
      return acc;
    }, []).map(([x, y]) => (x === y ? `${x}` : `${x}–${y}`)).join(", ");
    const falta = a.split.filter((t) => !t).length;
    const partes = [...grupos].map(([t, l]) => `<b>${esc(nome(t))}</b> (pág. ${faixa(l)})`);
    return (partes.length ? `Vai virar ${partes.length} anexo${partes.length > 1 ? "s" : ""}: ${partes.join(" · ")}` : "")
      + (falta ? `${partes.length ? " · " : ""}<span class="falta">${falta} página${falta > 1 ? "s" : ""} sem documento</span>` : "");
  }
  function desenharAnexos() {
    const tb = $("pc_t_anexos").querySelector("tbody");
    tb.innerHTML = anexos.length ? anexos.map((a, i) => {
      const ehPdf = /\.pdf$/i.test(a.file.name);
      // Todo PDF mostra o botão logo abaixo do nome: separa quando tem mais de uma página,
      // diz que é de uma página só, ou tenta contar de novo se a contagem falhou.
      if (ehPdf && a.paginas == null) setTimeout(() => contarPaginas(a), 0);
      const sep = !ehPdf ? ""
        : (a.paginas == null || a.paginas === 0) ? '<button type="button" class="pc-sep-btn" disabled>Verificando páginas…</button>'
        : a.paginas === -1 ? '<button type="button" class="pc-sep-btn" data-recontar>Separar páginas</button>'
        : a.paginas === 1 ? '<button type="button" class="pc-sep-btn" disabled title="Só tem uma página">PDF de 1 página (nada a separar)</button>'
        : `<button type="button" class="pc-sep-btn${a.split ? " ativo" : ""}${a.viaTipo ? " destaque" : ""}" data-sep>${a.split ? "Não separar" : `Separar páginas (${a.paginas})`}</button>`;
      const nomeTipo = (docs.tipos || []).find((t) => String(t.id) === String(a.tipo))?.nome || "este documento";
      const pergunta = a.viaTipo && a.paginas > 1 && !a.split
        ? `<div class="pc-sep-pergunta">PDF com <b>${a.paginas} páginas</b>: todas são <b>${esc(nomeTipo)}</b>? Se não, clique em <b>Separar páginas</b> e informe o documento de cada uma.</div>` : "";
      const linha = `<tr data-i="${i}"><td>${esc(a.file.name)}${sep ? `<div class="pc-sep">${sep}</div>` : ""}${pergunta}</td>
        <td>${a.split ? '<span class="pc-sep-dica">um documento por página ↓</span>' : `<select data-tipo class="${a.tipo ? "" : "falta"}">${opcoesTipos(a.tipo, "Escolha o tipo…")}</select>`}</td>
        <td>${tamanho(a.file.size)}</td><td>${rem}</td></tr>`;
      if (!a.split) return linha;
      const ver = Math.min(a.verPg || 0, a.split.length - 1);
      const pags = a.split.map((t, pg) => `<div class="pc-pg2${pg === ver ? " ativa" : ""}${t ? " ok" : " falta"}" data-pgl="${pg}">
        <button type="button" class="pc-pg2__n" data-ver="${pg}" title="Ver a página ${pg + 1}">${pg + 1}</button>
        <select data-pg="${pg}" aria-label="Documento da página ${pg + 1}">${opcoesTipos(t, "Escolha o documento…")}</select>
        <button type="button" class="pc-pg2__olho" data-ver="${pg}" title="Ver a página ${pg + 1}" aria-label="Ver a página ${pg + 1}"><i class="fa-regular fa-eye" aria-hidden="true"></i></button></div>`).join("");
      return linha + `<tr class="pc-pgs" data-i="${i}"><td colspan="4"><div class="pc-sepbox">
        <div class="pc-sepbox__lista">
          <div class="pc-sepbox__topo"><b>Documento de cada página</b>
            <label>Todas as páginas: <select data-todas>${opcoesTipos("", "escolher…")}</select></label></div>
          <div class="pc-sepbox__pgs">${pags}</div>
          <p class="pc-sepbox__resumo">${resumoSeparacao(a)}</p>
        </div>
        <div class="pc-sepbox__ver"><div class="pc-sepbox__rot">Página <b>${ver + 1}</b> de ${a.split.length}</div>
          <iframe title="Página ${ver + 1}" src="${urlPagina(a, ver)}"></iframe></div>
      </div></td></tr>`;
    }).join("") : '<tr class="vazio"><td colspan="4">Nenhum arquivo.</td></tr>';
    desenharDocs();
  }
  $("pc_t_anexos").addEventListener("change", (ev) => {
    const tr = ev.target.closest("tr"); if (!tr) return;
    const a = anexos[+tr.dataset.i]; if (!a) return;
    if (ev.target.matches("[data-tipo]")) { a.tipo = ev.target.value; ev.target.classList.toggle("falta", !a.tipo); }
    else if (ev.target.matches("[data-pg]")) {
      const pg = +ev.target.dataset.pg;
      a.split[pg] = ev.target.value;
      const linhaPg = ev.target.closest(".pc-pg2");
      linhaPg.classList.toggle("ok", !!ev.target.value); linhaPg.classList.toggle("falta", !ev.target.value);
      tr.querySelector(".pc-sepbox__resumo").innerHTML = resumoSeparacao(a);
      // escolheu: já mostra a próxima página sem documento, para seguir sem clicar
      const prox = a.split.findIndex((t, k) => k > pg && !t);
      if (ev.target.value && prox >= 0) { mostrarPagina(+tr.dataset.i, prox); tr.querySelector(`select[data-pg="${prox}"]`)?.focus(); }
    }
    else if (ev.target.matches("[data-todas]")) {
      if (!ev.target.value) return;
      a.split = a.split.map(() => ev.target.value);
      desenharAnexos();
    }
    else return;
    desenharDocs(); atualizarLado(); guardarRascunho();
  });
  // Ao entrar no campo de uma página, a visualização vai para ela.
  $("pc_t_anexos").addEventListener("focusin", (ev) => {
    const sel = ev.target.closest("select[data-pg]"); if (!sel) return;
    const tr = sel.closest("tr"), a = anexos[+tr.dataset.i];
    if (a && (a.verPg || 0) !== +sel.dataset.pg) mostrarPagina(+tr.dataset.i, +sel.dataset.pg);
  });
  $("pc_t_anexos").addEventListener("click", (ev) => {
    const tr = ev.target.closest("tr"); if (!tr) return;
    const i = +tr.dataset.i;
    const verBtn = ev.target.closest("[data-ver]");
    if (verBtn) { mostrarPagina(i, +verBtn.dataset.ver); return; }
    if (ev.target.closest("[data-recontar]")) { contarPaginas(anexos[i]); desenharAnexos(); return; }
    if (ev.target.closest("[data-sep]")) {
      const a = anexos[i];
      a.split = a.split ? null : Array.from({ length: a.paginas }, () => a.tipo || "");
      desenharAnexos(); atualizarLado(); guardarRascunho(); return;
    }
    if (!ev.target.closest("[data-rem]")) return;
    anexos.splice(i, 1); desenharAnexos(); atualizarLado(); guardarRascunho();
  });

  // ---------------------------------------------------------------- coleta, lateral, resumo
  function coletar() {
    const d = { area, tipo, modo };
    form.querySelectorAll("[data-k]").forEach((el) => {
      d[el.dataset.k] = el.type === "checkbox" ? el.checked : (el.value || "").trim();
    });
    const ta = campo("tipo_anestesia").selectedOptions[0];
    if (ta && ta.dataset.cod) d.tipo_anestesia_cod = ta.dataset.cod;
    Object.keys(itens).forEach((t) => { d[t] = itens[t]; });
    d.anexos = anexos.map((a) => ({ nome: a.file.name, tipo: a.split ? "" : a.tipo, paginas: a.split || undefined }));
    return d;
  }
  function atualizarLado() {
    guardarRascunho();
    $("pc_l_medico").textContent = val("medico_nome") || "—";
    $("pc_l_paciente").textContent = val("paciente_nome") || "—";
    $("pc_l_convenio").textContent = [val("convenio_nome"), $("pc_plano_nome").value, val("sub_plano_nome")].filter(Boolean).join(" · ") || "—";
    const pp = itens.procedimentos.find((x) => x.principal) || itens.procedimentos[0];
    $("pc_l_proc").textContent = pp ? `${pp.codigo} - ${pp.nome}${itens.procedimentos.length > 1 ? ` (+${itens.procedimentos.length - 1})` : ""}` : "—";
    const NOMES = ["", "Paciente", "Solicitação", "Itens", "Anexos"];
    if (modo === "simplificado") {
      const l = conferirSimples();
      $("pc_falta").innerHTML = l.length ? `<b>${l.length}</b> pendência${l.length > 1 ? "s" : ""} para salvar` : '<span class="ok">✓ Pronto para salvar</span>';
      $("pc_falta_lista").innerHTML = l.map((t) => `<li class="pc-falta-item">${esc(t)}</li>`).join("");
      $("pc_rodape_info").textContent = "Pedido simplificado";
      return;
    }
    const por = [1, 2, 3, 4].map((i) => conferir(i));
    const falta = por.reduce((n, l) => n + l.length, 0);
    $("pc_falta").innerHTML = falta ? `<b>${falta}</b> pendência${falta > 1 ? "s" : ""} para salvar` : '<span class="ok">✓ Pronto para salvar</span>';
    $("pc_falta_lista").innerHTML = por.map((l, i) => l.length
      ? `<li><button type="button" data-ir-lado="${i + 1}"><b>${i + 1}</b> ${NOMES[i + 1]}<span>${l.length}</span></button></li>` : "").join("");
    document.querySelectorAll(".pc-etapas [data-pend]").forEach((sm) => {
      const n = +sm.dataset.pend, l = n <= 4 ? por[n - 1].length : 0;
      sm.textContent = n < 5 ? (l ? `${l} pendente${l > 1 ? "s" : ""}` : "completo") : "";
      sm.className = l ? "" : "ok";
    });
    $("pc_rodape_info").textContent = `Etapa ${atual} de 5`;
  }
  // Rótulo de cada campo, para o resumo.
  function rotulo(el) { const c = el.closest(".pc-campo"); const l = c && c.querySelector(".pc-rot, label"); return l ? l.textContent.replace("*", "").trim() : el.dataset.k; }
  function montarResumo() {
    const pend = pendencias();
    const box = $("pc_pendencias");
    box.hidden = !pend.length;
    box.innerHTML = pend.length ? `<strong>Antes de salvar:</strong><ul>${pend.map((p) => `<li>${esc(p)}</li>`).join("")}</ul>` : "";
    const secoes = [];
    form.querySelectorAll(".pc-passo").forEach((passo) => {
      if (+passo.dataset.passo > 2) return;
      let titulo = null, linhas = [];
      const fechar = () => { if (titulo && linhas.length) secoes.push(`<section><h3>${esc(titulo)}</h3><dl>${linhas.join("")}</dl></section>`); linhas = []; };
      passo.querySelectorAll("h2.pc-bloco, [data-k]").forEach((el) => {
        if (el.matches("h2")) { fechar(); titulo = el.textContent.trim(); return; }
        if (el.type === "hidden") return;
        const v = el.type === "checkbox" ? (el.checked ? "Sim" : "") : (el.tagName === "SELECT" ? (el.value ? el.selectedOptions[0].text : "") : el.value.trim());
        if (v) linhas.push(`<dt>${esc(rotulo(el))}</dt><dd>${esc(v)}</dd>`);
      });
      fechar();
    });
    const tab = (t, titulo, f) => itens[t].length ? `<section><h3>${titulo}</h3><ul>${itens[t].map((x) => `<li>${f(x)}</li>`).join("")}</ul></section>` : "";
    secoes.push(
      tab("procedimentos", "Procedimentos", (x) => `${x.principal ? "<b>Principal</b> · " : ""}${esc(x.codigo)} - ${esc(x.nome)} · qtd ${esc(x.qtd)} · ${esc(x.lateralidade || "sem lado")}${x.regiao ? " (" + esc(x.regiao) + ")" : ""}${x.particular ? " · particular" : ""}`),
      tab("equipe", "Equipe médica", (x) => `${esc(x.nome)} · ${esc(x.atividade || "sem atividade")}`),
      tab("opme", "OPME", (x) => `${esc(x.codigo)} - ${esc(x.nome)} · qtd ${esc(x.qtd)}${x.fornecedor ? " · " + esc(x.fornecedor) : ""}${x.retirada ? " · retirada" : ""}`),
      tab("equipamentos", "Equipamentos", (x) => `${esc(x.nome)} · qtd ${esc(x.qtd)}`),
      tab("sangue", "Sangue e hemoderivados", (x) => `${esc(x.nome)} · qtd ${esc(x.qtd)}`),
      tab("caixas", "Caixas", (x) => `${esc(x.nome)} · qtd ${esc(x.qtd)}`),
      tab("exames", "Exames e serviços", (x) => `${esc(x.codigo)} - ${esc(x.nome)} · qtd ${esc(x.qtd)}`),
      tab("materiais", "Materiais e medicamentos", (x) => `${esc(x.codigo)} - ${esc(x.nome)} · qtd ${esc(x.qtd)}`),
      area === "oftalmo" ? tab("lentes", "Lentes", (x) => `${esc(x.nome)}${x.dioptria ? " · " + esc(x.dioptria) : ""} · qtd ${esc(x.qtd)}`) : "",
      anexos.length ? `<section><h3>Anexos</h3><ul>${anexos.map((a) => `<li>${esc(a.file.name)}${tiposDe(a).filter(Boolean).length ? " · " + esc([...new Set(tiposDe(a).filter(Boolean))].map((id) => (docs.tipos.find((t) => String(t.id) === id) || {}).nome || "").join(", ")) : ""}${a.split ? " (separado por página)" : ""}</li>`).join("")}</ul></section>` : "",
    );
    $("pc_resumo").innerHTML = secoes.join("");
  }

  // ---------------------------------------------------------------- salvar
  $("pc_salvar").addEventListener("click", async () => {
    const pend = pendencias();
    if (pend.length) { if (modo === "completo") montarResumo(); avisar(pend[0]); return; }
    if (!confirm("Deseja salvar a solicitação?")) return;
    const bt = $("pc_salvar"); bt.disabled = true; bt.textContent = "Salvando…";
    try {
      const d = coletar();
      const r = await fetch("/pedido/salvar", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(d) });
      const j = await r.json();
      if (!j.sucesso) { avisar(j.mensagem || "Não foi possível salvar."); return; }
      let msg = `Solicitação ${j.SolicitacaoID} criada.`;
      if (j.aviso) msg += " " + j.aviso;
      let falhou = false;
      // PDFs separados: um envio por arquivo, cada página com o seu documento
      for (const a of anexos.filter((x) => x.split)) {
        const fd = new FormData();
        fd.append("solicitacao_id", j.SolicitacaoID); fd.append("paciente_id", d.paciente_id || "");
        fd.append("arquivo", a.file); fd.append("paginas", JSON.stringify(a.split));
        try {
          const ra = await fetch("/dividir_anexo_pdf", { method: "POST", body: fd });
          const ja = await ra.json().catch(() => ({}));
          if (!ra.ok || ja.status === "erro") falhou = true;
        } catch { falhou = true; }
      }
      const inteiros = anexos.filter((x) => !x.split);
      if (inteiros.length) {
        const fd = new FormData();
        fd.append("solicitacao_id", j.SolicitacaoID); fd.append("paciente_id", d.paciente_id || "");
        inteiros.forEach((a, i) => { fd.append(`arquivo_${i}`, a.file); fd.append(`anexo_nome_${i}`, a.file.name); fd.append(`anexo_tipo_${i}`, a.tipo || ""); });
        try {
          const ra = await fetch("/salvar_anexos", { method: "POST", body: fd });
          const ja = await ra.json().catch(() => ({}));
          if (!ra.ok || ja.status === "erro") falhou = true;
        } catch { falhou = true; }
      }
      if (falhou) msg += " Algum anexo não subiu: confira pela guia.";
      avisar(msg);
      salvo = true;
      await apagarRascunho();
      setTimeout(() => { location.href = cfg.voltar || "/autorizacao"; }, 900);
    } catch {
      avisar("Erro de comunicação com o servidor.");
    } finally { bt.disabled = false; bt.textContent = "Salvar solicitação"; }
  });

  // ---------------------------------------------------------------- Sim / Não em botões
  // Select só com Não/Sim/Não informado vira um grupo de botões (um clique em
  // vez de abrir a lista). O select continua sendo o valor lido.
  const SN = ["Não", "Sim", "Não informado"];
  form.querySelectorAll("select[data-k]").forEach((sel) => {
    const ops = [...sel.options].map((o) => o.text).filter((t) => t && t !== "Selecione");
    if (!ops.length || !ops.every((t) => SN.includes(t))) return;
    const g = document.createElement("div");
    g.className = "pc-sn"; g.setAttribute("role", "radiogroup");
    ops.forEach((t) => {
      const b = document.createElement("button");
      b.type = "button"; b.setAttribute("role", "radio"); b.dataset.v = t;
      b.textContent = t === "Não informado" ? "N/I" : t;
      if (t === "Não informado") b.title = "Não informado";
      b.addEventListener("click", () => {
        sel.value = sel.value === t ? "" : t;
        sel.dispatchEvent(new Event("change", { bubbles: true }));
        sel.closest(".pc-campo").classList.remove("erro");
      });
      g.appendChild(b);
    });
    sel.hidden = true; sel.after(g);
  });
  function sincronizarSN() {
    form.querySelectorAll(".pc-sn").forEach((g) => {
      const v = g.previousElementSibling.value;
      g.querySelectorAll("button").forEach((b) => b.setAttribute("aria-checked", b.dataset.v === v ? "true" : "false"));
    });
  }
  // Campo que só vale com uma resposta (data-se="chave=valor").
  function condicionais() {
    form.querySelectorAll("[data-se]").forEach((el) => {
      const [k, v] = el.dataset.se.split("=");
      const alvo = el.classList.contains("pc-se-wrap") ? el : el.closest(".pc-campo");
      alvo.hidden = val(k) !== v;
    });
  }
  form.addEventListener("change", () => { sincronizarSN(); condicionais(); });

  // ---------------------------------------------------------------- rascunho (pré-salvo)
  // O que foi preenchido (campos, itens e até os arquivos) fica guardado NESTE navegador
  // (IndexedDB), por usuário: sair da página e voltar recupera tudo. "Salvar solicitação"
  // e "Cancelar" apagam o rascunho. Só cirurgia geral (o Oftalmo usa o formulário do modal).
  const CHAVE_RASCUNHO = "pedido:" + (cfg.usuario || "");
  function bancoRascunho() {
    return new Promise((ok, erro) => {
      if (!window.indexedDB) { erro(new Error("sem IndexedDB")); return; }
      const r = indexedDB.open("sgi_rascunhos", 1);
      r.onupgradeneeded = () => r.result.createObjectStore("rascunho");
      r.onsuccess = () => ok(r.result);
      r.onerror = () => erro(r.error);
    });
  }
  async function rascunhoOp(modoOp, fn) {
    const db = await bancoRascunho();
    return new Promise((ok, erro) => {
      const tx = db.transaction("rascunho", modoOp);
      const req = fn(tx.objectStore("rascunho"));
      tx.oncomplete = () => { db.close(); ok(req && req.result); };
      tx.onerror = () => { db.close(); erro(tx.error); };
    });
  }
  function temConteudo() {
    return !!(val("paciente_id") || semCadastro() || val("convenio") || anexos.length ||
      Object.values(itens).some((l) => l.length) || (!Array.isArray(cfg.medicos_fixos) && val("medico")));
  }
  function guardarRascunho() {
    if (!rascunhoPronto || salvo || area !== "geral") return;
    clearTimeout(timerRascunho);
    timerRascunho = setTimeout(async () => {
      if (!temConteudo() || salvo) return;
      const campos = {}, opcoes = {};
      form.querySelectorAll("[data-k]").forEach((el) => {
        campos[el.dataset.k] = el.type === "checkbox" ? el.checked : el.value;
        if (el.tagName === "SELECT") opcoes[el.dataset.k] = el.innerHTML;
      });
      const r = { quando: Date.now(), area, tipo, modo, atual, campos, opcoes, convDocs,
        pacienteEscolhido: !$("pc_paciente_cartao").hidden,
        itens: JSON.parse(JSON.stringify(itens)),
        anexos: anexos.map((a) => ({ file: a.file, tipo: a.tipo, paginas: a.paginas || null, split: a.split, viaTipo: a.viaTipo })) };
      try { await rascunhoOp("readwrite", (st) => st.put(r, CHAVE_RASCUNHO)); mostrarSelo(r.quando); }
      catch { /* navegador sem armazenamento: segue sem rascunho */ }
    }, 700);
  }
  async function apagarRascunho() {
    clearTimeout(timerRascunho);
    try { await rascunhoOp("readwrite", (st) => st.delete(CHAVE_RASCUNHO)); } catch { /* nada guardado */ }
  }
  const hora = (t) => new Date(t).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
  function mostrarSelo(quando) {
    let s = $("pc_rascunho_selo");
    if (!s) {
      s = document.createElement("span"); s.id = "pc_rascunho_selo"; s.className = "pc-rascunho-selo";
      $("pc_rodape_info")?.after(s);
    }
    s.textContent = "Rascunho guardado às " + hora(quando);
  }
  async function restaurarRascunho() {
    let r = null;
    try { r = await rascunhoOp("readonly", (st) => st.get(CHAVE_RASCUNHO)); } catch { r = null; }
    if (!r || r.area !== "geral" || !(cfg.areas || []).includes("geral")) { rascunhoPronto = true; return; }
    if (area !== "geral") escolherArea("geral");
    if (r.tipo && r.tipo !== tipo && document.querySelector("[data-tipo-sol]")) await escolherTipo(r.tipo);
    if (r.modo && r.modo !== modo) aplicarModo(r.modo);
    form.querySelectorAll("select[data-k]").forEach((el) => { if (r.opcoes && r.opcoes[el.dataset.k]) el.innerHTML = r.opcoes[el.dataset.k]; });
    Object.entries(r.campos || {}).forEach(([k, v]) => pôr(k, v));
    if (r.campos && r.campos.sem_cadastro === "1") modoSemCadastro(true);
    if (r.pacienteEscolhido) { mostrarPaciente(true); cartaoPaciente(); }
    mostrarSubplano();
    Object.keys(itens).forEach((t) => { itens[t] = (r.itens && r.itens[t]) || []; desenhar(t); });
    anexos = (r.anexos || []).filter((a) => a.file);
    // PDF guardado antes de terminar a contagem de páginas: conta de novo (senão ficava "verificando…")
    anexos.forEach((a) => { if (/\.pdf$/i.test(a.file.name) && !(a.paginas > 0)) contarPaginas(a); });
    await carregarDocs(r.convDocs || "");
    sincronizarSN(); condicionais();
    if (modo === "completo" && r.atual) mostrar(Math.min(+r.atual, 5));
    atualizarLado();
    rascunhoPronto = true;
    mostrarSelo(r.quando);
    const aviso = document.createElement("div");
    aviso.className = "pc-rascunho";
    aviso.innerHTML = `<i class="fa-solid fa-clock-rotate-left" aria-hidden="true"></i>
      <span>Recuperamos o preenchimento que você deixou às <b>${hora(r.quando)}</b> de ${new Date(r.quando).toLocaleDateString("pt-BR")}.</span>
      <button type="button" class="btn btn--sm" id="pc_rascunho_descartar">Descartar e começar de novo</button>`;
    document.querySelector(".pc")?.prepend(aviso);
    $("pc_rascunho_descartar").addEventListener("click", async () => {
      if (!confirm("Descartar o que estava preenchido?")) return;
      salvo = true; await apagarRascunho(); location.reload();
    });
  }
  $("pc_cancelar")?.addEventListener("click", async (ev) => {
    ev.preventDefault();
    const destino = ev.currentTarget.href || cfg.voltar || "/solicitacao";
    if (temConteudo() && !confirm("Cancelar a solicitação? O que foi preenchido será descartado.")) return;
    salvo = true; await apagarRascunho();
    location.href = destino;
  });
  form.addEventListener("input", guardarRascunho);
  form.addEventListener("change", guardarRascunho);

  // ---------------------------------------------------------------- início
  sincronizarSN(); condicionais();
  escolherArea(area);
  aplicarModo(modo);
  restaurarRascunho();
})();
