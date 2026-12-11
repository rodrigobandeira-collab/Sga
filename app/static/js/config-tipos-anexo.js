/* Tipos de anexo — criar/editar/ativar. Padrão dos demais configs. */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const avisar = (m) => (window.avisar ? window.avisar(m) : alert(m));

  const modal = $("ta-modal");
  const lista = $("tipos-anexo");
  if (!modal || !lista) return;

  function abrir(dados) {
    $("ta-id").value = dados.id || "";
    $("ta-nome").value = dados.nome || "";
    $("ta-descricao").value = dados.descricao || "";
    $("ta-codigo").value = dados.codigo_integracao || "";
    $("ta-carater").value = dados.carater || "";
    $("ta-obrigatorio").checked = !!dados.obrigatorio;
    $("ta-obrigatorio-geral").checked = !!dados.obrigatorio_geral;
    $("ta-obrigatorio-medico").checked = !!dados.obrigatorio_medico;
    $("ta-gera-pendencia").checked = !!dados.gera_pendencia;
    $("ta-ativo").checked = dados.ativo === undefined ? true : !!dados.ativo;
    $("ta-modal-titulo").textContent = dados.id ? "Editar tipo de anexo" : "Novo tipo de anexo";
    var marcados = (dados.convenios || []).map(String);
    document.querySelectorAll(".ta-conv").forEach(function (ch) {
      ch.checked = marcados.indexOf(String(ch.value)) !== -1;
    });
    var busca = $("ta-conv-busca"); if (busca) busca.value = "";
    if (typeof atualizarContagem === "function") atualizarContagem();
    document.querySelectorAll(".ta-conv-item").forEach(function (it) { it.hidden = false; });
    $("ta-estado").textContent = "";
    modal.hidden = false;
    $("ta-nome").focus();
  }
  const fechar = () => { modal.hidden = true; };

  $("ta-novo").addEventListener("click", () => abrir({}));
  $("ta-cancelar").addEventListener("click", fechar);
  $("ta-cancelar2").addEventListener("click", fechar);
  modal.addEventListener("click", (e) => { if (e.target === modal) fechar(); });

  lista.addEventListener("click", (e) => {
    const btn = e.target.closest(".ta-editar");
    if (!btn) return;
    const linha = btn.closest(".ta-linha");
    try { abrir(JSON.parse(linha.dataset.json)); } catch { abrir({ id: linha.dataset.id }); }
  });

  $("ta-salvar").addEventListener("click", async () => {
    const estado = $("ta-estado");
    const payload = {
      id: $("ta-id").value || null,
      nome: $("ta-nome").value.trim(),
      descricao: $("ta-descricao").value.trim(),
      codigo_integracao: $("ta-codigo").value.trim(),
      carater: $("ta-carater").value.trim(),
      obrigatorio: $("ta-obrigatorio").checked,
      obrigatorio_geral: $("ta-obrigatorio-geral").checked,
      obrigatorio_medico: $("ta-obrigatorio-medico").checked,
      gera_pendencia: $("ta-gera-pendencia").checked,
      ativo: $("ta-ativo").checked,
      convenios: Array.prototype.map.call(
        document.querySelectorAll(".ta-conv:checked"), function (ch) { return ch.value; }),
    };
    if (!payload.nome) { estado.textContent = "Informe o nome."; estado.className = "ext-hint erro"; return; }
    estado.textContent = "Salvando…"; estado.className = "ext-hint";
    try {
      const r = await fetch("/configuracoes/tipos_anexo/salvar", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const j = await r.json();
      if (j.success) { location.reload(); }
      else { estado.textContent = j.error || "Falha ao salvar."; estado.className = "ext-hint erro"; }
    } catch { estado.textContent = "Erro de comunicação."; estado.className = "ext-hint erro"; }
  });

  // liga/desliga Ativo na própria linha
  lista.addEventListener("change", async (e) => {
    const chk = e.target.closest(".ta-ativo");
    if (!chk) return;
    const linha = chk.closest(".ta-linha");
    const id = linha.dataset.id;
    chk.disabled = true;
    try {
      const r = await fetch(`/configuracoes/tipos_anexo/${id}/alternar`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ativo: chk.checked }),
      });
      const j = await r.json();
      if (!j.success) throw new Error();
      linha.classList.toggle("cv-linha--off", !j.ativo);
    } catch { chk.checked = !chk.checked; avisar("Não foi possível alterar."); }
    finally { chk.disabled = false; }
  });

  function atualizarContagem() {
    var el = $("ta-conv-contagem");
    if (!el) return;
    var n = document.querySelectorAll(".ta-conv:checked").length;
    el.textContent = n ? (n + " marcado" + (n > 1 ? "s" : "")) : "";
  }

  // filtro da lista de convênios
  var convBusca = $("ta-conv-busca");
  if (convBusca) {
    convBusca.addEventListener("input", function () {
      var termo = convBusca.value.trim().toLowerCase();
      document.querySelectorAll(".ta-conv-item").forEach(function (it) {
        it.hidden = termo && it.dataset.nome.indexOf(termo) === -1;
      });
    });
  }

  // marcar/desmarcar todos — age só sobre os visíveis (respeita o filtro).
  function marcarVisiveis(valor) {
    document.querySelectorAll(".ta-conv-item").forEach(function (it) {
      if (!it.hidden) { var ch = it.querySelector(".ta-conv"); if (ch) ch.checked = valor; }
    });
    atualizarContagem();
  }
  var bTodos = $("ta-conv-todos"), bNenhum = $("ta-conv-nenhum");
  if (bTodos) bTodos.addEventListener("click", function () { marcarVisiveis(true); });
  if (bNenhum) bNenhum.addEventListener("click", function () { marcarVisiveis(false); });
  var convBox = $("ta-convenios");
  if (convBox) convBox.addEventListener("change", atualizarContagem);
})();