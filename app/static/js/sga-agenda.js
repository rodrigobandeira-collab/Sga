/* Agenda: seleção do atendimento, scroll infinito e atalhos de teclado. */
(function () {
  'use strict';

  var lista = document.getElementById('lista');
  var detalhe = document.getElementById('detalhe');

  /* --- seleção: carrega o painel sem recarregar a página --- */
  if (lista && detalhe) {
    lista.addEventListener('click', function (ev) {
      if (ev.target.closest('a, button, input, select, textarea')) return;
      var slot = ev.target.closest('.slot');
      if (!slot) return;
      selecionar(slot);
    });
  }

  function selecionar(slot, aposCarregar) {
    var atual = lista.querySelector('.slot.is-selected');
    if (atual) atual.classList.remove('is-selected');
    slot.classList.add('is-selected');

    var url = slot.getAttribute('data-detalhe-url');
    if (!url) return;
    fetch(url, { headers: { 'X-Partial': '1' } })
      .then(function (r) { return r.text(); })
      .then(function (html) {
        detalhe.innerHTML = html;
        if (typeof aposCarregar === 'function') aposCarregar();
      })
      .catch(function () { /* mantém o painel anterior */ });
  }

  /* --- botões do card: contato (foca a tratativa) e anexos (modal) --- */
  document.addEventListener('click', function (ev) {
    var bc = ev.target.closest('.js-contato');
    if (bc) {
      var slot = bc.closest('.slot');
      if (slot) selecionar(slot, function () {
        var ta = detalhe.querySelector('.tratativa textarea');
        if (ta) { ta.scrollIntoView({ block: 'center' }); ta.focus(); }
      });
      return;
    }
    var ba = ev.target.closest('.js-anexos');
    if (ba && typeof window.abrirModalAnexos === 'function') {
      window.abrirModalAnexos(ba.dataset.codigo, ba.dataset.pacienteId, ba.dataset.paciente);
    }
  });

  /* --- scroll infinito (mesmo contrato da Autorização) --- */
  var sentinel = document.getElementById('scroll-sentinel');
  if (sentinel && lista && 'IntersectionObserver' in window) {
    var carregando = false;

    var obs = new IntersectionObserver(function (entradas) {
      entradas.forEach(function (e) {
        if (e.isIntersecting) carregar();
      });
    }, { rootMargin: '400px 0px' });

    obs.observe(sentinel);

    function carregar() {
      var proxima = sentinel.getAttribute('data-next-url');
      if (!proxima || carregando) return;
      carregando = true;

      fetch(proxima, { headers: { 'X-Partial': '1' } })
        .then(function (r) {
          if (!r.ok) throw new Error('falha');
          sentinel.setAttribute('data-next-url', r.headers.get('X-Next-Url') || '');
          return r.text();
        })
        .then(function (html) {
          lista.insertAdjacentHTML('beforeend', html);
          carregando = false;
          if (!sentinel.getAttribute('data-next-url')) {
            var n = lista.querySelectorAll('.slot').length;
            sentinel.textContent = 'Fim do dia · ' + n + ' de ' + sentinel.getAttribute('data-total') + ' atendimentos';
            obs.disconnect();
          }
        })
        .catch(function () {
          carregando = false;
          sentinel.innerHTML = '<button class="btn btn--sm" type="button">Tentar de novo</button>';
          sentinel.querySelector('button').addEventListener('click', function () {
            sentinel.innerHTML = 'Carregando…';
            carregar();
          });
        });
    }
  }

  /* --- atalhos: J/K andam pelos atendimentos --- */
  document.addEventListener('keydown', function (ev) {
    if (ev.target.matches('input, textarea, select')) return;
    if (ev.key !== 'j' && ev.key !== 'k') return;
    var slots = Array.prototype.slice.call(document.querySelectorAll('.slot'));
    if (!slots.length) return;
    var i = slots.findIndex(function (s) { return s.classList.contains('is-selected'); });
    var prox = ev.key === 'j' ? Math.min(i + 1, slots.length - 1) : Math.max(i - 1, 0);
    selecionar(slots[prox === -1 ? 0 : prox]);
  });
})();
