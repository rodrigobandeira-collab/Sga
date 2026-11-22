/* Modal "Ver orçamentos" da Agenda.

   Abre a lista dos orçamentos do atendimento; clicar numa linha abre o PDF.

   "PDF" aqui é a folha de impressão com imprimir=1, que dispara a caixa de
   impressão do navegador — de onde sai o arquivo em "Salvar como PDF". Não há
   gerador de PDF no servidor (nem wkhtmltopdf nem navegador headless), e este
   é o mesmo caminho do botão PDF do formulário de orçamento.

   O clique é delegado no documento porque os cards são refeitos pela busca
   dinâmica e pelo scroll infinito. */
(function () {
  'use strict';

  var fundo = document.getElementById('mo-fundo');
  if (!fundo) return;

  var lista = document.getElementById('mo-lista');
  var sub = document.getElementById('mo-sub');
  var estado = document.getElementById('mo-estado');
  var pedido = 0;

  function rota(u) { return window.SGA_URL ? window.SGA_URL(u) : u; }

  function esc(t) {
    var d = document.createElement('div');
    d.textContent = t == null ? '' : String(t);
    return d.innerHTML;
  }

  function abrir(id, paciente) {
    fundo.hidden = false;
    document.body.classList.add('mo-aberto');
    sub.textContent = paciente || '';
    lista.innerHTML = '';
    estado.hidden = false;
    estado.textContent = 'Carregando…';
    estado.classList.remove('is-erro');

    var meu = ++pedido;
    fetch(rota('/orcamento/agendamento/' + encodeURIComponent(id)),
          { headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (meu !== pedido) return;          // clicou noutro card no meio
        if (!d) { erro('Não foi possível carregar os orçamentos.'); return; }
        desenhar(d.orcamentos || []);
      })
      .catch(function () { if (meu === pedido) erro('Falha de rede.'); });
  }

  function erro(texto) {
    estado.hidden = false;
    estado.textContent = texto;
    estado.classList.add('is-erro');
  }

  function desenhar(itens) {
    if (!itens.length) {
      estado.hidden = false;
      estado.textContent = 'Nenhum orçamento gerado para este atendimento.';
      return;
    }
    estado.hidden = true;

    var validos = itens.filter(function (o) { return !o.cancelado; }).length;
    var html = '';
    itens.forEach(function (o) {
      var credito = '';
      if (o.credito_id) {
        credito = '<span class="chip chip--' + esc(o.credito_tom || 'muted') + '">' +
                  'crédito #' + esc(o.credito_id) + ' ' + esc((o.credito_status || '').toLowerCase()) +
                  (o.credito_valor_fmt ? ' · ' + esc(o.credito_valor_fmt) : '') + '</span>';
      }
      var cancelado = o.cancelado
        ? '<span class="chip chip--muted">cancelado' +
          (o.cancelado_em ? ' em ' + esc(o.cancelado_em) : '') + '</span>'
        : '';

      html +=
        '<li class="mo__item' + (o.cancelado ? ' is-cancelado' : '') + '">' +
          '<button type="button" class="mo__linha" data-pdf="' + esc(o.url_pdf) + '">' +
            '<span class="mo__num">' + esc(o.numero) + '</span>' +
            '<span class="mo__meio">' +
              '<span class="mo__valor">' + esc(o.valor_fmt) + '</span>' +
              '<span class="mo__chips">' + cancelado + credito + '</span>' +
              '<span class="mo__quando">' + esc(o.criado_em) +
                (o.criado_por ? ' · ' + esc(o.criado_por) : '') +
                (o.motivo_cancelamento ? ' · ' + esc(o.motivo_cancelamento) : '') +
              '</span>' +
            '</span>' +
            '<span class="mo__pdf" aria-hidden="true">PDF</span>' +
          '</button>' +
          // Segundo caminho: conferir na tela sem cair na caixa de impressão.
          '<a class="mo__ver" target="_blank" rel="noopener"' +
             ' href="' + esc(rota(o.url_impressao)) + '" title="Abrir sem imprimir">ver</a>' +
          // Editar só vem para quem criou o orçamento (o servidor decide).
          (o.url_editar
            ? '<a class="mo__ver" href="' + esc(rota(o.url_editar)) + '" title="Editar orçamento">editar</a>'
            : '') +
        '</li>';
    });
    lista.innerHTML = html;
    sub.textContent = (sub.textContent ? sub.textContent + ' · ' : '') +
      validos + (validos === 1 ? ' orçamento válido' : ' orçamentos válidos') +
      (itens.length > validos ? ' · ' + (itens.length - validos) + ' cancelado(s)' : '');
  }

  function fechar() {
    fundo.hidden = true;
    document.body.classList.remove('mo-aberto');
    pedido++;                                 // descarta resposta em trânsito
  }

  document.addEventListener('click', function (ev) {
    var botao = ev.target.closest('.js-orcamentos');
    if (botao) {
      ev.preventDefault();
      abrir(botao.getAttribute('data-id'), botao.getAttribute('data-paciente'));
      return;
    }
    var linha = ev.target.closest('.mo__linha');
    if (linha) {
      // Nova aba: a agenda continua aberta atrás, com a posição e o filtro.
      window.open(rota(linha.getAttribute('data-pdf')), '_blank', 'noopener');
      return;
    }
    if (ev.target.closest('#mo-fechar, #mo-fechar-2')) { fechar(); return; }
    // Clique no fundo escuro fecha; dentro da caixa, não.
    if (ev.target === fundo) fechar();
  });

  document.addEventListener('keydown', function (ev) {
    if (ev.key === 'Escape' && !fundo.hidden) fechar();
  });
})();
