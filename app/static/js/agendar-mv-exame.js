/* Modal "Agendar exame no MV" na fila de exames (Liberada e Para Agendar).
   Para cada exame do pedido carrega as agendas com horários livres do MV
   (/exames/agendar_mv/horarios) e deixa escolher AGENDA (setor/recurso) → DATA →
   HORÁRIO; ao confirmar agenda cada um via /exames/agendar_mv (API oficial,
   gated) gravando o médico solicitante do pedido. */
(function () {
  'use strict';

  var ctx = null;   // {pedido, tipo, cdPaciente, exames:[{_i,id,codigo,nome,lat, item, agendas, selAg, selData, selSlot}]}

  function el(id) { return document.getElementById(id); }
  function modal() { return el('modalAgendarMV'); }

  function erro(msg) {
    var e = el('agmv-erro');
    if (!e) return;
    if (msg) { e.textContent = msg; e.hidden = false; } else { e.textContent = ''; e.hidden = true; }
  }

  function wrapDe(ex) { return document.querySelector('.agmv-exame[data-i="' + ex._i + '"]'); }

  function preencher(ex) {
    var wrap = wrapDe(ex);
    if (!wrap) return;
    var selAg = wrap.querySelector('.agmv-agenda');
    var selData = wrap.querySelector('.agmv-data');
    var selHora = wrap.querySelector('.agmv-hora');
    var nota = wrap.querySelector('.agmv-exame__nota');

    function limpa(sel, txt) { sel.innerHTML = '<option value="">' + txt + '</option>'; sel.disabled = true; }

    if (!ex.item) {
      nota.textContent = 'Exame sem agenda no MV (sem item de agendamento).';
      nota.className = 'agmv-exame__nota is-erro';
      limpa(selAg, '—'); limpa(selData, '—'); limpa(selHora, '—');
      return;
    }
    if (!ex.agendas.length) {
      nota.textContent = 'Sem horários livres nos próximos dias.';
      nota.className = 'agmv-exame__nota is-erro';
      limpa(selAg, '—'); limpa(selData, '—'); limpa(selHora, '—');
      return;
    }
    nota.textContent = ex.item.ds_item || '';
    nota.className = 'agmv-exame__nota';

    // Agenda (setor/recurso)
    selAg.disabled = false;
    selAg.innerHTML = (ex.agendas.length > 1 ? '<option value="">Selecione a agenda</option>' : '') +
      ex.agendas.map(function (a, i) { return '<option value="' + i + '">' + a.agenda_nome + '</option>'; }).join('');
    limpa(selData, 'Selecione a agenda primeiro');
    limpa(selHora, 'Selecione a data primeiro');
    ex.selAg = null; ex.selData = null; ex.selSlot = null;

    function carregaDatas() {
      ex.selData = null; ex.selSlot = null;
      if (ex.selAg == null) { limpa(selData, 'Selecione a agenda primeiro'); limpa(selHora, '—'); return; }
      var datas = ex.agendas[ex.selAg].datas;
      selData.disabled = false;
      selData.innerHTML = '<option value="">Selecione a data</option>' +
        datas.map(function (d, i) { return '<option value="' + i + '">' + d.data_fmt + ' (' + d.horarios.length + ' livres)</option>'; }).join('');
      limpa(selHora, 'Selecione a data primeiro');
    }

    selAg.onchange = function () {
      ex.selAg = this.value === '' ? null : parseInt(this.value, 10);
      carregaDatas();
    };
    selData.onchange = function () {
      ex.selData = this.value === '' ? null : parseInt(this.value, 10);
      ex.selSlot = null;
      if (ex.selData == null) { limpa(selHora, 'Selecione a data primeiro'); return; }
      var hs = ex.agendas[ex.selAg].datas[ex.selData].horarios;
      selHora.disabled = false;
      selHora.innerHTML = '<option value="">Selecione o horário</option>' +
        hs.map(function (h, i) { return '<option value="' + i + '">' + h.hora + '</option>'; }).join('');
    };
    selHora.onchange = function () { ex.selSlot = this.value === '' ? null : parseInt(this.value, 10); };

    // Uma agenda só: já seleciona e carrega as datas.
    if (ex.agendas.length === 1) { selAg.value = '0'; ex.selAg = 0; carregaDatas(); }
  }

  function carregar(ex) {
    var url = '/exames/agendar_mv/horarios?tipo=' + encodeURIComponent(ctx.tipo) +
      '&codigo=' + encodeURIComponent(ex.codigo);
    fetch(url, { headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        ex.item = (d && d.item) || null;
        ex.agendas = (d && d.agendas) || [];
        preencher(ex);
      })
      .catch(function () { ex.item = null; ex.agendas = []; preencher(ex); });
  }

  window.abrirModalAgendarMV = function (btn) {
    erro('');
    var exames;
    try { exames = JSON.parse(btn.getAttribute('data-exames') || '[]'); } catch (e) { exames = []; }
    ctx = {
      pedido: btn.dataset.pedido, tipo: btn.dataset.tipo, cdPaciente: btn.dataset.pacienteId,
      exames: exames.map(function (e, i) {
        return { _i: i, id: e.id, codigo: e.codigo, nome: e.nome, lat: e.lat,
                 item: null, agendas: [], selAg: null, selData: null, selSlot: null };
      })
    };
    el('agmv-paciente').textContent = btn.dataset.paciente || '—';
    el('agmv-pedido').textContent = '· pedido ' + ctx.pedido;

    el('agmv-exames').innerHTML = ctx.exames.map(function (ex) {
      return '<div class="agmv-exame" data-i="' + ex._i + '">' +
        '<div class="agmv-exame__nome"></div>' +
        '<div class="agmv-exame__grid agmv-exame__grid--3">' +
        '<div class="agmv-col-agenda"><label>Agenda</label><select class="agmv-input agmv-agenda"><option>Carregando…</option></select></div>' +
        '<div><label>Data</label><select class="agmv-input agmv-data"><option>—</option></select></div>' +
        '<div><label>Horário</label><select class="agmv-input agmv-hora"><option>—</option></select></div>' +
        '</div><div class="agmv-exame__nota">Carregando agendas…</div></div>';
    }).join('');
    ctx.exames.forEach(function (ex) {
      var w = document.querySelector('.agmv-exame[data-i="' + ex._i + '"] .agmv-exame__nome');
      if (w) w.textContent = ex.nome + (ex.lat ? ' (' + ex.lat + ')' : '');
      carregar(ex);
    });

    modal().classList.add('is-open');
    modal().setAttribute('aria-hidden', 'false');
  };

  window.fecharModalAgendarMV = function () {
    modal().classList.remove('is-open');
    modal().setAttribute('aria-hidden', 'true');
    ctx = null;
  };

  window.confirmarAgendarMV = function () {
    if (!ctx) return;
    erro('');
    var agendamentos = [];
    for (var i = 0; i < ctx.exames.length; i++) {
      var ex = ctx.exames[i];
      if (!ex.item || ex.selAg == null || ex.selData == null || ex.selSlot == null) {
        erro('Escolha agenda, data e horário para todos os exames (' + ex.nome + ').');
        return;
      }
      var d = ex.agendas[ex.selAg].datas[ex.selData];
      var h = d.horarios[ex.selSlot];
      agendamentos.push({
        solicitacao_exame_id: ex.id, codigo: ex.codigo,
        cd_item_agendamento: ex.item.cd_item_agendamento, tp_item: ex.item.tp_item,
        agenda_central: d.agenda_central, slot_id: h.slot_id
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
          var falhas = (res && res.resultados || []).filter(function (x) { return !x.ok; });
          erro(falhas.length ? falhas.map(function (x) { return x.msg; }).join(' · ')
                             : ((res && res.error) || 'Não foi possível agendar.'));
          btn.disabled = false; btn.textContent = 'Agendar no MV';
        }
      })
      .catch(function () {
        erro('Falha de comunicação. Tente novamente.');
        btn.disabled = false; btn.textContent = 'Agendar no MV';
      });
  };

  document.addEventListener('click', function (ev) {
    var b = ev.target.closest('.js-agendar-mv');
    if (!b) return;
    ev.preventDefault();
    abrirModalAgendarMV(b);
  });
  document.addEventListener('keydown', function (ev) {
    if (ev.key === 'Escape' && modal() && modal().classList.contains('is-open')) fecharModalAgendarMV();
  });
})();
