/* Configurações › Tempos e alertas: salva sem sair da tela.

   Envia por fetch em vez de deixar o POST recarregar a página porque a tela é
   uma lista longa de etapas: recarregar jogaria a pessoa de volta ao topo logo
   depois de ajustar uma etapa lá embaixo. */
(function () {
  'use strict';

  var form = document.getElementById('form-tempos');
  var estado = document.getElementById('tm-estado');
  if (!form) return;

  function dizer(texto, erro) {
    if (!estado) return;
    estado.textContent = texto;
    estado.classList.toggle('is-erro', !!erro);
    if (!erro) {
      clearTimeout(dizer._t);
      dizer._t = setTimeout(function () { estado.textContent = ''; }, 4000);
    }
  }

  form.addEventListener('submit', function (ev) {
    ev.preventDefault();
    var botoes = form.querySelectorAll('button[type="submit"], [form="form-tempos"]');
    botoes.forEach(function (b) { b.disabled = true; });
    dizer('Salvando…');

    var url = form.getAttribute('action');
    fetch(window.SGA_URL ? window.SGA_URL(url) : url,
          { method: 'POST', body: new FormData(form),
            headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) { return r.json().catch(function () { return null; }); })
      .then(function (d) {
        if (d && d.success) {
          dizer('Salvo.');
          // A etapa ajustada ganha a marca na hora; sem isto só apareceria no
          // próximo carregamento, e dá a impressão de que não gravou.
          form.querySelectorAll('.tm-linha').forEach(function (linha) {
            var campo = linha.querySelector('input');
            linha.classList.toggle('is-ajustada', !!(campo && campo.value.trim()));
          });
        } else {
          dizer((d && d.error) || 'Não foi possível salvar.', true);
        }
      })
      .catch(function () { dizer('Falha de rede ao salvar.', true); })
      .then(function () { botoes.forEach(function (b) { b.disabled = false; }); });
  });

  // O rodapé mostra o equivalente em dias enquanto se digita: 72 não diz nada,
  // "3 dias" diz.
  var retorno = form.querySelector('input[name="retorno"]');
  if (retorno) {
    var nota = retorno.parentElement.querySelector('.tm-campo__nota');
    retorno.addEventListener('input', function () {
      if (!nota) return;
      var h = parseInt(retorno.value, 10);
      nota.textContent = isNaN(h) ? '' : (Math.round(h / 24 * 10) / 10) + ' dia(s)';
    });
  }
})();
