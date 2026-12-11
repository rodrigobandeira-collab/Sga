/* Modal "Agendar exame no MV" na fila de exames (Autorizada e Para Agendar).

   UMA data e UMA hora de início para o pedido inteiro.

   Antes cada exame tinha o próprio par data/hora: num pedido de cinco exames
   eram dez escolhas, e nada impedia marcar o paciente em três dias diferentes
   — que é justamente o que ninguém quer, porque ele volta ao hospital três
   vezes. Agora a lista de datas é a INTERSEÇÃO das agendas: só aparece o dia
   em que TODOS os exames cabem. Escolhida a hora de início, os exames são
   distribuídos em sequência, cada um no primeiro horário livre depois do
   anterior — a sala de cada exame é outra, mas o paciente é um só e não pode
   estar em duas ao mesmo tempo.

   A sala (agenda) continua por exame, porque é o MV que a determina; quando há
   mais de uma opção, trocar a sala refaz as datas possíveis.

   O horário de cada exame fica visível e pode ser ajustado à mão: a
   distribuição automática é um bom palpite, não uma imposição. */
(function () {
  'use strict';

  var ctx = null;   // {pedido, tipo, cdPaciente, exames:[...], data, hora}

  function el(id) { return document.getElementById(id); }
  function modal() { return el('modalAgendarMV'); }
  function wrapDe(ex) { return document.querySelector('.agmv-exame[data-i="' + ex._i + '"]'); }

  function erro(msg) {
    var e = el('agmv-erro');
    if (!e) return;
    if (msg) { e.textContent = msg; e.hidden = false; } else { e.textContent = ''; e.hidden = true; }
  }

  function nota(texto, ruim) {
    var n = el('agmv-geral-nota');
    if (!n) return;
    n.textContent = texto || '';
    n.classList.toggle('is-erro', !!ruim);
  }

  // ------------------------------------------------------------- carregamento
  function carregar(ex) {
    var url = '/exames/agendar_mv/horarios?tipo=' + encodeURIComponent(ctx.tipo) +
      '&codigo=' + encodeURIComponent(ex.codigo);
    return fetch(url, { headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        ex.item = (d && d.item) || null;
        ex.agendas = (d && d.agendas) || [];
        // Uma agenda só é o caso comum: já fica escolhida, e o campo some da
        // frente de quem não tem o que decidir.
        ex.selAg = ex.agendas.length ? 0 : null;
      })
      .catch(function () { ex.item = null; ex.agendas = []; ex.selAg = null; });
  }

  function agendaDe(ex) {
    return (ex.selAg != null && ex.agendas[ex.selAg]) ? ex.agendas[ex.selAg] : null;
  }
  function blocosDe(ex) {
    var a = agendaDe(ex);
    return a ? a.datas : [];
  }

  /* Bloco = um TURNO de um dia (o MV grava uma AGENDA_CENTRAL por turno).
     Não juntar manhã com tarde é o ponto: nas agendas por chegada, o turno é a
     unidade que o paciente entende — "venha de manhã" —, e cada turno tem a
     própria capacidade. */
  function blocoDe(ex, iso, turno) {
    var b = blocosDe(ex);
    for (var i = 0; i < b.length; i++) {
      if (b[i].data === iso && (!turno || b[i].turno === turno)) return b[i];
    }
    return null;
  }
  function turnosDe(ex, iso) {
    return unicos(blocosDe(ex).filter(function (b) { return b.data === iso; })
                              .map(function (b) { return b.turno || ''; }));
  }
  function unicos(lista) {
    var visto = {}, fora = [];
    lista.forEach(function (x) { if (!visto[x]) { visto[x] = true; fora.push(x); } });
    return fora;
  }
  function utilizaveis() {
    return ctx.exames.filter(function (ex) { return ex.item && agendaDe(ex); });
  }
  function interseccao(listas) {
    if (!listas.length) return [];
    var fora = listas[0].slice();
    listas.slice(1).forEach(function (l) {
      var tem = {};
      l.forEach(function (x) { tem[x] = true; });
      fora = fora.filter(function (x) { return tem[x]; });
    });
    return fora;
  }

  // ---------------------------------------------------------------- sala
  function desenharSalas() {
    ctx.exames.forEach(function (ex) {
      var wrap = wrapDe(ex);
      if (!wrap) return;
      var sala = wrap.querySelector('.agmv-exame__sala');
      var obs = wrap.querySelector('.agmv-exame__nota');

      if (!ex.item) {
        sala.innerHTML = '';
        obs.textContent = 'Exame sem agenda no MV (sem item de agendamento).';
        obs.className = 'agmv-exame__nota is-erro';
        return;
      }
      if (!ex.agendas.length) {
        sala.innerHTML = '';
        obs.textContent = 'Sem vagas livres nos próximos dias.';
        obs.className = 'agmv-exame__nota is-erro';
        return;
      }
      obs.textContent = ex.item.ds_item || '';
      obs.className = 'agmv-exame__nota';

      if (ex.agendas.length === 1) {
        sala.innerHTML = '<span class="agmv-sala">' + ex.agendas[0].agenda_nome + '</span>';
        return;
      }
      sala.innerHTML = '<select class="agmv-input agmv-agenda" aria-label="Sala">' +
        ex.agendas.map(function (a, i) {
          return '<option value="' + i + '"' + (i === ex.selAg ? ' selected' : '') + '>' +
                 a.agenda_nome + '</option>';
        }).join('') + '</select>';
      sala.querySelector('select').onchange = function () {
        ex.selAg = parseInt(this.value, 10);
        montarDatas();
      };
    });
  }

  // -------------------------------------------- o que o paciente já tem
  /* Sem isto, quem agenda exame não enxerga a consulta que o paciente já tem e
     manda o paciente vir duas vezes. Por isso os dias em que ele JÁ VEM sobem
     para o topo da lista de datas: encaixar o exame numa vinda que já existe
     poupa a viagem inteira, e é decisão que a pessoa toma em um segundo se a
     informação estiver na frente dela. */
  function carregarAgendaDoPaciente() {
    ctx.jaVem = {};
    var caixa = el('agmv-javem');
    if (caixa) { caixa.hidden = true; caixa.innerHTML = ''; }
    if (!ctx.cdPaciente) { return; }
    var pedido = ctx.cdPaciente;
    fetch('/exames/agendar_mv/paciente_agenda?cd_paciente=' + encodeURIComponent(pedido),
          { headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) { return r.json(); })
      .then(function (dias) {
        // A pessoa pode ter fechado o modal e aberto outro enquanto isso.
        if (!dias || dias.error || ctx.cdPaciente !== pedido) { return; }
        ctx.jaVem = dias;
        desenharAgendaDoPaciente();
        montarDatas();
      })
      .catch(function () { /* silêncio: é informação a mais, não um bloqueio */ });
  }

  function desenharAgendaDoPaciente() {
    var caixa = el('agmv-javem');
    if (!caixa) { return; }
    var isos = Object.keys(ctx.jaVem || {}).sort();
    if (!isos.length) { caixa.hidden = true; caixa.innerHTML = ''; return; }

    var linhas = isos.map(function (iso) {
      var dia = ctx.jaVem[iso];
      var oque = dia.itens.map(function (i) {
        var texto = i.tipo + ' · ' + (i.descricao || '').toLowerCase();
        if (i.prestador) { texto += ' · ' + i.prestador; }
        return texto;
      });
      // Um exame por linha encheria a caixa num pedido de seis; o que importa
      // é o DIA em que ele vem.
      var resumo = oque.length > 2
        ? oque[0] + ' e mais ' + (oque.length - 1)
        : oque.join(' · ');
      return '<li><b>' + dia.data_fmt + '</b> ' + dia.itens[0].turno.toLowerCase() +
             ' — ' + resumo + '</li>';
    });

    caixa.innerHTML = 'Este paciente já vem ao hospital ' +
      (isos.length === 1 ? 'neste dia' : 'nestes ' + isos.length + ' dias') +
      '. Agendar junto poupa uma viagem.<ul>' + linhas.join('') + '</ul>';
    caixa.hidden = false;
  }

  // ---------------------------------------------------------------- datas
  /* O dia serve? E como?

     A interseção por DIA não basta. Um dia podia ter vaga para os seis exames e
     mesmo assim não ter um TURNO que coubesse todos — aí a pessoa escolhia a
     data e só então lia "neste dia não há um turno para todos", voltava, tentava
     a próxima. A procura pelo dia certo era dela, uma data por vez.

     Então a pergunta é respondida antes, para cada dia:

       turno     existe um turno com vaga para todos   -> 1 vinda, meio período
       dividido  cabe no dia, mas só usando os dois    -> 1 vinda, dia inteiro
       nao       não cabe                              -> nem aparece na lista

     'dividido' continua sendo uma vinda só, que é o que importa para quem vem
     de longe — mas exige separar o agendamento, e a lista diz isso em vez de
     deixar a pessoa descobrir. */
  // Manhã antes de tarde. A ordem que vem das agendas é a do banco, e o rótulo
  // saía "Tarde/Manhã", que faz o leitor tropeçar numa lista de horários.
  var ORDEM_TURNO = ['Manhã', 'Tarde', 'Noite'];
  function emOrdem(turnos) {
    return turnos.slice().sort(function (a, b) {
      var ia = ORDEM_TURNO.indexOf(a), ib = ORDEM_TURNO.indexOf(b);
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
    });
  }

  function ajusteDoDia(uteis, iso) {
    var turnos = interseccao(uteis.map(function (ex) { return turnosDe(ex, iso); }));
    if (turnos.length) {
      // Capacidade pelo exame mais apertado: é ele que limita o turno.
      var menor = null;
      turnos.forEach(function (tn) {
        var m = null;
        uteis.forEach(function (ex) {
          var b = blocoDe(ex, iso, tn);
          if (b && (m === null || b.livres < m)) { m = b.livres; }
        });
        if (m !== null && (menor === null || m > menor)) { menor = m; }
      });
      return { tipo: 'turno', turnos: emOrdem(turnos), vagas: menor };
    }
    var cabeNoDia = uteis.every(function (ex) { return turnosDe(ex, iso).length > 0; });
    return { tipo: cabeNoDia ? 'dividido' : 'nao' };
  }

  function montarDatas() {
    var selData = el('agmv-data-geral');
    var uteis = utilizaveis();

    if (!uteis.length) {
      selData.innerHTML = '<option value="">—</option>';
      selData.disabled = true;
      nota('Nenhum exame deste pedido tem agenda no MV.', true);
      montarTurnos();
      return;
    }

    // Interseção: só o dia em que TODOS os exames têm vaga.
    var comuns = interseccao(uteis.map(function (ex) {
      return unicos(blocosDe(ex).map(function (b) { return b.data; }));
    }));

    if (!comuns.length) {
      selData.innerHTML = '<option value="">Nenhuma data serve para todos</option>';
      selData.disabled = true;
      nota('Não há um único dia com vaga para todos os exames. ' +
           'Agende em dois pedidos ou troque a sala de algum exame.', true);
      ctx.data = null;
      montarTurnos();
      return;
    }

    var rotulo = {};
    blocosDe(uteis[0]).forEach(function (b) { rotulo[b.data] = b.data_fmt; });

    // Classifica cada dia ANTES de oferecer, e descarta o que não serve.
    var aptos = [];
    ctx.ajuste = {};
    comuns.forEach(function (iso) {
      var a = ajusteDoDia(uteis, iso);
      if (a.tipo === 'nao') { return; }
      ctx.ajuste[iso] = a;
      aptos.push(iso);
    });

    if (!aptos.length) {
      selData.innerHTML = '<option value="">Nenhuma data serve para todos</option>';
      selData.disabled = true;
      nota('Não há dia com vaga para todos os exames. Separe o agendamento ou ' +
           'troque a sala de algum exame.', true);
      ctx.data = null;
      montarTurnos();
      return;
    }

    // Dia de turno único primeiro: é a vinda mais curta para o paciente. A
    // ordem cronológica é mantida dentro de cada grupo — adiantar o exame
    // continua valendo mais do que encurtar a espera na recepção.
    // Dia em que o paciente JÁ VEM vale mais que dia cedo: o exame entra numa
    // viagem que já existe, em vez de criar outra.
    function jaVemEm(iso) { return !!(ctx.jaVem && ctx.jaVem[iso]); }
    var encaixe = aptos.filter(jaVemEm);
    var resto = aptos.filter(function (i) { return !jaVemEm(i); });
    var inteiros = resto.filter(function (i) { return ctx.ajuste[i].tipo === 'turno'; });
    var divididos = resto.filter(function (i) { return ctx.ajuste[i].tipo === 'dividido'; });

    function opcao(iso) {
      var a = ctx.ajuste[iso];
      var texto = rotulo[iso] || iso;
      if (a.tipo === 'turno') {
        texto += ' · ' + a.turnos.join('/') + ' · ' + a.vagas + ' vaga(s)';
      } else {
        texto += ' · só dividindo manhã e tarde';
      }
      if (jaVemEm(iso)) {
        var dia = ctx.jaVem[iso];
        texto += ' · já vem (' + dia.itens[0].tipo +
                 (dia.itens.length > 1 ? ' e mais ' + (dia.itens.length - 1) : '') + ')';
      }
      return '<option value="' + iso + '">' + texto + '</option>';
    }

    selData.disabled = false;
    selData.innerHTML = '<option value="">Selecione a data</option>'
      + (encaixe.length
         ? '<optgroup label="O paciente já vem neste dia">'
           + encaixe.map(opcao).join('') + '</optgroup>'
         : '')
      + (inteiros.length
         ? '<optgroup label="Numa ida só">' + inteiros.map(opcao).join('') + '</optgroup>'
         : '')
      + (divididos.length
         ? '<optgroup label="No mesmo dia, manhã e tarde">'
           + divididos.map(opcao).join('') + '</optgroup>'
         : '');
    selData.onchange = function () {
      ctx.data = this.value || null;
      ctx.turno = null;
      montarTurnos();
    };
    if (ctx.data && aptos.indexOf(ctx.data) >= 0) { selData.value = ctx.data; }
    else { ctx.data = null; }

    var quantos = uteis.length > 1 ? 'os ' + uteis.length + ' exames' : 'o exame';
    if (encaixe.length) {
      nota(encaixe.length + ' dia(s) em que o paciente já vem e cabem ' + quantos +
           ' — escolher um deles poupa uma viagem.');
      montarTurnos();
      return;
    }
    nota(inteiros.length
         ? inteiros.length + ' dia(s) com um turno para ' + quantos
           + (divididos.length ? ' · mais ' + divididos.length
                                 + ' dividindo manhã e tarde' : '')
         : 'Nenhum dia com um turno só para ' + quantos
           + '. Nos dias abaixo cabe dividindo manhã e tarde — separe o agendamento.');
    montarTurnos();
  }

  // ---------------------------------------------------------------- turnos
  function montarTurnos() {
    var sel = el('agmv-hora-geral');
    var uteis = utilizaveis();
    if (!ctx.data || !uteis.length) {
      sel.innerHTML = '<option value="">Selecione a data</option>';
      sel.disabled = true;
      desenharVagas();
      return;
    }

    var comuns = interseccao(uteis.map(function (ex) { return turnosDe(ex, ctx.data); }));
    if (!comuns.length) {
      sel.innerHTML = '<option value="">Nenhum turno serve para todos</option>';
      sel.disabled = true;
      ctx.turno = null;
      // O seletor de data já avisou que este dia só cabe dividido; aqui diz o
      // que fazer, em vez de repetir que não dá.
      nota('Neste dia os exames não cabem num turno só. Use "Separar agendamento" '
           + 'para pôr parte de manhã e parte à tarde — o paciente ainda vem uma '
           + 'vez só.', true);
      desenharVagas();
      return;
    }

    sel.disabled = false;
    sel.innerHTML = '<option value="">Selecione o turno</option>' +
      comuns.map(function (t) {
        // Capacidade do turno pelo exame mais apertado: é ele que limita.
        var menor = null, faixa = '';
        uteis.forEach(function (ex) {
          var b = blocoDe(ex, ctx.data, t);
          if (!b) return;
          if (menor === null || b.livres < menor) { menor = b.livres; faixa = b.hr_inicio + '–' + b.hr_fim; }
        });
        return '<option value="' + t + '">' + t + ' (' + faixa + ') · ' +
               menor + ' vaga(s)</option>';
      }).join('');
    sel.onchange = function () {
      ctx.turno = this.value || null;
      escolherVagas();
    };
    if (ctx.turno && comuns.indexOf(ctx.turno) >= 0) { sel.value = ctx.turno; }
    else { ctx.turno = null; }
    escolherVagas();
  }

  /* Escolhe a vaga de cada exame no turno selecionado.

     Agenda POR CHEGADA ('C'): pega a próxima vaga livre — a de menor ordem. Não
     há hora a escolher; quem chega primeiro é atendido primeiro, e a posição é
     só o lugar na fila daquele turno.

     Agenda por HORA MARCADA ('M'): mantém a distribuição em sequência, cada
     exame depois do anterior, para o paciente não ficar marcado em duas salas
     no mesmo minuto.

     UMA VAGA POR EXAME. Quando vários exames do pedido caem na MESMA agenda —
     o que é o comum, porque a oftalmologia faz quase tudo no mesmo setor e
     recurso — todos pegavam a vaga de ordem 0, a mesma. O MV agendava o
     primeiro e recusava os outros com "Horário ocupado": num pedido de seis
     exames, um entrava e cinco falhavam. `usadas` guarda o que já foi dado,
     por agenda, para cada exame receber a sua. */
  /* O que os OUTROS exames deste pedido já pegaram, no formato de `usadas`.
     No modo separado cada exame escolhe sozinho, então a conta é feita na hora
     em vez de acumulada numa passada só. */
  function vagasTomadas(menos) {
    var usadas = {};
    ctx.exames.forEach(function (outro) {
      if (outro === menos || outro.selSlot == null) { return; }
      var b = (outro.data && outro.turno) ? blocoDe(outro, outro.data, outro.turno) : null;
      if (!b) { return; }
      var chave = String(b.agenda_central);
      (usadas[chave] || (usadas[chave] = {}))[outro.selSlot] = true;
    });
    return usadas;
  }

  function primeiraVagaLivre(bloco, usadas, depoisDe) {
    var chave = String(bloco.agenda_central);
    var tomadas = usadas[chave] || (usadas[chave] = {});
    for (var i = 0; i < bloco.horarios.length; i++) {
      if (tomadas[i]) { continue; }
      // Hora marcada: só serve vaga depois da anterior, senão o paciente ficaria
      // em duas salas no mesmo minuto.
      if (depoisDe != null && !(bloco.horarios[i].hora > depoisDe)) { continue; }
      tomadas[i] = true;
      return i;
    }
    return null;
  }
  function escolherVagas() {
    var uteis = utilizaveis();
    uteis.forEach(function (ex) { ex.selSlot = null; });

    if (ctx.data && ctx.turno) {
      var cursor = null;
      var faltou = [];
      var usadas = {};
      uteis.forEach(function (ex) {
        ex.data = ctx.data; ex.turno = ctx.turno;
        var b = blocoDe(ex, ctx.data, ctx.turno);
        if (!b || !b.horarios.length) { faltou.push(ex.nome); return; }
        var esc = primeiraVagaLivre(b, usadas, b.por_ordem ? null : cursor);
        if (esc === null) { faltou.push(ex.nome); return; }
        ex.selSlot = esc;
        if (!b.por_ordem) { cursor = b.horarios[esc].hora; }
      });
      if (faltou.length) {
        nota('Sem vaga neste turno para: ' + faltou.join(', ') + '.', true);
      } else if (uteis.length > 1) {
        nota('Os ' + uteis.length + ' exames ficam no mesmo turno, por ordem de chegada.');
      }
    }
    desenharVagas();
  }

  /* Vaga escolhida, por exame.

     Modo junto: só mostra o que a escolha de cima produziu.
     Modo separado: cada exame ganha os próprios campos de dia e turno — é a
     mesma tela, com a decisão descida um nível. */
  function desenharVagas() {
    ctx.exames.forEach(function (ex) {
      var wrap = wrapDe(ex);
      if (!wrap) return;
      var caixa = wrap.querySelector('.agmv-exame__hora');
      if (!caixa) return;

      if (!ex.item || !agendaDe(ex)) {
        caixa.innerHTML = '<span class="agmv-hora-vazia">—</span>';
        return;
      }
      if (ctx.separado) { camposDoExame(ex, caixa); return; }

      var b = (ctx.data && ctx.turno) ? blocoDe(ex, ctx.data, ctx.turno) : null;
      if (!b || ex.selSlot == null) {
        caixa.innerHTML = '<span class="agmv-hora-vazia">—</span>';
        return;
      }
      caixa.innerHTML = resumoVaga(ex, b);
      ligarHora(ex, b, caixa);
    });
  }

  function resumoVaga(ex, b) {
    var h = b.horarios[ex.selSlot];
    if (b.por_ordem) {
      return '<span class="agmv-vaga">' + b.turno +
        '<span class="agmv-vaga__pos">posição ' + h.ordem + ' de ' + b.total + '</span></span>';
    }
    return '<select class="agmv-input agmv-hora" aria-label="Horário de ' + ex.nome + '">' +
      b.horarios.map(function (h2, i) {
        return '<option value="' + i + '"' + (i === ex.selSlot ? ' selected' : '') + '>' + h2.hora + '</option>';
      }).join('') + '</select>';
  }

  function ligarHora(ex, b, caixa) {
    var sel = caixa.querySelector('.agmv-hora');
    if (sel) {
      sel.onchange = function () {
        ex.selSlot = this.value === '' ? null : parseInt(this.value, 10);
      };
    }
  }

  /* Dia + turno do exame, no modo separado. */
  function camposDoExame(ex, caixa) {
    var dias = unicos(blocosDe(ex).map(function (b) { return b.data; }));
    var rotulo = {};
    blocosDe(ex).forEach(function (b) { rotulo[b.data] = b.data_fmt; });

    var html = '<select class="agmv-input agmv-ex-data" aria-label="Data de ' + ex.nome + '">' +
      '<option value="">Data…</option>' +
      dias.map(function (iso) {
        return '<option value="' + iso + '"' + (iso === ex.data ? ' selected' : '') + '>' +
               (rotulo[iso] || iso) + '</option>';
      }).join('') + '</select>';

    var turnos = ex.data ? turnosDe(ex, ex.data) : [];
    html += '<select class="agmv-input agmv-ex-turno" aria-label="Turno de ' + ex.nome + '"' +
      (ex.data ? '' : ' disabled') + '>' +
      '<option value="">Turno…</option>' +
      turnos.map(function (t) {
        var b = blocoDe(ex, ex.data, t);
        return '<option value="' + t + '"' + (t === ex.turno ? ' selected' : '') + '>' +
               t + ' · ' + (b ? b.livres : 0) + ' vaga(s)</option>';
      }).join('') + '</select>';

    var b2 = (ex.data && ex.turno) ? blocoDe(ex, ex.data, ex.turno) : null;
    if (b2 && ex.selSlot != null) { html += resumoVaga(ex, b2); }

    caixa.innerHTML = '<div class="agmv-ex-campos">' + html + '</div>';

    caixa.querySelector('.agmv-ex-data').onchange = function () {
      ex.data = this.value || null;
      ex.turno = null; ex.selSlot = null;
      desenharVagas();
      resumoSeparado();
    };
    var selT = caixa.querySelector('.agmv-ex-turno');
    if (selT) {
      selT.onchange = function () {
        ex.turno = this.value || null;
        ex.selSlot = null;
        var b = (ex.data && ex.turno) ? blocoDe(ex, ex.data, ex.turno) : null;
        // Por chegada: a próxima da fila. Hora marcada: a primeira do turno,
        // que a pessoa ajusta no campo ao lado se quiser. Em qualquer caso, uma
        // vaga que nenhum outro exame deste pedido já tenha pegado na mesma
        // agenda — é o mesmo cuidado do modo junto.
        if (b && b.horarios.length) { ex.selSlot = primeiraVagaLivre(b, vagasTomadas(ex), null); }
        desenharVagas();
        resumoSeparado();
      };
    }
    ligarHora(ex, b2, caixa);
  }

  function resumoSeparado() {
    var uteis = utilizaveis();
    var prontos = uteis.filter(function (ex) { return ex.data && ex.turno && ex.selSlot != null; });
    var dias = unicos(prontos.map(function (ex) { return ex.data; }));
    if (!prontos.length) { nota('Escolha o dia e o turno de cada exame.'); return; }
    if (prontos.length < uteis.length) {
      nota('Faltam ' + (uteis.length - prontos.length) + ' exame(s) sem dia ou turno.');
      return;
    }
    nota(dias.length === 1
      ? 'Todos no mesmo dia, mesmo separados.'
      : 'Os exames ficam em ' + dias.length + ' dias diferentes — o paciente virá ' +
        dias.length + ' vezes.');
  }

  /* Alterna junto ⇄ separado. */
  function aplicarModo() {
    var campos = el('agmv-geral-campos');
    var titulo = el('agmv-geral-titulo');
    var botao = el('agmv-separar');
    var lista = el('agmv-exames');

    campos.hidden = ctx.separado;
    lista.classList.toggle('is-separado', ctx.separado);
    titulo.textContent = ctx.separado
      ? 'Cada exame em seu dia e turno'
      : 'Mesmo dia para todos os exames';
    botao.textContent = ctx.separado ? 'Juntar no mesmo dia' : 'Separar agendamento';

    if (ctx.separado) {
      // Leva o que já estava escolhido para cada exame, em vez de zerar.
      utilizaveis().forEach(function (ex) {
        if (!ex.data && ctx.data) { ex.data = ctx.data; ex.turno = ctx.turno; }
      });
      desenharVagas();
      resumoSeparado();
    } else {
      utilizaveis().forEach(function (ex) { ex.selSlot = null; });
      montarDatas();
    }
  }

  // ---------------------------------------------------------------- abrir
  window.abrirModalAgendarMV = function (btn) {
    erro('');
    var exames;
    try { exames = JSON.parse(btn.getAttribute('data-exames') || '[]'); } catch (e) { exames = []; }
    ctx = {
      pedido: btn.dataset.pedido, tipo: btn.dataset.tipo, cdPaciente: btn.dataset.pacienteId,
      data: null, turno: null, separado: false,
      exames: exames.map(function (e, i) {
        return { _i: i, id: e.id, codigo: e.codigo, nome: e.nome, lat: e.lat,
                 item: null, agendas: [], selAg: null,
                 // No modo separado cada exame tem o próprio dia e turno.
                 data: null, turno: null, selSlot: null };
      })
    };
    el('agmv-paciente').textContent = btn.dataset.paciente || '—';
    el('agmv-pedido').textContent = '· pedido ' + ctx.pedido;

    // Pedido que hoje só existe na prescrição do PEP: ao agendar, o SGI também
    // gera o pedido no MV e o amarra ao item prescrito. Quem opera precisa
    // saber disso — é o passo que faz o exame existir para o setor.
    carregarAgendaDoPaciente();

    var so = parseInt(btn.dataset.soPrescricao || '0', 10);
    var info = el('agmv-info');
    if (info) {
      info.hidden = !so;
      info.textContent = so
        ? (so === 1 ? 'Este exame está só na prescrição: ao agendar, o pedido é gerado no MV.'
                    : so + ' exames estão só na prescrição: ao agendar, os pedidos são gerados no MV.')
        : '';
    }
    el('agmv-geral').hidden = false;
    // Separar só faz sentido com mais de um exame.
    el('agmv-separar').hidden = ctx.exames.length < 2;
    el('agmv-geral-campos').hidden = false;
    el('agmv-exames').classList.remove('is-separado');
    el('agmv-geral-titulo').textContent = 'Mesmo dia para todos os exames';
    el('agmv-separar').textContent = 'Separar agendamento';
    el('agmv-data-geral').innerHTML = '<option>Carregando agendas…</option>';
    el('agmv-data-geral').disabled = true;
    nota('');

    el('agmv-exames').innerHTML = ctx.exames.map(function (ex) {
      return '<div class="agmv-exame" data-i="' + ex._i + '">' +
        '<div class="agmv-exame__linha">' +
          '<div class="agmv-exame__nome"></div>' +
          '<div class="agmv-exame__sala"></div>' +
          '<div class="agmv-exame__hora"><span class="agmv-hora-vazia">—</span></div>' +
        '</div>' +
        '<div class="agmv-exame__nota">Carregando…</div></div>';
    }).join('');
    ctx.exames.forEach(function (ex) {
      var w = wrapDe(ex) && wrapDe(ex).querySelector('.agmv-exame__nome');
      if (w) w.textContent = ex.nome + (ex.lat ? ' (' + ex.lat + ')' : '');
    });

    modal().classList.add('is-open');
    modal().setAttribute('aria-hidden', 'false');

    // Só dá para cruzar as agendas depois que TODAS chegarem.
    Promise.all(ctx.exames.map(carregar)).then(function () {
      if (!ctx) return;              // fechou o modal enquanto carregava
      desenharSalas();
      montarDatas();
    });
  };

  window.fecharModalAgendarMV = function () {
    modal().classList.remove('is-open');
    modal().setAttribute('aria-hidden', 'true');
    ctx = null;
  };

  // ---------------------------------------------------------------- gravar
  window.confirmarAgendarMV = function () {
    if (!ctx) return;
    erro('');
    if (!ctx.separado) {
      if (!ctx.data) { erro('Escolha a data.'); return; }
      if (!ctx.turno) { erro('Escolha o turno.'); return; }
    }

    var agendamentos = [];
    for (var i = 0; i < ctx.exames.length; i++) {
      var ex = ctx.exames[i];
      if (!ex.item || !agendaDe(ex)) {
        erro('O exame "' + ex.nome + '" não tem agenda no MV e não pode ser agendado.');
        return;
      }
      var dia = blocoDe(ex, ex.data, ex.turno);
      if (!dia || ex.selSlot == null) {
        erro('Falta o dia ou o turno de "' + ex.nome + '".');
        return;
      }
      var h = dia.horarios[ex.selSlot];
      // Última barreira: dois exames na mesma vaga fariam o MV agendar o
      // primeiro e recusar o segundo com "Horário ocupado", deixando o pedido
      // meio agendado. É melhor não enviar e dizer o que ajustar.
      for (var j = 0; j < agendamentos.length; j++) {
        if (agendamentos[j].agenda_central === dia.agenda_central
            && agendamentos[j].slot_id === h.slot_id) {
          erro('Dois exames ficaram na mesma vaga. Ajuste o horário de "'
               + ex.nome + '" ou separe o agendamento.');
          return;
        }
      }
      agendamentos.push({
        solicitacao_exame_id: ex.id, codigo: ex.codigo,
        cd_item_agendamento: ex.item.cd_item_agendamento, tp_item: ex.item.tp_item,
        // A agenda é a do BLOCO (dia + turno): manhã e tarde são duas
        // AGENDA_CENTRAL diferentes, e o slot pertence à sua.
        agenda_central: dia.agenda_central, slot_id: h.slot_id
      });
    }

    var btn = el('agmv-confirmar');
    btn.disabled = true; btn.textContent = 'Agendando…';
    fetch('/exames/agendar_mv', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'fetch' },
      body: JSON.stringify({ pedido_id: ctx.pedido, tipo_exame: ctx.tipo, cd_paciente: ctx.cdPaciente, agendamentos: agendamentos })
    })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        if (res && res.ok) {
          if (typeof showToast === 'function') showToast('Exame(s) agendado(s) no MV.', 'success');
          fecharModalAgendarMV();
          setTimeout(function () { window.location.reload(); }, 400);
        } else {
          // O pedido é tudo ou nada, então o que interessa é o motivo ÚNICO da
          // recusa — não uma linha por exame. Antes saía a mesma frase repetida
          // seis vezes separada por ' · ', e quem lia não descobria qual exame
          // barrou o pedido.
          var falhas = (res && res.resultados || []).filter(function (x) { return !x.ok; });
          erro((res && res.erro)
               || (falhas.length ? falhas[0].msg : null)
               || (res && res.error)
               || 'Não foi possível agendar.');
          btn.disabled = false; btn.textContent = 'Agendar no MV';
        }
      })
      .catch(function () {
        erro('Falha de comunicação. Tente novamente.');
        btn.disabled = false; btn.textContent = 'Agendar no MV';
      });
  };

  document.addEventListener('click', function (ev) {
    if (ev.target.id === 'agmv-separar' && ctx) {
      ctx.separado = !ctx.separado;
      aplicarModo();
      return;
    }
    var b = ev.target.closest('.js-agendar-mv');
    if (!b) return;
    ev.preventDefault();
    abrirModalAgendarMV(b);
  });
  document.addEventListener('keydown', function (ev) {
    if (ev.key === 'Escape' && modal() && modal().classList.contains('is-open')) fecharModalAgendarMV();
  });
})();
