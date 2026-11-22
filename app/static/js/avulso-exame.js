/* Agendamento avulso: paciente ligou, a solicitação não veio do MV.
   Busca paciente/convênio/exame/médico, verifica se o exame exige autorização
   e, se não exigir, deixa agendar no MV na hora (Agenda → Data → Horário).
   Envia para /exames/avulso. */
(function () {
  'use strict';

  // estado do exame escolhido + agenda
  var st = { agendas: [], item: null, selAg: null, selData: null, selSlot: null, requer: null };

  function el(id) { return document.getElementById(id); }
  function modal() { return el('modalAvulso'); }
  function erro(m) { var e = el('avl-erro'); if (!e) return; if (m) { e.textContent = m; e.hidden = false; } else { e.hidden = true; } }

  /* ---- typeahead genérico por .avl-ac ---- */
  function fmt(url, it) {
    if (url === '/buscar_paciente') return { t: it.PacienteNome, s: ['cód. MV ' + it.PacienteID, it.PacienteCPF && 'CPF ' + it.PacienteCPF, it.PacienteNascimento].filter(Boolean).join(' · ') };
    if (url === '/buscar_convenio_externo') return { t: it.ConvenioNome, s: 'cód. ' + it.ConvenioCod };
    if (url === '/buscar_medico') return { t: it.MedicoNome, s: 'cód. ' + it.MedicoCod + (it.MedicoConselho ? ' · ' + it.MedicoConselho : '') };
    return { t: '', s: '' };
  }
  function onPick(url, it) {
    if (url === '/buscar_paciente') {
      el('avl-cd-paciente').value = it.PacienteID;
      el('avl-paciente-busca').value = it.PacienteNome;
      el('avl-paciente-sel').textContent = 'cód. ' + it.PacienteID + (it.PacienteCPF ? ' · CPF ' + it.PacienteCPF : '');
      st._tel = it.PacienteTelefone || '';
    } else if (url === '/buscar_convenio_externo') {
      el('avl-conv-cod').value = it.ConvenioCod;
      el('avl-conv-busca').value = it.ConvenioNome;
      st._convNome = it.ConvenioNome;
    } else if (url === '/buscar_medico') {
      el('avl-medico-cod').value = it.MedicoCod;
      el('avl-medico-busca').value = it.MedicoNome;
      st._medicoNome = it.MedicoNome;
    }
    resetVerificacao();
  }

  function ligarTypeahead(box) {
    var url = box.getAttribute('data-url');
    var input = box.querySelector('input');
    var lista = box.querySelector('.avl-ac__lista');
    var timer = null, itens = [];
    function fechar() { lista.hidden = true; lista.innerHTML = ''; }
    function render(dados) {
      itens = dados || [];
      if (!itens.length) { lista.innerHTML = '<li class="avl-ac__vazio">Nada encontrado</li>'; lista.hidden = false; return; }
      lista.innerHTML = itens.map(function (_, i) { return '<li class="avl-ac__item" data-i="' + i + '"><span class="avl-ac__t"></span><span class="avl-ac__s mono"></span></li>'; }).join('');
      Array.prototype.forEach.call(lista.querySelectorAll('.avl-ac__item'), function (li, i) {
        var f = fmt(url, itens[i]); li.querySelector('.avl-ac__t').textContent = f.t; li.querySelector('.avl-ac__s').textContent = f.s;
      });
      lista.hidden = false;
    }
    input.addEventListener('input', function () {
      var q = input.value.trim(); clearTimeout(timer);
      if (q.length < 2) { fechar(); return; }
      timer = setTimeout(function () {
        fetch(url + '?q=' + encodeURIComponent(q), { headers: { 'X-Requested-With': 'fetch' } })
          .then(function (r) { return r.json(); }).then(render).catch(fechar);
      }, 250);
    });
    lista.addEventListener('mousedown', function (ev) {
      var li = ev.target.closest('.avl-ac__item'); if (!li) return; ev.preventDefault();
      onPick(url, itens[parseInt(li.getAttribute('data-i'), 10)]); fechar();
    });
    document.addEventListener('click', function (ev) { if (!box.contains(ev.target)) fechar(); });
  }

  /* ---- exame: grupos e exames liberados no catálogo (lista local) ---- */
  var opcoes = null;     // [{nome, exames:[{tipo, codigo, nome, codigos}]}]

  function carregarOpcoes() {
    if (opcoes) { return Promise.resolve(opcoes); }
    return fetch('/exames/avulso/opcoes', { headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        opcoes = (d && d.grupos) || [];
        var sel = el('avl-grupo');
        sel.innerHTML = '<option value="">Todos os grupos</option>' + opcoes.map(function (g, i) {
          return '<option value="' + i + '">' + g.nome + ' (' + g.exames.length + ')</option>';
        }).join('');
        return opcoes;
      });
  }

  function escolherExame(it) {
    el('avl-exame-tipo').value = it.tipo;
    el('avl-exame-codigo').value = it.codigo;
    el('avl-exame-busca').value = it.nome;
    st._exameNome = it.nome;
    resetVerificacao();
  }

  function ligarExames() {
    var box = modal().querySelector('.avl-local');
    var input = box.querySelector('input'), lista = box.querySelector('.avl-ac__lista');
    var itens = [];
    function fechar() { lista.hidden = true; lista.innerHTML = ''; }
    function mostrar() {
      if (!opcoes) { return; }
      var gi = el('avl-grupo').value;
      var termos = input.value.trim().toUpperCase().split(/\s+/).filter(Boolean);
      itens = [];
      opcoes.forEach(function (g, i) {
        if (gi !== '' && +gi !== i) { return; }
        g.exames.forEach(function (ex) {
          var alvo = (ex.nome + ' ' + ex.codigos.join(' ')).toUpperCase();
          if (termos.every(function (t) { return alvo.indexOf(t) >= 0; })) { itens.push({ ex: ex, grupo: g.nome }); }
        });
      });
      itens = itens.slice(0, 60);
      if (!itens.length) { lista.innerHTML = '<li class="avl-ac__item"><span class="avl-ac__t">Nenhum exame liberado</span></li>'; lista.hidden = false; itens = []; return; }
      lista.innerHTML = itens.map(function (_, i) { return '<li class="avl-ac__item" data-i="' + i + '"><span class="avl-ac__t"></span><span class="avl-ac__s mono"></span></li>'; }).join('');
      Array.prototype.forEach.call(lista.querySelectorAll('.avl-ac__item'), function (li, i) {
        var it = itens[i];
        li.querySelector('.avl-ac__t').textContent = it.ex.nome;
        li.querySelector('.avl-ac__s').textContent = (gi === '' ? it.grupo + ' · ' : '') +
          (it.ex.codigos.length > 1 ? 'códs. ' : 'cód. ') + it.ex.codigos.join(', ');
      });
      lista.hidden = false;
    }
    input.addEventListener('focus', function () { carregarOpcoes().then(mostrar); });
    input.addEventListener('input', function () {
      el('avl-exame-tipo').value = ''; el('avl-exame-codigo').value = '';
      resetVerificacao(); mostrar();
    });
    lista.addEventListener('mousedown', function (ev) {
      var li = ev.target.closest('[data-i]');
      if (!li) { return; }
      ev.preventDefault();
      escolherExame(itens[+li.getAttribute('data-i')].ex); fechar();
    });
    el('avl-grupo').addEventListener('change', function () {
      el('avl-exame-busca').value = ''; el('avl-exame-tipo').value = ''; el('avl-exame-codigo').value = '';
      resetVerificacao(); input.focus();
    });
    document.addEventListener('click', function (ev) { if (!box.contains(ev.target)) { fechar(); } });
  }

  function resetVerificacao() {
    st.requer = null; st.item = null; st.agendas = []; st.selAg = st.selData = st.selSlot = null;
    el('avl-resultado').hidden = true; el('avl-autorizacao').hidden = true; el('avl-agendar').hidden = true;
    el('avl-confirmar').hidden = true; el('avl-verificar').hidden = false; erro('');
  }

  /* ---- verificar autorização e (se não exige) carregar agenda ---- */
  window.verificarAvulso = function () {
    erro('');
    var tipo = el('avl-exame-tipo').value, codigo = el('avl-exame-codigo').value, conv = el('avl-conv-cod').value;
    if (!el('avl-cd-paciente').value) { erro('Escolha o paciente.'); return; }
    if (!conv) { erro('Escolha o convênio.'); return; }
    if (!tipo || !codigo) { erro('Escolha o exame.'); return; }

    fetch('/exames/avulso/verificar?tipo=' + encodeURIComponent(tipo) + '&codigo=' + encodeURIComponent(codigo) + '&convenio=' + encodeURIComponent(conv),
      { headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        st.requer = !!(d && d.requer_autorizacao);
        el('avl-resultado').hidden = false;
        el('avl-verificar').hidden = true;
        el('avl-confirmar').hidden = false;
        if (st.requer) {
          el('avl-autorizacao').hidden = false; el('avl-agendar').hidden = true;
        } else {
          el('avl-autorizacao').hidden = true; el('avl-agendar').hidden = false;
          carregarAgenda(tipo, codigo);
        }
      })
      .catch(function () { erro('Falha ao verificar. Tente de novo.'); });
  };

  function carregarAgenda(tipo, codigo) {
    var nota = el('avl-agenda-nota'); nota.textContent = 'Carregando agendas…';
    var selAg = modal().querySelector('.avl-agenda'), selData = modal().querySelector('.avl-data'), selHora = modal().querySelector('.avl-hora');
    fetch('/exames/agendar_mv/horarios?tipo=' + encodeURIComponent(tipo) + '&codigo=' + encodeURIComponent(codigo), { headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        st.item = res && res.item; st.agendas = (res && res.agendas) || [];
        function limpa(s, t) { s.innerHTML = '<option value="">' + t + '</option>'; s.disabled = true; }
        if (!st.item) { nota.textContent = 'Exame sem agenda no MV.'; limpa(selAg, '—'); limpa(selData, '—'); limpa(selHora, '—'); return; }
        if (!st.agendas.length) { nota.textContent = 'Sem horários livres.'; limpa(selAg, '—'); limpa(selData, '—'); limpa(selHora, '—'); return; }
        nota.textContent = st.item.ds_item || '';
        selAg.disabled = false;
        selAg.innerHTML = (st.agendas.length > 1 ? '<option value="">Selecione a agenda</option>' : '') +
          st.agendas.map(function (a, i) { return '<option value="' + i + '">' + a.agenda_nome + '</option>'; }).join('');
        limpa(selData, 'Selecione a agenda'); limpa(selHora, 'Selecione a data');
        function datas() {
          st.selData = st.selSlot = null;
          if (st.selAg == null) { limpa(selData, 'Selecione a agenda'); limpa(selHora, '—'); return; }
          var ds = st.agendas[st.selAg].datas; selData.disabled = false;
          selData.innerHTML = '<option value="">Selecione a data</option>' + ds.map(function (d, i) { return '<option value="' + i + '">' + d.data_fmt + ' (' + d.horarios.length + ')</option>'; }).join('');
          limpa(selHora, 'Selecione a data');
        }
        selAg.onchange = function () { st.selAg = this.value === '' ? null : +this.value; datas(); };
        selData.onchange = function () {
          st.selData = this.value === '' ? null : +this.value; st.selSlot = null;
          if (st.selData == null) { limpa(selHora, 'Selecione a data'); return; }
          var hs = st.agendas[st.selAg].datas[st.selData].horarios; selHora.disabled = false;
          selHora.innerHTML = '<option value="">Selecione o horário</option>' + hs.map(function (h, i) { return '<option value="' + i + '">' + h.hora + '</option>'; }).join('');
        };
        selHora.onchange = function () { st.selSlot = this.value === '' ? null : +this.value; };
        if (st.agendas.length === 1) { selAg.value = '0'; st.selAg = 0; datas(); }
      })
      .catch(function () { nota.textContent = 'Falha ao carregar agendas.'; });
  }

  /* ---- confirmar: cria a solicitação (e agenda, se não exige) ---- */
  window.confirmarAvulso = function () {
    erro('');
    var body = {
      cd_paciente: el('avl-cd-paciente').value, paciente_nome: el('avl-paciente-busca').value,
      telefone: st._tel || '', tipo_exame: el('avl-exame-tipo').value, codigo_exame: el('avl-exame-codigo').value,
      nome_exame: st._exameNome || el('avl-exame-busca').value, convenio_cod: el('avl-conv-cod').value,
      convenio_nome: st._convNome || '', lateralidade: el('avl-lat').value,
      medico_cod: el('avl-medico-cod').value || null, medico_nome: st._medicoNome || ''
    };
    if (st.requer === false) {
      if (st.selAg == null || st.selData == null || st.selSlot == null) { erro('Escolha agenda, data e horário.'); return; }
      var d = st.agendas[st.selAg].datas[st.selData], h = d.horarios[st.selSlot];
      body.agendamento = { cd_item_agendamento: st.item.cd_item_agendamento, tp_item: st.item.tp_item, agenda_central: d.agenda_central, slot_id: h.slot_id };
    }
    var btn = el('avl-confirmar'); btn.disabled = true; btn.textContent = 'Salvando…';
    fetch('/exames/avulso', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'fetch' }, body: JSON.stringify(body) })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        if (res && res.ok) {
          var msg = res.fluxo === 'autorizacao' ? 'Enviado para o fluxo de autorização.'
            : (res.agendado ? 'Exame agendado no MV.' : 'Adicionado à fila de agendamento (' + (res.agendar_msg || 'gravação desligada') + ').');
          if (typeof showToast === 'function') showToast(msg, 'success');
          fecharModalAvulso();
          setTimeout(function () { window.location.reload(); }, 500);
        } else {
          erro((res && res.error) || 'Não foi possível criar.');
          btn.disabled = false; btn.textContent = 'Confirmar';
        }
      })
      .catch(function () { erro('Falha de comunicação.'); btn.disabled = false; btn.textContent = 'Confirmar'; });
  };

  window.abrirModalAvulso = function () {
    ['avl-cd-paciente', 'avl-conv-cod', 'avl-exame-tipo', 'avl-exame-codigo', 'avl-medico-cod',
     'avl-paciente-busca', 'avl-conv-busca', 'avl-exame-busca', 'avl-medico-busca'].forEach(function (id) { var e = el(id); if (e) e.value = ''; });
    el('avl-paciente-sel').textContent = ''; el('avl-lat').value = '';
    if (el('avl-grupo')) { el('avl-grupo').value = ''; }
    opcoes = null;     // reabriu: relê o catálogo (pode ter mudado)
    carregarOpcoes().catch(function () { erro('Falha ao carregar os exames liberados.'); });
    st = { agendas: [], item: null, selAg: null, selData: null, selSlot: null, requer: null };
    resetVerificacao();
    modal().classList.add('is-open'); modal().setAttribute('aria-hidden', 'false');
  };
  window.fecharModalAvulso = function () { modal().classList.remove('is-open'); modal().setAttribute('aria-hidden', 'true'); };

  document.addEventListener('DOMContentLoaded', function () {
    if (!modal()) return;
    modal().querySelectorAll('.avl-ac').forEach(ligarTypeahead);
    ligarExames();
    document.addEventListener('click', function (ev) {
      if (ev.target.closest('.js-avulso')) { ev.preventDefault(); abrirModalAvulso(); }
    });
    document.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape' && modal().classList.contains('is-open')) fecharModalAvulso();
    });
  });
})();
