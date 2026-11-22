/* Agendar exames no MV — mapa de vagas (templates/exames/_modal_agendar_mapa.html).

   Antes eram dois selects: a data (só os dias em que TODOS cabiam) e o turno.
   Quando não havia dia comum, a lista vinha vazia e a pessoa não via por quê,
   nem quanto faltava. Agora a agenda inteira fica na frente: exame × dia ×
   turno, com as vagas livres, e a linha "Todos os exames" conta quantos cabem
   em cada turno.

   O que continua igual ao modal anterior (agendar-mv-exame.js):
   - as agendas vêm de /exames/agendar_mv/horarios, uma por exame;
   - um BLOCO é um turno de um dia (uma AGENDA_CENTRAL no MV);
   - cada exame recebe uma vaga que nenhum outro exame do pedido pegou na mesma
     agenda — senão o MV agenda o primeiro e recusa o resto com "Horário
     ocupado";
   - o envio é o mesmo POST /exames/agendar_mv, tudo ou nada.

   Texto vindo do servidor entra sempre por textContent. */
(function () {
  'use strict';

  var DIAS_POR_PAGINA = 10;
  var ORDEM_TURNO = ['Manhã', 'Tarde', 'Noite'];
  var SEM = ['dom', 'seg', 'ter', 'qua', 'qui', 'sex', 'sáb'];
  var ctx = null;

  function $(id) { return document.getElementById(id); }
  function el(tag, cls, txt) {
    var e = document.createElement(tag);
    if (cls) { e.className = cls; }
    if (txt != null) { e.textContent = txt; }
    return e;
  }
  function modal() { return $('modalAgendarMapa'); }
  function erro(msg) { var e = $('agm-erro'); e.textContent = msg || ''; e.hidden = !msg; }

  // ------------------------------------------------------------ dados
  function carregar(ex) {
    var url = '/exames/agendar_mv/horarios?tipo=' + encodeURIComponent(ctx.tipo) +
              '&codigo=' + encodeURIComponent(ex.codigo);
    return fetch(url, { headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        ex.item = (d && d.item) || null;
        ex.agendas = (d && d.agendas) || [];
        ex.selAg = ex.agendas.length ? 0 : null;
      })
      .catch(function () { ex.item = null; ex.agendas = []; ex.selAg = null; });
  }
  function agendaDe(ex) { return (ex.selAg != null && ex.agendas[ex.selAg]) ? ex.agendas[ex.selAg] : null; }
  function blocosDe(ex) { var a = agendaDe(ex); return a ? a.datas : []; }
  function blocoDe(ex, iso, turno) {
    var b = blocosDe(ex);
    for (var i = 0; i < b.length; i++) { if (b[i].data === iso && b[i].turno === turno) { return b[i]; } }
    return null;
  }
  function uteis() { return ctx.exames.filter(function (ex) { return ex.item && agendaDe(ex); }); }
  function chave(iso, turno) { return iso + '|' + turno; }

  /* Vagas que os OUTROS exames do pedido já pegaram, por agenda central. */
  function tomadas(menos) {
    var u = {};
    ctx.exames.forEach(function (o) {
      if (o === menos || o.selSlot == null || !o.data) { return; }
      var b = blocoDe(o, o.data, o.turno);
      if (!b) { return; }
      (u[b.agenda_central] || (u[b.agenda_central] = {}))[o.selSlot] = true;
    });
    return u;
  }
  /* Primeira vaga livre do bloco. Hora marcada (não por ordem): só depois da
     última hora já dada a este paciente no mesmo turno, para ele não ficar em
     duas salas no mesmo minuto. */
  function primeiraVaga(bloco, usadas, depoisDe) {
    var t = usadas[bloco.agenda_central] || (usadas[bloco.agenda_central] = {});
    for (var i = 0; i < bloco.horarios.length; i++) {
      if (t[i]) { continue; }
      if (!bloco.por_ordem && depoisDe && !(bloco.horarios[i].hora > depoisDe)) { continue; }
      t[i] = true;
      return i;
    }
    return null;
  }
  function horaDepois(ex, iso, turno) {
    var ultima = null;
    ctx.exames.forEach(function (o) {
      if (o === ex || o.selSlot == null || o.data !== iso || o.turno !== turno) { return; }
      var b = blocoDe(o, iso, turno);
      if (b && !b.por_ordem) { var h = b.horarios[o.selSlot].hora; if (!ultima || h > ultima) { ultima = h; } }
    });
    return ultima;
  }
  /* Vagas livres de um exame num turno, já descontando o que os outros exames
     do pedido pegaram na mesma agenda (OCT e Biometria costumam dividir). */
  function livres(ex, b) {
    if (!b) { return -1; }
    // `livres` é a contagem real do turno no MV; `horarios` vem limitado (40
    // por turno), então contar a lista mostraria 40 num turno de 80.
    var t = tomadas(ex)[b.agenda_central] || {};
    return Math.max(0, (b.livres != null ? b.livres : b.horarios.length) - Object.keys(t).length);
  }
  /* Quantos exames cabem juntos num turno (simula a distribuição). */
  function cabemNoTurno(iso, turno) {
    var usadas = {}, n = 0;
    uteis().forEach(function (ex) {
      var b = blocoDe(ex, iso, turno);
      if (b && primeiraVaga(b, usadas, null) !== null) { n++; }
    });
    return n;
  }

  // ------------------------------------------------------------ escolher
  function marcar(ex, iso, turno) {
    ex.data = null; ex.turno = null; ex.selSlot = null;
    var b = blocoDe(ex, iso, turno);
    if (!b) { return false; }
    var s = primeiraVaga(b, tomadas(ex), horaDepois(ex, iso, turno));
    if (s === null) { return false; }
    ex.data = iso; ex.turno = turno; ex.selSlot = s;
    return true;
  }
  function desmarcar(ex) {
    ex.data = null; ex.turno = null; ex.selSlot = null;
    ctx.modo = 'separado'; ctx.passo = null;
    desenhar();
  }
  function limparTodos() {
    uteis().forEach(function (ex) { ex.data = null; ex.turno = null; ex.selSlot = null; });
    ctx.passo = null;
    desenhar();
  }
  /* Todos no mesmo turno: marca quem couber; os outros ficam sem data. */
  function marcarTodos(iso, turno) {
    uteis().forEach(function (ex) { ex.data = null; ex.turno = null; ex.selSlot = null; });
    var fora = 0;
    uteis().forEach(function (ex) { if (!marcar(ex, iso, turno)) { fora++; } });
    ctx.modo = fora ? 'separado' : 'junto';
    desenhar();
  }
  /* Mesmo dia, usando manhã e tarde: cada exame no primeiro turno que tiver
     vaga (manhã antes). Devolve quantos couberam. */
  function distribuirNoDia(iso, aplicar) {
    var usadas = {}, n = 0, plano = [];
    uteis().forEach(function (ex) {
      for (var j = 0; j < ctx.turnos.length; j++) {
        var b = blocoDe(ex, iso, ctx.turnos[j]);
        var s = b ? primeiraVaga(b, usadas, null) : null;
        if (s !== null) { n++; plano.push([ex, ctx.turnos[j], s]); return; }
      }
    });
    if (aplicar) {
      uteis().forEach(function (ex) { ex.data = null; ex.turno = null; ex.selSlot = null; });
      plano.forEach(function (p) { p[0].data = iso; p[0].turno = p[1]; p[0].selSlot = p[2]; });
    }
    return n;
  }
  /* O que o botão ★ sugere, na ordem que a equipe validou:
     1. dia em que o paciente JÁ VEM e cabe tudo (num turno ou dividindo) —
        entrar numa viagem que já existe vale mais que adiantar o exame;
     2. dia com um turno só para todos (1 vinda, meio período);
     3. dia que só cabe dividindo manhã e tarde (1 vinda, dia inteiro).
     Dentro de cada grupo, o mais cedo. */
  function sugestao() {
    var n = uteis().length;
    function turnoUnico(iso) {
      for (var j = 0; j < ctx.turnos.length; j++) { if (cabemNoTurno(iso, ctx.turnos[j]) === n) { return ctx.turnos[j]; } }
      return null;
    }
    var ja = Object.keys(ctx.jaVem || {}).sort().filter(function (iso) { return ctx.dias.indexOf(iso) >= 0; });
    for (var a = 0; a < ja.length; a++) {
      var t = turnoUnico(ja[a]);
      if (t) { return { iso: ja[a], turno: t, javem: true }; }
      if (distribuirNoDia(ja[a], false) === n) { return { iso: ja[a], turno: null, javem: true }; }
    }
    for (var i = 0; i < ctx.dias.length; i++) { var t2 = turnoUnico(ctx.dias[i]); if (t2) { return { iso: ctx.dias[i], turno: t2 }; } }
    for (var k = 0; k < ctx.dias.length; k++) { if (distribuirNoDia(ctx.dias[k], false) === n) { return { iso: ctx.dias[k], turno: null }; } }
    return null;
  }
  function aplicarSugestao(p) {
    ctx.pagina = Math.floor(ctx.dias.indexOf(p.iso) / DIAS_POR_PAGINA);
    if (p.turno) { marcarTodos(p.iso, p.turno); return; }
    distribuirNoDia(p.iso, true);
    ctx.modo = 'separado';
    desenhar();
  }

  // ------------------------------------------------------------ desenhar
  function rotuloDia(iso) {
    var d = new Date(iso + 'T12:00:00');
    return { sem: SEM[d.getDay()], dia: String(d.getDate()).padStart(2, '0') + '/' + String(d.getMonth() + 1).padStart(2, '0') };
  }
  function nomeTurno(t) { return (t || '').toLowerCase(); }

  function celula(v, marcado, rotulo, onClick) {
    var b = el('button', 'agm-cel');
    b.type = 'button';
    b.setAttribute('aria-label', rotulo); b.title = rotulo;
    if (marcado) { b.classList.add('is-sel'); b.setAttribute('aria-pressed', 'true'); }
    else if (v <= 0) { b.classList.add('is-sem'); b.disabled = true; }
    else if (v <= 5) { b.classList.add('is-poucas'); }
    else { b.classList.add('is-muitas'); }
    b.appendChild(el('span', null, v < 0 ? '—' : String(v)));
    if (onClick && !b.disabled) { b.addEventListener('click', onClick); }
    return b;
  }

  function desenhar() {
    var grade = $('agm-grade'); grade.replaceChildren();
    var u = uteis(), n = u.length;
    var pag = ctx.dias.slice(ctx.pagina * DIAS_POR_PAGINA, (ctx.pagina + 1) * DIAS_POR_PAGINA);
    grade.style.setProperty('--agm-dias', String(Math.max(pag.length, 1)));
    grade.style.setProperty('--agm-turnos', String(ctx.turnos.length));

    // Modo junto com todos no mesmo turno: o resto do mapa fica esmaecido.
    var mesmo = null;
    if (ctx.modo === 'junto' && n && u.every(function (ex) { return ex.data; })) {
      var k = chave(u[0].data, u[0].turno);
      if (u.every(function (ex) { return chave(ex.data, ex.turno) === k; })) { mesmo = k; }
    }
    grade.classList.toggle('is-focado', !!mesmo);

    // Cabeçalho dos dias
    var cab = el('div', 'agm-linha agm-linha--cab');
    cab.appendChild(el('div', 'agm-nome agm-nome--cab', 'Exame · aparelho'));
    pag.forEach(function (iso) {
      var r = rotuloDia(iso), c = el('div', 'agm-dia');
      var ja = ctx.jaVem && ctx.jaVem[iso];
      if (ja) {
        c.classList.add('is-javem');
        c.title = 'O paciente já vem neste dia: ' + ja.itens.map(function (i) { return (i.turno || '') + ' · ' + (i.descricao || i.tipo || ''); }).join('; ');
      }
      c.appendChild(el('span', 'agm-dia__sem', r.sem));
      c.appendChild(el('strong', null, r.dia));
      var tt = el('span', 'agm-dia__turnos');
      ctx.turnos.forEach(function (t) { tt.appendChild(el('span', null, t.charAt(0))); });
      c.appendChild(tt);
      cab.appendChild(c);
    });
    grade.appendChild(cab);

    // Linha "Todos os exames"
    if (n > 1) {
      var tl = el('div', 'agm-linha agm-linha--todos');
      var tn = el('div', 'agm-nome');
      tn.appendChild(el('strong', null, 'Todos os exames'));
      tn.appendChild(el('span', null, 'quantos cabem no turno'));
      tl.appendChild(tn);
      pag.forEach(function (iso) {
        var d = el('div', 'agm-turnos');
        ctx.turnos.forEach(function (t) {
          var cabem = cabemNoTurno(iso, t), r = rotuloDia(iso);
          var b = el('button', 'agm-cel agm-cel--todos');
          b.type = 'button';
          var txt = cabem === n ? '✓' : cabem + '/' + n;
          var aria = r.dia + ' ' + nomeTurno(t) + ': ' + (cabem === n ? 'todos os exames cabem' : cabem + ' de ' + n + ' exames cabem');
          b.setAttribute('aria-label', aria); b.title = aria;
          if (mesmo === chave(iso, t)) { b.classList.add('is-sel'); }
          else if (cabem === n) { b.classList.add('is-todos'); }
          else if (!cabem) { b.classList.add('is-sem'); b.disabled = true; }
          else { b.classList.add('is-parcial'); }
          b.textContent = txt;
          if (!b.disabled) {
            b.addEventListener('click', function () {
              // Clicar de novo no turno escolhido desfaz a escolha de todos.
              if (mesmo === chave(iso, t)) { limparTodos(); return; }
              marcarTodos(iso, t);
            });
          }
          d.appendChild(b);
        });
        tl.appendChild(d);
      });
      grade.appendChild(tl);
    }

    // Uma linha por exame
    ctx.exames.forEach(function (ex) {
      var l = el('div', 'agm-linha');
      var nm = el('div', 'agm-nome');
      nm.appendChild(el('strong', null, ex.nome + (ex.lat ? ' (' + ex.lat + ')' : '')));
      var sub = el('span');
      if (!ex.item) { sub.textContent = 'sem agenda no MV'; sub.className = 'is-erro'; }
      else if (!ex.agendas.length) { sub.textContent = 'sem vagas nos próximos dias'; sub.className = 'is-erro'; }
      else if (ex.agendas.length > 1) {
        // Mais de uma sala para o exame: escolhe aqui (troca refaz a escolha dele).
        var sel = el('select', 'agm-sala'); sel.setAttribute('aria-label', 'Aparelho de ' + ex.nome);
        ex.agendas.forEach(function (a, i) { var o = el('option', null, a.agenda_nome); o.value = i; if (i === ex.selAg) { o.selected = true; } sel.appendChild(o); });
        sel.addEventListener('change', function () { ex.selAg = parseInt(sel.value, 10); ex.data = ex.turno = null; ex.selSlot = null; montarDias(); desenhar(); });
        sub.appendChild(sel);
      } else {
        sub.textContent = agendaDe(ex).agenda_nome.replace(/^[^·]*·\s*/, '') + (ex.data ? '' : ' · falta escolher');
        if (!ex.data) { sub.className = 'is-falta'; }
      }
      nm.appendChild(sub);
      l.appendChild(nm);
      pag.forEach(function (iso) {
        var d = el('div', 'agm-turnos');
        ctx.turnos.forEach(function (t) {
          var b = ex.item ? blocoDe(ex, iso, t) : null;
          var marcado = ex.data === iso && ex.turno === t;
          var v = b ? livres(ex, b) : -1;
          var r = rotuloDia(iso);
          var aria = ex.nome + ', ' + r.dia + ' ' + nomeTurno(t) + ': ' +
            (v < 0 ? 'sem agenda' : v === 0 ? 'lotado' : v + ' vagas livres' + (b && b.total ? ' de ' + b.total : ''));
          var c = celula(v, marcado, aria, function () {
            // Clicar no turno já escolhido tira a seleção deste exame — é o
            // jeito de deixar um exame de fora (ele pede o motivo ao finalizar).
            if (marcado) { desmarcar(ex); return; }
            if (ctx.modo === 'junto') { marcarTodos(iso, t); return; }
            marcar(ex, iso, t); desenhar();
          });
          if (b && b.total && v > 0 && !marcado) {
            var barra = el('i', 'agm-cel__barra'); barra.style.width = Math.round(100 * v / b.total) + '%';
            c.appendChild(barra);
          }
          if (mesmo && !marcado) { c.classList.add('is-apagado'); }
          d.appendChild(c);
        });
        l.appendChild(d);
      });
      grade.appendChild(l);
    });

    // Navegação de dias
    var total = Math.max(1, Math.ceil(ctx.dias.length / DIAS_POR_PAGINA));
    $('agm-ant').disabled = ctx.pagina <= 0;
    $('agm-prox').disabled = ctx.pagina >= total - 1;
    $('agm-periodo').textContent = pag.length ? rotuloDia(pag[0]).dia + ' – ' + rotuloDia(pag[pag.length - 1]).dia : '';

    // Modo
    document.querySelectorAll('[data-agm-modo]').forEach(function (b) {
      b.setAttribute('aria-pressed', b.dataset.agmModo === ctx.modo ? 'true' : 'false');
    });
    $('agm-instrucao').textContent = !n ? 'Nenhum exame deste pedido tem agenda no MV.'
      : mesmo ? 'Todos os exames em ' + rotuloDia(u[0].data).sem + ', ' + rotuloDia(u[0].data).dia + ' · ' + nomeTurno(u[0].turno) + '. Clique em outro ✓ para trocar.'
      : ctx.modo === 'junto' ? 'Clique num turno da linha "Todos os exames" — ✓ = cabem todos.'
      : 'Escolha o turno de cada exame; a linha "Todos" mostra quantos cabem juntos.';

    // Sugestão
    var sg = $('agm-sugestao'), p = n > 1 ? sugestao() : null;
    sg.hidden = !p || !!mesmo;
    if (p) {
      var rp = rotuloDia(p.iso), quando = rp.dia + (p.turno ? ' · ' + nomeTurno(p.turno) : ' · manhã e tarde');
      sg.textContent = (p.javem ? '★ Junto com a vinda do paciente: ' : p.turno ? '★ Primeiro dia com todos: ' : '★ Mesmo dia, dividindo: ') + quando;
      sg.onclick = function () { aplicarSugestao(p); };
    }
    if (ctx.passo === 'motivos') { desenharMotivos(); return; }
    resumo();
  }

  function resumo() {
    var u = uteis(), semAgenda = ctx.exames.filter(function (ex) { return !(ex.item && agendaDe(ex)); });
    var prontos = u.filter(function (ex) { return ex.data && ex.selSlot != null; });
    var faltam = u.filter(function (ex) { return !(ex.data && ex.selSlot != null); });
    var grupos = {}, ordem = [];
    prontos.forEach(function (ex) {
      var k = chave(ex.data, ex.turno);
      if (!grupos[k]) { grupos[k] = []; ordem.push(k); }
      grupos[k].push(ex);
    });
    ordem.sort(function (a, b) {
      var pa = a.split('|'), pb = b.split('|');
      return pa[0] < pb[0] ? -1 : pa[0] > pb[0] ? 1 : ORDEM_TURNO.indexOf(pa[1]) - ORDEM_TURNO.indexOf(pb[1]);
    });
    var vis = $('agm-visitas'); vis.replaceChildren();
    ordem.forEach(function (k) {
      var ex0 = grupos[k][0], b = blocoDe(ex0, ex0.data, ex0.turno), r = rotuloDia(ex0.data);
      var c = el('div', 'agm-visita');
      var topo = el('div', 'agm-visita__topo');
      topo.appendChild(el('strong', null, r.sem + ', ' + r.dia + ' · ' + nomeTurno(ex0.turno)));
      topo.appendChild(el('span', null, b ? b.hr_inicio + '–' + b.hr_fim : ''));
      c.appendChild(topo);
      grupos[k].forEach(function (ex) {
        var bx = blocoDe(ex, ex.data, ex.turno), h = bx.horarios[ex.selSlot];
        var li = el('span', 'agm-visita__ex');
        li.appendChild(el('i', null, '✓'));
        li.appendChild(document.createTextNode(ex.nome + (bx.por_ordem ? '' : ' · ' + h.hora)));
        c.appendChild(li);
      });
      if (ctx.jaVem && ctx.jaVem[ex0.data]) { c.appendChild(el('span', 'agm-visita__javem', 'O paciente já vem neste dia.')); }
      vis.appendChild(c);
    });
    if (faltam.length) {
      var f = el('div', 'agm-falta');
      f.appendChild(el('strong', null, faltam.length + ' exame' + (faltam.length > 1 ? 's' : '') + ' sem data'));
      faltam.forEach(function (ex) { f.appendChild(el('span', null, '• ' + ex.nome)); });
      f.appendChild(el('span', 'agm-falta__dica', 'Clique num turno da linha do exame para escolher.'));
      vis.appendChild(f);
    }
    if (semAgenda.length) {
      var s = el('div', 'agm-falta agm-falta--erro');
      s.appendChild(el('strong', null, 'Não dá para agendar pelo SGA'));
      semAgenda.forEach(function (ex) { s.appendChild(el('span', null, '• ' + ex.nome + (ex.item ? ' — sem vagas' : ' — sem agenda no MV'))); });
      vis.appendChild(s);
    }
    var nv = ordem.length, tit = $('agm-res-titulo'), sub = $('agm-res-sub');
    sub.className = '';
    if (!u.length) { tit.textContent = 'Nada a agendar'; sub.textContent = ''; }
    else if (faltam.length) {
      tit.textContent = prontos.length + ' de ' + u.length + ' exames com data';
      sub.textContent = prontos.length ? 'Faltam ' + faltam.length + ' — o turno escolhido não tem vaga para eles.' : 'Escolha um turno no mapa.';
      sub.className = prontos.length ? 'is-alerta' : '';
    } else if (nv === 1) {
      tit.textContent = u.length > 1 ? 'Tudo num dia só' : 'Exame com data';
      sub.textContent = u.length > 1 ? 'Os ' + u.length + ' exames no mesmo turno.' : ''; sub.className = 'is-ok';
    } else {
      var diasDistintos = {}; prontos.forEach(function (ex) { diasDistintos[ex.data] = true; });
      var nd = Object.keys(diasDistintos).length;
      tit.textContent = nd === 1 ? 'Um dia só, manhã e tarde' : 'O paciente vem ' + nd + ' vezes';
      var novas = Object.keys(diasDistintos).filter(function (iso) { return !(ctx.jaVem && ctx.jaVem[iso]); }).length;
      var p = sugestao();
      sub.textContent = (nd > 1 && novas < nd ? novas + ' viagem(ns) a mais — nos outros dias o paciente já vinha. ' : '') +
        (nd > 1 && p ? 'Dá para juntar tudo em ' + rotuloDia(p.iso).dia + (p.turno ? ' · ' + nomeTurno(p.turno) : '') + '.' : '');
    }
    var pronto = u.length && !faltam.length && !semAgenda.length;
    var fora = faltam.length + semAgenda.length;
    var bt = $('agm-confirmar');
    // Exame sem data não trava mais o resto: ao continuar, pede o motivo dele
    // (fica pendente na fila ou é finalizado).
    bt.disabled = !ctx.exames.length;
    bt.textContent = pronto ? 'Agendar ' + (u.length > 1 ? u.length + ' exames' : 'exame') + (nv > 1 ? ' em ' + nv + ' turnos' : '')
      : fora ? 'Continuar · ' + fora + ' sem data' : 'Agendar no MV';
    if (fora && faltam.length) {
      var dica = el('span', 'agm-falta__dica', 'Ou continue: o exame sem data fica pendente ou é finalizado, com o motivo.');
      var caixa = vis.querySelector('.agm-falta');
      if (caixa) { caixa.appendChild(dica); }
    }
  }

  /* Exames que não vão ser agendados agora: os sem data e os sem agenda no MV. */
  function foraDoAgendamento() {
    return ctx.exames.filter(function (ex) { return !(ex.item && agendaDe(ex) && ex.data && ex.selSlot != null); });
  }

  /* Passo 2: o motivo de cada exame que ficou de fora. */
  function desenharMotivos() {
    var fora = foraDoAgendamento(), prontos = ctx.exames.length - fora.length;
    var vis = $('agm-visitas'); vis.replaceChildren();
    $('agm-res-titulo').textContent = fora.length + ' exame' + (fora.length > 1 ? 's' : '') + ' sem agendamento';
    var sub = $('agm-res-sub'); sub.className = 'is-alerta';
    sub.textContent = 'Diga o que fazer com cada um e o motivo.' + (prontos ? ' Os outros ' + prontos + ' serão agendados.' : '');
    fora.forEach(function (ex) {
      var m = ctx.motivos[ex.id] || (ctx.motivos[ex.id] = { acao: 'pendente', motivo: '' });
      var c = el('fieldset', 'agm-motivo');
      c.appendChild(el('legend', null, ex.nome + (ex.lat ? ' (' + ex.lat + ')' : '')));
      [['pendente', 'Deixar pendente na fila', 'continua para agendar depois'],
       ['finalizar', 'Finalizar', 'fez em outro local ou não vai fazer']].forEach(function (op) {
        var lb = el('label', 'agm-motivo__op');
        var r = el('input'); r.type = 'radio'; r.name = 'agm-acao-' + ex.id; r.value = op[0];
        r.checked = m.acao === op[0];
        r.addEventListener('change', function () { m.acao = op[0]; });
        lb.appendChild(r);
        var tx = el('span'); tx.appendChild(el('strong', null, op[1])); tx.appendChild(el('small', null, ' — ' + op[2]));
        lb.appendChild(tx);
        c.appendChild(lb);
      });
      var ta = el('textarea', 'field agm-motivo__txt');
      ta.rows = 2; ta.maxLength = 300; ta.placeholder = 'Motivo (obrigatório)';
      ta.setAttribute('aria-label', 'Motivo de não agendar ' + ex.nome);
      ta.value = m.motivo;
      ta.addEventListener('input', function () { m.motivo = ta.value; });
      c.appendChild(ta);
      vis.appendChild(c);
    });
    var volta = el('button', 'btn btn--sm agm-motivo__voltar', '‹ Voltar ao mapa');
    volta.type = 'button';
    volta.addEventListener('click', function () { ctx.passo = null; desenhar(); });
    vis.appendChild(volta);
    var bt = $('agm-confirmar');
    bt.disabled = false;
    bt.textContent = prontos ? 'Agendar ' + prontos + ' e registrar ' + fora.length : 'Registrar ' + fora.length + ' sem agendar';
    var p = vis.querySelector('textarea'); if (p) { p.focus(); }
  }

  function montarDias() {
    var dias = {}, turnos = {};
    uteis().forEach(function (ex) { blocosDe(ex).forEach(function (b) { dias[b.data] = true; turnos[b.turno] = true; }); });
    ctx.dias = Object.keys(dias).sort();
    ctx.turnos = Object.keys(turnos).sort(function (a, b) {
      var ia = ORDEM_TURNO.indexOf(a), ib = ORDEM_TURNO.indexOf(b);
      return (ia < 0 ? 9 : ia) - (ib < 0 ? 9 : ib);
    });
    if (!ctx.turnos.length) { ctx.turnos = ['Manhã', 'Tarde']; }
    ctx.pagina = Math.min(ctx.pagina || 0, Math.max(0, Math.ceil(ctx.dias.length / DIAS_POR_PAGINA) - 1));
  }

  function carregarJaVem() {
    ctx.jaVem = {};
    if (!ctx.cdPaciente) { return; }
    var meu = ctx;
    fetch('/exames/agendar_mv/paciente_agenda?cd_paciente=' + encodeURIComponent(ctx.cdPaciente),
          { headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) { return r.ok ? r.json() : {}; })
      .then(function (d) { if (ctx === meu && d && !d.error) { ctx.jaVem = d; if (ctx.dias) { desenhar(); } } })
      .catch(function () { /* informação a mais, não bloqueia */ });
  }

  // ------------------------------------------------------------ abrir / fechar
  function abrir(btn) {
    var exames;
    try { exames = JSON.parse(btn.getAttribute('data-exames') || '[]'); } catch (e) { exames = []; }
    ctx = {
      pedido: btn.dataset.pedido, tipo: btn.dataset.tipo, cdPaciente: btn.dataset.pacienteId,
      modo: 'junto', pagina: 0, dias: null, turnos: ['Manhã', 'Tarde'], jaVem: {},
      passo: null, motivos: {},
      exames: exames.map(function (e) {
        return { id: e.id, codigo: e.codigo, nome: e.nome, lat: e.lat, item: null, agendas: [], selAg: null, data: null, turno: null, selSlot: null };
      })
    };
    ctx.anterior = document.activeElement;
    erro('');
    $('agm-paciente').textContent = btn.dataset.paciente || '—';
    $('agm-pedido').textContent = '· pedido ' + ctx.pedido + ' · ' + ctx.exames.length + ' exame' + (ctx.exames.length !== 1 ? 's' : '');
    var so = parseInt(btn.dataset.soPrescricao || '0', 10), info = $('agm-info');
    info.hidden = !so;
    info.textContent = so ? (so === 1 ? 'Este exame está só na prescrição: ao agendar, o pedido é gerado no MV.'
                                      : so + ' exames estão só na prescrição: ao agendar, os pedidos são gerados no MV.') : '';
    $('agm-grade').replaceChildren(el('p', 'agm-carregando', 'Carregando as agendas do MV…'));
    $('agm-instrucao').textContent = 'Carregando as agendas do MV…';
    $('agm-sugestao').hidden = true;
    $('agm-visitas').replaceChildren();
    $('agm-res-titulo').textContent = '—'; $('agm-res-sub').textContent = '';
    $('agm-confirmar').disabled = true; $('agm-confirmar').textContent = 'Agendar no MV';
    // Um exame só: "mesmo dia para todos" não faz sentido.
    modal().querySelector('.agm__modo').hidden = ctx.exames.length < 2;
    modal().classList.add('is-open');
    modal().setAttribute('aria-hidden', 'false');
    document.body.style.overflow = 'hidden';
    carregarJaVem();
    var meu = ctx;
    Promise.all(ctx.exames.map(carregar)).then(function () {
      if (ctx !== meu) { return; }
      montarDias();
      desenhar();
      var s = $('agm-sugestao'); if (!s.hidden) { s.focus(); }
    });
  }
  function fechar() {
    modal().classList.remove('is-open');
    modal().setAttribute('aria-hidden', 'true');
    document.body.style.overflow = '';
    if (ctx && ctx.anterior && ctx.anterior.focus) { ctx.anterior.focus(); }
    ctx = null;
  }

  // ------------------------------------------------------------ gravar
  function confirmar() {
    if (!ctx) { return; }
    erro('');
    var fora = foraDoAgendamento();
    if (fora.length && ctx.passo !== 'motivos') { ctx.passo = 'motivos'; desenharMotivos(); return; }
    var naoAgendar = [];
    for (var f = 0; f < fora.length; f++) {
      var m = ctx.motivos[fora[f].id] || {};
      if (!(m.motivo || '').trim()) { erro('Informe o motivo de "' + fora[f].nome + '".'); return; }
      naoAgendar.push({ id: fora[f].id, acao: m.acao || 'pendente', motivo: m.motivo.trim() });
    }
    var ag = [];
    var agendar = ctx.exames.filter(function (ex) { return fora.indexOf(ex) < 0; });
    for (var i = 0; i < agendar.length; i++) {
      var ex = agendar[i];
      var b = blocoDe(ex, ex.data, ex.turno);
      if (!b || ex.selSlot == null) { erro('Falta o dia ou o turno de "' + ex.nome + '".'); return; }
      var h = b.horarios[ex.selSlot];
      for (var j = 0; j < ag.length; j++) {
        if (ag[j].agenda_central === b.agenda_central && ag[j].slot_id === h.slot_id) {
          erro('Dois exames ficaram na mesma vaga. Escolha outro turno para "' + ex.nome + '".'); return;
        }
      }
      ag.push({ solicitacao_exame_id: ex.id, codigo: ex.codigo,
                cd_item_agendamento: ex.item.cd_item_agendamento, tp_item: ex.item.tp_item,
                agenda_central: b.agenda_central, slot_id: h.slot_id });
    }
    var bt = $('agm-confirmar');
    bt.disabled = true; bt.textContent = ag.length ? 'Agendando…' : 'Registrando…';

    function postar(url, corpo) {
      return fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'fetch' },
        body: JSON.stringify(corpo)
      }).then(function (r) { return r.json(); });
    }
    function falhou(msg) {
      erro(msg);
      if (ctx.passo === 'motivos') { desenharMotivos(); } else { resumo(); }
    }
    // Primeiro o MV (tudo ou nada dos escolhidos); só depois a anotação dos
    // que ficaram de fora — se o MV recusar, nada é registrado.
    var etapa1 = ag.length
      ? postar('/exames/agendar_mv', { pedido_id: ctx.pedido, tipo_exame: ctx.tipo, cd_paciente: ctx.cdPaciente, agendamentos: ag })
      : Promise.resolve({ ok: true, resultados: [] });
    etapa1.then(function (res) {
      if (!(res && res.ok)) {
        var falhas = (res && res.resultados || []).filter(function (x) { return !x.ok; });
        falhou((res && res.erro) || (falhas.length ? falhas[0].msg : null) || (res && res.error) || 'Não foi possível agendar.');
        return;
      }
      var trocou = (res.resultados || []).filter(function (x) { return x.trocou_vaga; }).length;
      var etapa2 = naoAgendar.length ? postar('/exames/nao_agendar', { itens: naoAgendar }) : Promise.resolve({ ok: true });
      return etapa2.then(function (r2) {
        var pend = naoAgendar.filter(function (x) { return x.acao === 'pendente'; }).length;
        var fin = naoAgendar.length - pend;
        var partes = [];
        if (ag.length) { partes.push(ag.length + ' agendado(s) no MV'); }
        if (pend) { partes.push(pend + ' pendente(s) na fila'); }
        if (fin) { partes.push(fin + ' finalizado(s)'); }
        if (trocou) { partes.push(trocou + ' na vaga seguinte do mesmo turno'); }
        if (!(r2 && r2.ok)) {
          // O agendamento já foi feito no MV; só a anotação falhou.
          if (window.notificar) {
            window.notificar({ tom: 'erro', titulo: ag.length ? 'Agendado, mas o motivo não foi registrado' : 'Motivo não registrado',
              texto: (r2 && r2.error) || 'Registre de novo o que ficou de fora.' });
          }
        } else if (window.notificar) {
          window.notificar({ tom: 'ok', titulo: 'Pedido atualizado', texto: partes.join(' · ') });
        }
        fechar();
        setTimeout(function () { window.location.reload(); }, 400);
      });
    }).catch(function () { falhou('Falha de comunicação. Tente novamente.'); });
  }

  // ------------------------------------------------------------ eventos
  document.addEventListener('click', function (ev) {
    var b = ev.target.closest('.js-agendar-mv');
    if (b) { ev.preventDefault(); abrir(b); return; }
    if (!ctx) { return; }
    if (ev.target.closest('[data-agm-fechar]')) { fechar(); return; }
    var m = ev.target.closest('[data-agm-modo]');
    if (m) { ctx.modo = m.dataset.agmModo; desenhar(); return; }
    if (ev.target.id === 'agm-ant' && ctx.pagina > 0) { ctx.pagina--; desenhar(); return; }
    if (ev.target.id === 'agm-prox') { ctx.pagina++; desenhar(); return; }
    if (ev.target.id === 'agm-confirmar') { confirmar(); }
  });
  document.addEventListener('keydown', function (ev) {
    if (ev.key === 'Escape' && ctx && modal().classList.contains('is-open')) { fechar(); }
  });
})();
