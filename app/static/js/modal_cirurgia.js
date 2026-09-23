document.addEventListener("DOMContentLoaded", () => {
    const form = document.getElementById("formCirurgia");
    const btnCancelar = document.getElementById("btnCancelarCirurgia");

    // Cancelar -> volta para página anterior
    btnCancelar.addEventListener("click", () => {
        window.history.back();
    });

    // Salvar
    form.addEventListener("submit", async (e) => {
        e.preventDefault();

        const formData = Object.fromEntries(new FormData(form).entries());

        try {
            const response = await fetch("/registrar_procedimento", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(formData)
            });

            const result = await response.json();

            if (result.success) {
                alert("Cirurgia agendada com sucesso!");
                window.location.href = "/"; // redireciona para a lista de autorizações/agendamentos
            } else {
                alert("Erro: " + result.msg);
            }
        } catch (err) {
            alert("Falha na requisição: " + err.message);
        }
    });
});

document.addEventListener("DOMContentLoaded", () => {

  // ---------- Autocomplete genérico ----------
  function autocomplete(campo, rota) {
    const input = campo;
    const container = campo.parentElement;
    let lista = container.querySelector(".autocomplete-list");
    if (!lista) {
      lista = document.createElement("div");
      lista.className = "autocomplete-list";
      container.appendChild(lista);
    }

    input.addEventListener("input", async () => {
      const termo = input.value.trim();
      lista.innerHTML = "";
      if (termo.length < 2) return;

      const res = await fetch(`${rota}?q=${encodeURIComponent(termo)}`);
      const data = await res.json();

      data.forEach(item => {
        const cod = item.MedicoCod || item.ConvenioCod || item.ProcedimentoID;
        const nome = item.MedicoNome || item.ConvenioNome || item.ProcedimentoNome;
        const div = document.createElement("div");
        div.classList.add("autocomplete-item");
        div.textContent = `${cod} - ${nome}`;
        div.addEventListener("click", () => {
          input.value = `${cod} - ${nome}`;
          lista.innerHTML = "";
        });
        lista.appendChild(div);
      });
    });

    document.addEventListener("click", e => {
      if (!container.contains(e.target)) lista.innerHTML = "";
    });
  }

  // ---------- Inicialização dos autocompletes ----------
  autocomplete(document.getElementById("cirurgiao"), "/buscar_medico");
  autocomplete(document.getElementById("anestesista"), "/buscar_medico");
  autocomplete(document.getElementById("convenio"), "/buscar_convenio_externo");

  // ---------- Autocomplete para cada campo de vincular procedimento ----------
  document.querySelectorAll("[name='procedimentoVinculado']").forEach(campo => {
    autocomplete(campo, "/buscar_procedimento");
  });

  // ---------- Adicionar novo procedimento manualmente ----------
  document.getElementById("btnAddProcedimento").addEventListener("click", () => {
    const container = document.getElementById("procedimentosContainer");
    const div = document.createElement("div");
    div.className = "procedimento-row";
    div.innerHTML = `
      <input type="text" name="procedimentoSolicitado" value="(novo)" readonly>
      <div style="position:relative; flex:1;">
        <input type="text" name="procedimentoVinculado" placeholder="Buscar procedimento...">
        <div class="autocomplete-list"></div>
      </div>
    `;
    container.appendChild(div);
    const novoInput = div.querySelector("[name='procedimentoVinculado']");
    autocomplete(novoInput, "/buscar_procedimento");
  });

});
