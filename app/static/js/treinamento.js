/* Faixa de treinamento no topo de toda tela.

   Montada em JS, e não no template, porque várias telas do SGI não estendem
   base nenhuma — o mesmo motivo do aviso de lembretes. */
(function () {
  'use strict';
  if (document.getElementById('treino-faixa')) return;

  function montar() {
    document.body.classList.add('tem-treinamento');
    var faixa = document.createElement('div');
    faixa.id = 'treino-faixa';
    faixa.className = 'treino-faixa';
    faixa.setAttribute('role', 'status');
    faixa.innerHTML =
      '<span class="treino-faixa__texto">' +
        '<i class="fa-solid fa-triangle-exclamation" aria-hidden="true"></i>' +
        'MODO TREINAMENTO — nada aqui chega ao hospital' +
      '</span>' +
      '<button type="button" class="treino-faixa__sair">Sair do treinamento</button>';
    document.body.appendChild(faixa);

    faixa.querySelector('.treino-faixa__sair').addEventListener('click', function () {
      var url = '/configuracoes/treinamento';
      fetch(window.SGA_URL ? window.SGA_URL(url) : url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ligar: false })
      }).then(function () { window.location.reload(); })
        .catch(function () { window.location.reload(); });
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', montar);
  } else {
    montar();
  }
})();
