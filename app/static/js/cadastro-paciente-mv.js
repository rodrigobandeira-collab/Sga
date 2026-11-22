/* ============================================================================
   Cadastrar paciente no MV — UM formulário, todas as telas.

   Existia duas vezes: embutido na Nova solicitação externa e montado em JS no
   Novo tratamento da quimio. Os dois pediam os mesmos campos ao mesmo endpoint,
   mas só um validava antes de mandar — e quem acrescentasse um campo
   obrigatório no MV teria de lembrar de mexer nos dois. Lembrar-se de dois
   lugares é o tipo de coisa que funciona até o dia em que não funciona.

   Uso:
     abrirCadastroPacienteMV({
       valor: "o que a pessoa digitou",   // CPF (11 dígitos) ou nome
       aoCadastrar: function (paciente) { ... }   // {PacienteID, PacienteNome,
                                                  //  PacienteCPF, PacienteNascimento,
                                                  //  PacienteTelefone}
       aoDuplicado: function (lista) { ... }      // opcional: o CPF já existia
     });

   O cadastro é o do MV (PKG_PACIENTE.PERSISTIRPACIENTE, via
   /cadastrar_paciente_mv). Nada de cadastro paralelo aqui — senão o mesmo
   paciente passaria a existir duas vezes, com códigos diferentes.
   ========================================================================== */
(function () {
  "use strict";

  var soDigitos = function (t) { return (t || "").replace(/\D/g, ""); };

  // ------------------------------------------------------------- máscaras
  function mascaraCPF(v) {
    return soDigitos(v).slice(0, 11)
      .replace(/^(\d{3})(\d)/, "$1.$2")
      .replace(/^(\d{3})\.(\d{3})(\d)/, "$1.$2.$3")
      .replace(/\.(\d{3})(\d)/, ".$1-$2");
  }
  function mascaraData(v) {
    return soDigitos(v).slice(0, 8)
      .replace(/^(\d{2})(\d)/, "$1/$2")
      .replace(/^(\d{2})\/(\d{2})(\d)/, "$1/$2/$3");
  }
  function mascaraCelular(v) {
    var d = soDigitos(v).slice(0, 9);
    // 9 dígitos: 00000-0000 · 8 dígitos: 0000-0000
    if (d.length > 8) { return d.replace(/^(\d{5})(\d{4}).*/, "$1-$2"); }
    return d.replace(/^(\d{4})(\d)/, "$1-$2");
  }
  function mascaraCEP(v) {
    return soDigitos(v).slice(0, 8).replace(/^(\d{5})(\d)/, "$1-$2");
  }
  function ligar(el, fn) {
    if (!el) { return; }
    el.setAttribute("inputmode", "numeric");
    el.addEventListener("input", function () { el.value = fn(el.value); });
  }

  var caixa = null;   // o modal, criado uma vez e reaproveitado
  var campos = {};
  var retorno = {};   // callbacks da chamada atual

  var MARCACAO =
    '<div class="cpm-fundo" data-cpm-fechar></div>' +
    '<form class="cpm-caixa" autocomplete="off">' +
      '<header class="cpm-topo">' +
        '<h3>Cadastrar paciente no MV</h3>' +
        '<button type="button" class="cpm-x" data-cpm-fechar aria-label="Fechar">&times;</button>' +
      '</header>' +
      '<div class="cpm-corpo">' +
        '<label class="cpm-rot" for="cpm_cpf">CPF *</label>' +
        '<input class="cpm-campo" type="text" id="cpm_cpf" placeholder="000.000.000-00">' +

        '<label class="cpm-rot" for="cpm_nome">Nome completo *</label>' +
        '<input class="cpm-campo" type="text" id="cpm_nome" placeholder="Nome e sobrenome">' +

        '<div class="cpm-dois">' +
          '<div><label class="cpm-rot" for="cpm_nasc">Nascimento *</label>' +
            '<input class="cpm-campo" type="text" id="cpm_nasc" placeholder="dd/mm/aaaa" maxlength="10"></div>' +
          '<div><label class="cpm-rot" for="cpm_sexo">Sexo *</label>' +
            '<select class="cpm-campo" id="cpm_sexo">' +
              '<option value="">—</option><option value="M">Masculino</option>' +
              '<option value="F">Feminino</option></select></div>' +
        '</div>' +

        // Mãe, CEP e endereço não são enfeite: o cadastro do MV os EXIGE
        // (mv_cadastro._valida). Pedi-los aqui evita preencher tudo, mandar, e
        // só então descobrir o que faltava.
        '<label class="cpm-rot" for="cpm_mae">Nome da mãe *</label>' +
        '<input class="cpm-campo" type="text" id="cpm_mae" placeholder="Nome completo da mãe">' +

        '<div class="cpm-tel">' +
          '<div><label class="cpm-rot" for="cpm_ddd">DDD *</label>' +
            '<input class="cpm-campo" type="text" id="cpm_ddd" maxlength="2" placeholder="81"></div>' +
          '<div><label class="cpm-rot" for="cpm_cel">Celular *</label>' +
            '<input class="cpm-campo" type="text" id="cpm_cel" maxlength="10" placeholder="99999-9999"></div>' +
        '</div>' +

        // E-mail, sexo e telefone com DDD são exigidos pelo AVISO DE CIRURGIA
        // do MV (FNC_INSERE_AVISO_CIRURGIA). Pedir aqui faz o paciente já
        // nascer pronto para ser agendado — ver mv_aviso_cirurgia._valida.
        '<label class="cpm-rot" for="cpm_email">E-mail *</label>' +
        '<input class="cpm-campo" type="email" id="cpm_email" placeholder="email@exemplo.com">' +

        '<label class="cpm-rot" for="cpm_cep">CEP *</label>' +
        '<div class="cpm-cep">' +
          '<input class="cpm-campo" type="text" id="cpm_cep" maxlength="9" placeholder="00000-000">' +
          '<button type="button" class="cpm-btn" id="cpm_cep_buscar">Buscar CEP</button>' +
        '</div>' +
        '<p class="cpm-dica" id="cpm_cep_estado"></p>' +
        '<input type="hidden" id="cpm_ibge">' +

        '<div class="cpm-end">' +
          '<div><label class="cpm-rot" for="cpm_endereco">Endereço *</label>' +
            '<input class="cpm-campo" type="text" id="cpm_endereco" placeholder="Rua / logradouro"></div>' +
          '<div><label class="cpm-rot" for="cpm_numero">Número</label>' +
            '<input class="cpm-campo" type="text" id="cpm_numero" inputmode="numeric" placeholder="Nº"></div>' +
        '</div>' +

        '<label class="cpm-rot" for="cpm_bairro">Bairro</label>' +
        '<input class="cpm-campo" type="text" id="cpm_bairro" placeholder="Bairro">' +

        '<div class="cpm-dois">' +
          '<div><label class="cpm-rot" for="cpm_cidade">Cidade</label>' +
            '<input class="cpm-campo" type="text" id="cpm_cidade" placeholder="Cidade" readonly></div>' +
          '<div><label class="cpm-rot" for="cpm_uf">UF</label>' +
            '<input class="cpm-campo" type="text" id="cpm_uf" maxlength="2" placeholder="UF" readonly></div>' +
        '</div>' +

        '<p class="cpm-dica" id="cpm_estado"></p>' +
      '</div>' +
      '<footer class="cpm-pe">' +
        '<button type="button" class="cpm-btn" data-cpm-fechar>Cancelar</button>' +
        '<button type="submit" class="cpm-btn cpm-btn--ok" id="cpm_salvar">Salvar paciente</button>' +
      '</footer>' +
    '</form>';

  function montar() {
    caixa = document.createElement("div");
    caixa.id = "cadastroPacienteMV";
    caixa.className = "cpm-modal";
    caixa.hidden = true;
    caixa.innerHTML = MARCACAO;
    document.body.appendChild(caixa);

    ["cpf", "nome", "nasc", "sexo", "mae", "ddd", "cel", "email", "cep", "ibge",
     "endereco", "numero", "bairro", "cidade", "uf", "estado", "cep_estado",
     "salvar"].forEach(function (k) {
      campos[k] = caixa.querySelector("#cpm_" + k);
    });

    ligar(campos.cpf, mascaraCPF);
    ligar(campos.nasc, mascaraData);
    ligar(campos.cel, mascaraCelular);
    ligar(campos.cep, mascaraCEP);
    campos.ddd.setAttribute("inputmode", "numeric");
    campos.ddd.addEventListener("input", function () {
      campos.ddd.value = soDigitos(campos.ddd.value).slice(0, 2);
    });

    caixa.addEventListener("click", function (ev) {
      if (ev.target.closest("[data-cpm-fechar]")) { ev.preventDefault(); fechar(); }
    });
    /* Esc fecha só ESTE modal. Quem está aqui veio de uma solicitação ou de um
       tratamento já preenchido atrás — fechar o de trás por uma tecla seria o
       pior desfecho possível dela.

       Na fase de captura e com stopImmediatePropagation: a tela de baixo tem o
       próprio Esc, também no `document`, e stopPropagation não detém quem
       escuta o MESMO nó. A captura corre antes de toda a fase de borbulha, e
       assim este chega primeiro qualquer que seja a ordem de carga dos
       arquivos. Sem isso, o Esc fechava os dois de uma vez — o cadastro e o
       Novo tratamento por trás dele. */
    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && caixa && !caixa.hidden) {
        ev.stopImmediatePropagation(); fechar();
      }
    }, true);

    caixa.querySelector("#cpm_cep_buscar").addEventListener("click", buscarCep);
    campos.cep.addEventListener("input", buscarCep);
    campos.cep.addEventListener("blur", buscarCep);
    campos.cep.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter") { ev.preventDefault(); buscarCep(); }
    });

    caixa.querySelector("form").addEventListener("submit", function (ev) {
      ev.preventDefault(); salvar();
    });
  }

  function fechar() { if (caixa) { caixa.hidden = true; } }

  function dizer(el, texto, tom) {
    el.textContent = texto || "";
    el.className = "cpm-dica" + (tom ? " is-" + tom : "");
  }

  /* CEP preenche o endereço, inclusive o código IBGE — que o MV usa para a
     cidade e que ninguém saberia digitar. Roda ao completar os 8 dígitos e ao
     sair do campo: quem cola o CEP não precisa dar Tab para ver o efeito. */
  var ultimoCep = null;
  function buscarCep() {
    var cep = soDigitos(campos.cep.value);
    if (cep.length !== 8) {
      if (cep.length) { dizer(campos.cep_estado, "CEP deve ter 8 dígitos.", "erro"); }
      return;
    }
    if (cep === ultimoCep) { return; }
    ultimoCep = cep;
    dizer(campos.cep_estado, "Buscando o endereço…");
    fetch("https://viacep.com.br/ws/" + cep + "/json/")
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (!d || d.erro) {
          dizer(campos.cep_estado, "CEP não encontrado — preencha o endereço à mão.", "erro");
          return;
        }
        campos.endereco.value = (d.logradouro || "").toUpperCase();
        campos.bairro.value = (d.bairro || "").toUpperCase();
        campos.cidade.value = d.localidade || "";
        campos.uf.value = d.uf || "";
        campos.ibge.value = d.ibge || "";
        dizer(campos.cep_estado, [d.localidade, d.uf].filter(Boolean).join(" · "), "ok");
        // O número o ViaCEP não traz, e é o que falta para o endereço servir.
        campos.numero.focus();
      })
      .catch(function () {
        dizer(campos.cep_estado, "Não foi possível consultar o ViaCEP — preencha à mão.", "erro");
      });
  }

  /* Validar aqui não é desconfiança do servidor: o MV recusa o cadastro
     incompleto com uma mensagem dele, longe do campo que falta. Apontar o campo
     é o que diferencia corrigir de adivinhar. */
  function conferir(p) {
    if (soDigitos(p.cpf).length !== 11) { return ["CPF incompleto (11 dígitos).", campos.cpf]; }
    if (p.nome.length < 5 || p.nome.indexOf(" ") < 0) { return ["Informe o nome completo.", campos.nome]; }
    if (soDigitos(p.nascimento).length !== 8) { return ["Data de nascimento incompleta (dd/mm/aaaa).", campos.nasc]; }
    if (!p.sexo) { return ["Informe o sexo.", campos.sexo]; }
    if (p.mae.length < 5 || p.mae.indexOf(" ") < 0) { return ["Informe o nome completo da mãe.", campos.mae]; }
    if (soDigitos(p.ddd).length !== 2 || soDigitos(p.celular).length < 8) {
      return ["Telefone é obrigatório (DDD + número).", campos.ddd];
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(p.email)) {
      return ["Informe um e-mail válido (o aviso de cirurgia do MV exige).", campos.email];
    }
    if (soDigitos(p.cep).length !== 8) { return ["CEP é obrigatório (8 dígitos).", campos.cep]; }
    if (p.endereco.length < 3) { return ["Endereço é obrigatório (busque pelo CEP).", campos.endereco]; }
    return null;
  }

  function salvar() {
    var p = {
      cpf: campos.cpf.value,
      nome: campos.nome.value.trim(),
      nascimento: campos.nasc.value.trim(),
      sexo: campos.sexo.value,
      mae: campos.mae.value.trim(),
      ddd: campos.ddd.value.trim(),
      celular: campos.cel.value.trim(),
      email: campos.email.value.trim(),
      cep: campos.cep.value.trim(),
      endereco: campos.endereco.value.trim(),
      numero: campos.numero.value.trim(),
      bairro: campos.bairro.value.trim(),
      ibge: campos.ibge.value.trim()
    };
    var falta = conferir(p);
    if (falta) { dizer(campos.estado, falta[0], "erro"); falta[1].focus(); return; }

    dizer(campos.estado, "Salvando…");
    campos.salvar.disabled = true;
    fetch("/cadastrar_paciente_mv", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(p)
    })
      .then(function (r) { return r.json(); })
      // O CPF apareceu no meio do caminho: melhor usar o cadastro que existe
      // do que criar um segundo da mesma pessoa.
      .then(function (res) {
        if (res && res.duplicado && (res.pacientes || []).length) {
          fechar();
          if (retorno.aoDuplicado) { retorno.aoDuplicado(res.pacientes); }
          else if (retorno.aoCadastrar) { retorno.aoCadastrar(res.pacientes[0]); }
          return;
        }
        // PacienteID vem no primeiro nível da resposta (não num objeto
        // "paciente"): é o formato de /cadastrar_paciente_mv.
        if (res && res.sucesso && res.gravado && res.PacienteID) {
          fechar();
          if (retorno.aoCadastrar) {
            retorno.aoCadastrar({
              PacienteID: res.PacienteID,
              PacienteNome: p.nome.toUpperCase(),
              PacienteCPF: p.cpf,
              PacienteNascimento: p.nascimento,
              PacienteTelefone: p.ddd && p.celular ? "(" + p.ddd + ") " + p.celular : "",
              PacienteEmail: p.email
            });
          }
          return;
        }
        // Gravação no MV desligada: avisa e NÃO escolhe o paciente — não há
        // código real, e seguir com um inexistente quebraria mais adiante.
        if (res && res.sucesso) {
          dizer(campos.estado, res.mensagem || "A gravação no MV está desligada.", "erro");
          return;
        }
        dizer(campos.estado, (res && (res.erro || res.mensagem)) || "Não foi possível cadastrar.", "erro");
      })
      .catch(function () { dizer(campos.estado, "Falha de comunicação. Tente novamente.", "erro"); })
      .then(function () { campos.salvar.disabled = false; });
  }

  /* O que a pessoa digitou não se perde: 11 dígitos vão para o CPF, o resto
     para o nome. Ela não redigita o que acabou de dizer. */
  window.abrirCadastroPacienteMV = function (opcoes) {
    opcoes = opcoes || {};
    if (!caixa) { montar(); }
    retorno = { aoCadastrar: opcoes.aoCadastrar, aoDuplicado: opcoes.aoDuplicado };

    var valor = opcoes.valor || "";
    var digitos = soDigitos(valor);
    Object.keys(campos).forEach(function (k) {
      if (campos[k] && campos[k].tagName !== "BUTTON" && campos[k].tagName !== "P") {
        campos[k].value = "";
      }
    });
    campos.cpf.value = digitos.length === 11 ? mascaraCPF(digitos) : "";
    campos.nome.value = digitos.length === 11 ? "" : valor.toUpperCase();
    dizer(campos.estado, "");
    dizer(campos.cep_estado, "");
    ultimoCep = null;
    caixa.hidden = false;
    (campos.cpf.value ? campos.nome : campos.cpf).focus();
  };
})();
