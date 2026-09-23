/* Escalas: clicar numa faixa abre os exames que ela aceita, com o tempo de
   máquina de cada um. A lista vem do MV na hora — são 120 faixas na tela, e
   embutir os itens de todas no HTML deixaria a página pesada à toa. */
(function () {
  const modal = document.getElementById('dtlModal');
  if (!modal) return;
  const titulo = document.getElementById('dtl-titulo');
  const sub = document.getElementById('dtl-sub');
  const corpo = document.getElementById('dtl-itens');

  function fechar() { modal.hidden = true; }

  document.addEventListener('click', function (ev) {
    const btn = ev.target.closest('.js-itens');
    if (btn) {
      titulo.textContent = btn.dataset.titulo || 'Exames da escala';
      sub.textContent = 'Carregando…';
      corpo.innerHTML = '';
      modal.hidden = false;
      fetch('/central/escalas/' + btn.dataset.escala + '/itens')
        .then(function (r) { return r.json(); })
        .then(function (d) {
          const itens = (d && d.itens) || [];
          sub.textContent = itens.length + (itens.length === 1 ? ' exame' : ' exames');
          corpo.innerHTML = itens.map(function (i) {
            return '<tr><td>' + (i.COD || '') + '</td><td>' + (i.NOME || '') +
                   '</td><td>' + (i.DURACAO || '—') + '</td></tr>';
          }).join('') || '<tr><td colspan="3">Nenhum exame vinculado a esta escala.</td></tr>';
        })
        .catch(function () { sub.textContent = 'Não foi possível consultar o MV.'; });
      return;
    }
    if (ev.target.closest('#dtl-fechar') || ev.target === modal) fechar();
  });

  document.addEventListener('keydown', function (ev) {
    if (ev.key === 'Escape') fechar();
  });
})();
