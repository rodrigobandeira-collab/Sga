/* Alerta de lembretes vencidos.

   Roda em qualquer tela: o aviso não pode depender de a pessoa abrir a tela
   certa — é justamente para lembrar de algo que está em outra. Clicar leva ao
   card, já na aba onde ele está (o servidor resolve isso em /lembretes/pendentes,
   pela etapa atual da solicitação).

   O aviso NÃO some sozinho. Antes ele era marcado como "visto" no
   sessionStorage assim que a pessoa fechava ou clicava, e calava até o fim da
   sessão — ou seja, dava para perder o lembrete sem ter feito nada com ele.
   Agora só sai quando o lembrete deixa de estar pendente no servidor, e isso
   acontece por duas ações, ambas no card:

       desligar   -> /lembretes/finalizar sem data  (Concluido = 1)
       reagendar  -> /lembretes/finalizar com data  (DataHora no futuro)

   O X apenas ENCOLHE o aviso para uma etiqueta no canto; clicar nela abre de
   novo. Nada no navegador silencia o lembrete.

   A lista é reconsultada de tempos em tempos, ao voltar para a aba e quando o
   card avisa (window.SGA_LEMBRETES_RECARREGAR), para que desligar/reagendar
   tire o aviso da tela na hora, e para que um lembrete que vence com a tela
   aberta apareça sem precisar navegar. */
(function () {
  if (window.__lembretesAlertaCarregado) return;
  window.__lembretesAlertaCarregado = true;

  const INTERVALO_MS = 60000;   // relê a lista a cada minuto
  const MOSTRAR = 5;            // itens visíveis; o resto vira "+ N outros"

  let caixa = null;             // o elemento na tela, ou null
  let encolhido = false;        // estado do X — vale só nesta página

  function rota(u) { return window.SGA_URL ? window.SGA_URL(u) : u; }

  // Nome de paciente e mensagem vêm do banco e entram em innerHTML: escapar é
  // o que impede um apóstrofo ou um "<" de quebrar (ou injetar) a caixa.
  function esc(texto) {
    const d = document.createElement('div');
    d.textContent = texto == null ? '' : String(texto);
    return d.innerHTML;
  }

  function titulo(n) {
    return n === 1 ? '1 lembrete para agora' : n + ' lembretes para agora';
  }

  function desenhar(lembretes) {
    if (!lembretes.length) {          // desligado ou reagendado: sai da tela
      if (caixa) { caixa.remove(); caixa = null; }
      return;
    }
    if (!caixa) {
      caixa = document.createElement('div');
      caixa.className = 'lem-alerta';
      caixa.setAttribute('role', 'alert');
      document.body.appendChild(caixa);
    }
    caixa.classList.toggle('lem-alerta--min', encolhido);

    if (encolhido) {
      caixa.innerHTML =
        '<button type="button" class="lem-alerta__badge">' +
          '<i class="fa-regular fa-bell"></i> ' + esc(titulo(lembretes.length)) +
        '</button>';
      caixa.querySelector('.lem-alerta__badge').addEventListener('click', function () {
        encolhido = false;
        desenhar(lembretes);
      });
      return;
    }

    let itens = '';
    lembretes.slice(0, MOSTRAR).forEach(function (l) {
      const alvo = rota(l.url || '#');
      itens +=
        '<li><a href="' + esc(alvo) + '">' +
          '<span class="lem-alerta__paciente">' +
            esc(l.PacienteNome || ('Solicitação ' + l.SolicitacaoID)) + '</span>' +
          '<span class="lem-alerta__msg">' + esc(l.Mensagem || 'Lembrete') + '</span>' +
          '<span class="lem-alerta__quando">' + esc(l.Quando || '') + '</span>' +
        '</a></li>';
    });
    if (lembretes.length > MOSTRAR) {
      itens += '<li class="lem-alerta__resto">+ ' +
               (lembretes.length - MOSTRAR) + ' outros</li>';
    }

    caixa.innerHTML =
      '<div class="lem-alerta__topo">' +
        '<strong>' + esc(titulo(lembretes.length)) + '</strong>' +
        '<button type="button" class="lem-alerta__x" ' +
                'aria-label="Encolher" title="Encolher — o lembrete continua ativo">' +
          '&minus;</button>' +
      '</div>' +
      '<ul class="lem-alerta__lista">' + itens + '</ul>' +
      '<div class="lem-alerta__rodape">' +
        'Continua aparecendo até você desligar ou reagendar no card.' +
      '</div>';

    caixa.querySelector('.lem-alerta__x').addEventListener('click', function () {
      encolhido = true;
      desenhar(lembretes);
    });
  }

  function carregar() {
    return fetch(rota('/lembretes/pendentes'), { headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (d && d.success) desenhar(d.lembretes || []);
      })
      .catch(function () { /* sem rede: a tela não deve quebrar por um aviso */ });
  }

  // Ponto de entrada para o card: depois de desligar ou reagendar, o aviso sai
  // na hora em vez de esperar o próximo ciclo (ver static/js/lembretes.js).
  window.SGA_LEMBRETES_RECARREGAR = carregar;

  function iniciar() {
    carregar();
    // Aba em segundo plano não consulta: quem deixa dez abas do SGI abertas
    // fazia dez consultas por minuto à toa. Ao voltar para a aba, relê na hora.
    setInterval(function () { if (!document.hidden) carregar(); }, INTERVALO_MS);
    document.addEventListener('visibilitychange', function () {
      if (!document.hidden) carregar();
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', iniciar);
  } else {
    iniciar();
  }
})();

/* Chegada pelo alerta (?foco=<SolicitacaoID>): o card sobe para o topo, ganha a
   marca de alerta e a tela rola até ele. É o outro lado do clique — sem isto a
   pessoa cairia na aba certa e ainda teria de procurar o card na lista. */
(function () {
  const foco = new URLSearchParams(location.search).get('foco');
  if (!foco) return;

  function destacar() {
    // Cirurgia: data-solicitacao; pedido de exame (fila de exames): data-pedido;
    // tabela densa: a linha com o mesmo número.
    const f = (window.CSS && CSS.escape) ? CSS.escape(foco) : foco;
    const alvo = document.querySelector(
      '.card[data-solicitacao="' + f + '"], .card[data-pedido="' + f + '"], ' +
      '[data-solicitacao="' + f + '"], [data-pedido="' + f + '"], .hs-linha[data-id="' + f + '"]');
    if (!alvo) return false;

    const container = alvo.closest('.cards-container, #cardsContainer, .cards-grid');
    if (container && container.firstElementChild !== alvo) {
      container.insertBefore(alvo, container.firstElementChild);
    }
    alvo.classList.add('lembrete-foco');
    alvo.scrollIntoView({ behavior: 'smooth', block: 'center' });
    // Tirar a marca no primeiro clique: já cumpriu o papel de chamar a atenção.
    alvo.addEventListener('click', function () {
      alvo.classList.remove('lembrete-foco');
    }, { once: true });
    return true;
  }

  function tentar(restantes) {
    if (destacar() || restantes <= 0) return;
    // A lista costuma chegar por JS depois do load; tenta de novo por ~6s.
    setTimeout(function () { tentar(restantes - 1); }, 400);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { tentar(15); });
  } else {
    tentar(15);
  }
})();
