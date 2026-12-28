/* CEP → endereço (ViaCEP), para os formulários do Fluxo Particular: o do
   paciente (link, sem login) e o do operador. O campo de endereço é um só:
   sai "RUA, , BAIRRO, CIDADE - UF" com o cursor onde vai o número.
   Uso: <input data-cep-para="Endereco"> e um <small data-cep-estado> opcional. */
(function () {
  function digitos(v) { return String(v || '').replace(/\D/g, ''); }
  document.querySelectorAll('input[data-cep-para]').forEach(function (cep) {
    var form = cep.form;
    var alvo = form && form.querySelector('[name="' + cep.dataset.cepPara + '"]');
    var estado = form && form.querySelector('[data-cep-estado]');
    // Veio preenchido (o sistema já tinha): só busca de novo se o CEP mudar,
    // para não apagar o número do endereço que já está lá.
    var ultimo = (alvo && alvo.value.trim()) ? digitos(cep.value) : null;
    function dizer(t, erro) {
      if (!estado) { return; }
      estado.textContent = t || '';
      estado.style.color = erro ? '#b91c1c' : '#166534';
    }
    function buscar() {
      var d = digitos(cep.value);
      if (d.length !== 8) { if (d.length > 8) { dizer('CEP deve ter 8 dígitos.', true); } return; }
      if (d === ultimo) { return; }
      ultimo = d;
      dizer('Buscando o endereço…');
      fetch('https://viacep.com.br/ws/' + d + '/json/')
        .then(function (r) { return r.json(); })
        .then(function (j) {
          if (!j || j.erro) { dizer('CEP não encontrado: preencha o endereço.', true); return; }
          var rua = (j.logradouro || '').trim();
          // Rua, bairro e IBGE separados (se o formulário tiver os campos): o
          // cadastro do paciente no MV pede cada um no seu campo.
          [['cep_logradouro', rua], ['cep_bairro', (j.bairro || '').trim()], ['cep_ibge', j.ibge || '']].forEach(function (x) {
            var h = form.querySelector('[name="' + x[0] + '"]');
            if (h) { h.value = x[1]; }
          });
          var resto = [j.bairro, [j.localidade, j.uf].filter(Boolean).join(' - ')].filter(Boolean).join(', ');
          if (alvo) {
            alvo.value = rua ? rua + ', ' + ', ' + resto : resto;
            // data-cep-foco="nao": o formulário do paciente segue para o e-mail,
            // ao lado do CEP; o número ele completa no endereço depois.
            if (cep.dataset.cepFoco !== 'nao') {
              alvo.focus();
              var pos = rua ? rua.length + 2 : 0;   // logo depois de "RUA, ": o número
              try { alvo.setSelectionRange(pos, pos); } catch (e) { /* campo sem seleção */ }
            }
          }
          dizer('Endereço encontrado: informe o número' + (rua ? '' : ' e a rua') + '.');
        })
        .catch(function () { dizer('Não foi possível buscar o CEP: preencha o endereço.', true); });
    }
    cep.addEventListener('input', function () {
      var d = digitos(cep.value).slice(0, 8);
      cep.value = d.length > 5 ? d.slice(0, 5) + '-' + d.slice(5) : d;
      buscar();
    });
    cep.addEventListener('blur', buscar);
  });
})();

/* Máscaras dos formulários do Fluxo Particular: data-mascara="cpf" | "cep" |
   "maiusculas". O servidor guarda só os dígitos (fluxo_particular.validar);
   a máscara é para quem digita, e já formata o que veio preenchido. */
(function () {
  function digitos(v) { return String(v || '').replace(/\D/g, ''); }
  var MASCARAS = {
    cpf: function (v) {
      var d = digitos(v).slice(0, 11);
      return d.replace(/^(\d{3})(\d)/, '$1.$2').replace(/^(\d{3})\.(\d{3})(\d)/, '$1.$2.$3')
              .replace(/\.(\d{3})(\d{1,2})$/, '.$1-$2');
    },
    cep: function (v) {
      var d = digitos(v).slice(0, 8);
      return d.length > 5 ? d.slice(0, 5) + '-' + d.slice(5) : d;
    },
    maiusculas: function (v) { return String(v || '').toUpperCase(); }
  };
  document.querySelectorAll('input[data-mascara]').forEach(function (el) {
    var f = MASCARAS[el.dataset.mascara];
    if (!f) { return; }
    function aplicar() {
      var antes = el.value, novo = f(antes);
      if (novo === antes) { return; }
      var fim = el.selectionStart === antes.length;
      el.value = novo;
      if (fim) { try { el.setSelectionRange(novo.length, novo.length); } catch (e) { /* sem seleção */ } }
    }
    el.addEventListener('input', aplicar);
    aplicar();
  });
})();

