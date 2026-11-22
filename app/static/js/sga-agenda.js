/* Agenda: seleção do atendimento, scroll infinito e atalhos de teclado. */
(function () {
  'use strict';

  var detalhe = document.getElementById('detalhe');

  // #lista e #scroll-sentinel são REFEITOS pela busca dinâmica; guardar o
  // elemento numa variável deixaria os ouvintes presos ao DOM antigo. Daqui
  // em diante eles são sempre relidos.
  function lista() { return document.getElementById('lista'); }
  function sentinela() { return document.getElementById('scroll-sentinel'); }

  /* --- seleção: carrega o painel sem recarregar a página --- */
  document.addEventListener('click', function (ev) {
    if (!detalhe) return;
    if (ev.target.closest('a, button, input, select, textarea')) return;
    var slot = ev.target.closest('.slot');
    if (!slot || !slot.closest('#lista')) return;
    selecionar(slot);
  });

  function selecionar(slot, aposCarregar) {
    var raiz = lista();
    if (!raiz) return;
    var atual = raiz.querySelector('.slot.is-selected');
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

  /* --- scroll infinito (mesmo contrato da Autorização) ---
     Reinicializável: a busca dinâmica troca a sentinela por uma nova, com
     outro data-next-url, e o observador antigo ficaria vigiando um elemento
     que já saiu da página. */
  var obs = null;
  var carregando = false;

  function carregarMais() {
    var sentinel = sentinela();
    var raiz = lista();
    if (!sentinel || !raiz) return;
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
        raiz.insertAdjacentHTML('beforeend', html);
        carregando = false;
        if (!sentinel.getAttribute('data-next-url')) {
          var n = raiz.querySelectorAll('.slot').length;
          sentinel.textContent = 'Fim do dia · ' + n + ' de ' +
                                 sentinel.getAttribute('data-total') + ' atendimentos';
          if (obs) obs.disconnect();
        }
      })
      .catch(function () {
        carregando = false;
        sentinel.innerHTML = '<button class="btn btn--sm" type="button">Tentar de novo</button>';
        sentinel.querySelector('button').addEventListener('click', function () {
          sentinel.innerHTML = 'Carregando…';
          carregarMais();
        });
      });
  }

  function ligarScrollInfinito() {
    if (obs) { obs.disconnect(); obs = null; }
    var sentinel = sentinela();
    if (!sentinel || !lista() || !('IntersectionObserver' in window)) return;
    carregando = false;
    obs = new IntersectionObserver(function (entradas) {
      entradas.forEach(function (e) { if (e.isIntersecting) carregarMais(); });
    }, { rootMargin: '400px 0px' });
    obs.observe(sentinel);
  }

  ligarScrollInfinito();
  window.__agendaReligarScroll = ligarScrollInfinito;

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

/* Busca dinâmica da Agenda: a lista se refaz conforme se digita, e trocar
   orientador, convênio ou aba atualiza na hora — sem Enter, sem recarregar.

   Pede a MESMA URL da tela e troca só os pedaços que mudam. Fazer assim, em
   vez de criar um endpoint novo, mantém filtro, permissão, marcas do usuário e
   paginação decididos num lugar só: o servidor. O formulário NÃO é trocado,
   senão o campo perderia o foco e o cursor a cada tecla.

   O cabeçalho X-Requested-With: fetch é o que faz a rota pular o sincronismo
   com o MV — ele é coisa de abrir a tela, não de filtrar o que já está nela. */
(function () {
  'use strict';

  var form = document.getElementById('agenda-filtros');
  if (!form) return;

  var campo = form.querySelector('input[name="q"]');
  var timer = null;
  var pedido = 0;

  // Trocados a cada busca. O formulário e o painel de detalhe ficam de fora.
  var ALVOS = ['#agenda-timeline', '#agenda-abas', '#agenda-contadores', '#agenda-lateral'];

  function urlAtual(extra) {
    var params = new URLSearchParams();
    new FormData(form).forEach(function (valor, chave) {
      if (String(valor).trim() !== '') params.append(chave, valor);
    });
    if (extra) {
      Object.keys(extra).forEach(function (k) { params.set(k, extra[k]); });
    }
    return form.getAttribute('action') + '?' + params.toString();
  }

  function buscar(url) {
    url = url || urlAtual();
    var meu = ++pedido;
    var alvo = document.getElementById('agenda-timeline');
    if (alvo) alvo.classList.add('is-buscando');

    fetch(url, { headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) { return r.ok ? r.text() : null; })
      .then(function (texto) {
        // Resposta fora de ordem: só a mais recente vale. Sem isto, digitar
        // rápido faz a lista piscar entre resultados antigos.
        if (texto === null || meu !== pedido) return;
        // Sessão expirada volta a tela de login com status 200; trocar o miolo
        // por ela deixaria a agenda com um formulário de senha no meio.
        if (texto.indexOf('agenda-timeline') === -1) return;

        var doc = new DOMParser().parseFromString(texto, 'text/html');
        ALVOS.forEach(function (sel) {
          var velho = document.querySelector(sel);
          var novo = doc.querySelector(sel);
          if (velho && novo) {
            velho.innerHTML = novo.innerHTML;
            velho.className = novo.className;
          }
        });

        // Sentinela nova, observador novo.
        if (typeof window.__agendaReligarScroll === 'function') {
          window.__agendaReligarScroll();
        }
        // Mantém a URL em dia para F5 e para compartilhar o link.
        history.replaceState(null, '', url);
      })
      .catch(function () { /* rede caiu: deixa a lista como está */ })
      .then(function () {
        if (meu === pedido && alvo) alvo.classList.remove('is-buscando');
      });
  }

  if (campo) {
    campo.addEventListener('input', function () {
      clearTimeout(timer);
      // 300ms: quem digita um nome inteiro não dispara uma busca por letra, e
      // é curto o bastante para não parecer travado.
      timer = setTimeout(function () { buscar(); }, 300);
    });
    // Enter não recarrega mais a página: já está tudo em tela.
    campo.addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter') { ev.preventDefault(); clearTimeout(timer); buscar(); }
    });
  }

  // Orientador e convênio atualizam ao escolher, sem passar pelo "Filtrar".
  form.addEventListener('change', function (ev) {
    if (ev.target.name && ev.target.name !== 'q') { clearTimeout(timer); buscar(); }
  });

  form.addEventListener('submit', function (ev) {
    ev.preventDefault();
    clearTimeout(timer);
    buscar();
  });

  // As abas de status são links; viram troca de aba sem recarregar. Delegado
  // no documento porque a barra de abas é um dos pedaços substituídos.
  document.addEventListener('click', function (ev) {
    var aba = ev.target.closest('#agenda-abas a');
    if (!aba) return;
    ev.preventDefault();
    var status = new URL(aba.href, location.href).searchParams.get('status') || 'todos';
    var oculto = form.querySelector('input[name="status"]');
    if (oculto) oculto.value = status;       // mantém a aba nas buscas seguintes
    clearTimeout(timer);
    buscar(urlAtual({ status: status }));
  });
})();
