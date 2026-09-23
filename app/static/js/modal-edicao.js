// ============================
// 🔹 Abrir o Modal
// ============================
async function abrirModalEdicao(solicitacaoID) {
  const modal = document.getElementById("modal-edicao");
  const nomeInput = document.getElementById("nome_paciente");
  const convenioBusca = document.getElementById("convenio_busca");
  const convenioCod = document.getElementById("convenio_cod");
  const convenioNome = document.getElementById("convenio_nome");
  const lateralidadeInput = document.getElementById("lateralidade");
  const telefoneInput = document.getElementById("telefone");
  const idInput = document.getElementById("solicitacao_id");
  const btnLimpar = document.getElementById("btn-limpar-convenio");

  // 🔹 Limpa os campos antes de carregar
  nomeInput.value = "";
  convenioBusca.value = "";
  convenioCod.value = "";
  convenioNome.value = "";
  lateralidadeInput.value = "";
  telefoneInput.value = "";
  idInput.value = solicitacaoID;
  btnLimpar.classList.remove("visivel");

  // 🔹 Garante que o select de lateralidade venha com "Selecione"
  lateralidadeInput.selectedIndex = 0;
  lateralidadeInput.value = "";

  // 🔹 Buscar dados do paciente via API
  try {
    const resp = await fetch(`/obter_solicitacao/${solicitacaoID}`);
    const data = await resp.json();

    if (data.sucesso) {
      nomeInput.value = data.PacienteNome || "";

      if (data.ConvenioNome) {
        // Se tem código numérico, exibe completo
        if (data.ConvenioCod && !isNaN(data.ConvenioCod)) {
          convenioBusca.value = `${data.ConvenioCod} - ${data.ConvenioNome}`;
          convenioCod.value = data.ConvenioCod;
        } else {
          convenioBusca.value = data.ConvenioNome;
          convenioCod.value = "";
        }
        convenioNome.value = data.ConvenioNome;
        btnLimpar.classList.add("visivel");
      } else {
        btnLimpar.classList.remove("visivel");
      }

      // 🔹 Preenche lateralidade apenas se existir valor salvo
      if (data.Lateralidade) {
        lateralidadeInput.value = data.Lateralidade;
      }

      telefoneInput.value = data.PacienteTelefone || "";
    } else {
      alert("Não foi possível carregar os dados da solicitação.");
      return;
    }

    modal.style.display = "flex";
  } catch (error) {
    console.error(error);
    alert("Erro ao buscar dados da solicitação.");
  }
}

// ============================
// 🔹 Fechar o Modal
// ============================
function fecharModalEdicao() {
  document.getElementById("modal-edicao").style.display = "none";
}

// Fechar ao clicar fora
window.addEventListener("click", function (event) {
  const modal = document.getElementById("modal-edicao");
  if (event.target === modal) fecharModalEdicao();
});

// ============================
// 🔹 Salvar as alterações
// ============================
document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("form-edicao");
  if (!form) return;

  form.addEventListener("submit", async (e) => {
    e.preventDefault();

    const dados = {
      SolicitacaoID: document.getElementById("solicitacao_id").value,
      ConvenioCod: document.getElementById("convenio_cod").value,
      ConvenioNome: document.getElementById("convenio_nome").value,
      Lateralidade: document.getElementById("lateralidade").value,
      PacienteTelefone: document.getElementById("telefone").value,
    };

    try {
      const resp = await fetch("/editar_solicitacao", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(dados),
      });

      const resultado = await resp.json();

      if (resultado.sucesso) {
        alert("Solicitação atualizada com sucesso!");
        fecharModalEdicao();
        location.reload();
      } else {
        alert("Erro ao salvar: " + (resultado.mensagem || "verifique o servidor."));
      }
    } catch (err) {
      console.error(err);
      alert("Erro de comunicação com o servidor.");
    }
  });

  inicializarBuscaConvenio();
});

// ============================
// 🔹 Busca dinâmica de Convênio + botão ❌
// ============================
function inicializarBuscaConvenio() {
  const inputBusca = document.getElementById("convenio_busca");
  const lista = document.getElementById("lista_convenios");
  const inputCod = document.getElementById("convenio_cod");
  const inputNome = document.getElementById("convenio_nome");
  const btnLimpar = document.getElementById("btn-limpar-convenio");

  let timeoutBusca;

  if (!inputBusca) return;

  // Bloqueia colagem manual
  inputBusca.addEventListener("paste", (e) => e.preventDefault());

  // Mostrar/ocultar botão "❌"
  inputBusca.addEventListener("input", function () {
    if (this.value.trim()) btnLimpar.classList.add("visivel");
    else btnLimpar.classList.remove("visivel");
  });

  // Clique no botão "❌" → limpar campo
  btnLimpar.addEventListener("click", () => {
    inputBusca.value = "";
    inputCod.value = "";
    inputNome.value = "";
    lista.style.display = "none";
    btnLimpar.classList.remove("visivel");
    inputBusca.focus();
  });

  // Busca dinâmica
  inputBusca.addEventListener("input", function () {
    clearTimeout(timeoutBusca);
    const termo = this.value.trim();

    if (!termo) {
      inputCod.value = "";
      inputNome.value = "";
      lista.style.display = "none";
      return;
    }

    timeoutBusca = setTimeout(async () => {
      if (termo.length < 2) {
        lista.style.display = "none";
        return;
      }

      try {
        const resp = await fetch(`/buscar_convenio?q=${encodeURIComponent(termo)}`);
        const convenios = await resp.json();

        lista.innerHTML = "";
        if (convenios.length > 0) {
          convenios.forEach((c) => {
            const li = document.createElement("li");
            li.textContent = `${c.ConvenioCod} - ${c.ConvenioNome}`;
            li.onclick = () => {
              inputBusca.value = `${c.ConvenioCod} - ${c.ConvenioNome}`;
              inputCod.value = c.ConvenioCod;
              inputNome.value = c.ConvenioNome;
              lista.style.display = "none";
              btnLimpar.classList.add("visivel");
            };
            lista.appendChild(li);
          });
          lista.style.display = "block";
        } else {
          lista.style.display = "none";
        }
      } catch (err) {
        console.error("Erro na busca de convênios:", err);
        lista.style.display = "none";
      }
    }, 300);
  });

  // Fecha lista ao clicar fora
  window.addEventListener("click", (e) => {
    if (!e.target.closest(".campo-busca-convenio")) {
      lista.style.display = "none";
    }
  });
}
