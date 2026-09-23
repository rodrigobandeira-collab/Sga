/* Modal "Agendar orientação" na tela de Solicitações.
   Substitui a antiga página /agendar/<codigo>: abre um modal, carrega
   orientadores (/orientadores) e horários livres (/get_horarios/...) e grava
   via POST /agendar/<codigo> por fetch (a rota responde JSON para o modal). */
(function () {
  'use strict';

  var codigoAtual = null;
  var reagendarId = null;   // quando preenchido, o modal está em modo "reagendar"

  function el(id) { return document.getElementById(id); }
  function modal() { return el('modalAgendar'); }

  function mostrarErro(msg) {
    var e = el('mag-erro');
    if (!e) return;
    if (msg) { e.textContent = msg; e.hidden = false; }
    else { e.textContent = ''; e.hidden = true; }
  }

  function hojeISO() {
    var d = new Date();
    return d.getFullYear() + '-' +
      String(d.getMonth() + 1).padStart(2, '0') + '-' +
      String(d.getDate()).padStart(2, '0');
  }

  function carregarOrientadores() {
    var sel = el('mag-orientador');
    sel.innerHTML = '<option value="">Carregando…</option>';
    fetch('/orientadores', { headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) { return r.json(); })
      .then(function (lista) {
        if (!Array.isArray(lista) || !lista.length) {
          sel.innerHTML = '<option value="">Nenhum orientador disponível</option>';
          return;
        }
        sel.innerHTML = '<option value="">Selecione um orientador</option>';
        lista.forEach(function (o) {
          var opt = document.createElement('option');
          opt.value = o.OrientadorID;
          opt.textContent = o.OrientadorNome;
          sel.appendChild(opt);
        });
      })
      .catch(function () {
        sel.innerHTML = '<option value="">Falha ao carregar orientadores</option>';
      });
  }

  function carregarHorarios() {
    var orientador = el('mag-orientador').value;
    var data = el('mag-data').value;
    var hora = el('mag-hora');
    if (!orientador || !data) {
      hora.innerHTML = '<option value="">Selecione orientador e data</option>';
      return;
    }
    hora.innerHTML = '<option value="">Carregando…</option>';
    fetch('/get_horarios/' + encodeURIComponent(orientador) + '/' + encodeURIComponent(data))
      .then(function (r) { return r.json(); })
      .then(function (horarios) {
        if (!Array.isArray(horarios) || !horarios.length) {
          hora.innerHTML = '<option value="">Sem horários disponíveis</option>';
          return;
        }
        hora.innerHTML = '<option value="">Selecione um horário</option>';
        horarios.forEach(function (h) {
          var opt = document.createElement('option');
          opt.value = h; opt.textContent = h;
          hora.appendChild(opt);
        });
      })
      .catch(function () {
        hora.innerHTML = '<option value="">Erro ao carregar horários</option>';
      });
  }

  function abrir(paciente, cod, titulo, rotulo) {
    mostrarErro('');
    var t = el('mag-titulo'); if (t) t.textContent = titulo || 'Agendar orientação';
    var c = el('mag-confirmar'); if (c) c.textContent = rotulo || 'Agendar';
    el('mag-paciente-nome').textContent = paciente || '—';
    el('mag-cod').textContent = cod ? ('· ' + cod) : '';
    el('mag-data').min = hojeISO();
    el('mag-data').value = '';
    el('mag-hora').innerHTML = '<option value="">Selecione orientador e data</option>';
    carregarOrientadores();
    modal().classList.add('is-open');
    modal().setAttribute('aria-hidden', 'false');
  }

  window.abrirModalAgendar = function (codigo, paciente, cod) {
    codigoAtual = codigo; reagendarId = null;
    abrir(paciente, cod, 'Agendar orientação', 'Agendar');
  };

  // Reagendar: mesmo modal, mas grava um novo agendamento e marca o antigo
  // como reagendado (rota /reagendar).
  window.abrirModalReagendar = function (agendamentoId, paciente, orientador) {
    codigoAtual = null; reagendarId = agendamentoId;
    abrir(paciente, orientador ? ('orientador atual: ' + orientador) : '',
          'Reagendar orientação', 'Reagendar');
  };

  window.fecharModalAgendar = function () {
    modal().classList.remove('is-open');
    modal().setAttribute('aria-hidden', 'true');
    codigoAtual = null; reagendarId = null;
  };

  window.confirmarAgendamento = function () {
    var orientador = el('mag-orientador').value;
    var data = el('mag-data').value;
    var hora = el('mag-hora').value;
    mostrarErro('');
    if (!orientador || !data || !hora) {
      mostrarErro('Selecione orientador, data e horário.');
      return;
    }
    var btn = el('mag-confirmar');
    var rotulo = reagendarId ? 'Reagendar' : 'Agendar';

    var pedido;
    if (reagendarId) {
      btn.disabled = true; btn.textContent = 'Reagendando…';
      pedido = fetch('/reagendar', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'fetch' },
        body: JSON.stringify({
          agendamento_id: reagendarId, nova_data: data,
          nova_hora: hora, novo_orientador: orientador
        })
      }).then(function (r) { return r.json().then(function (d) {
        return { ok: d && d.status === 'ok', erro: d && d.msg }; }); });
    } else {
      if (!codigoAtual) return;
      btn.disabled = true; btn.textContent = 'Agendando…';
      var fd = new FormData();
      fd.append('OrientadorID', orientador);
      fd.append('DataAgendamentoData', data);
      fd.append('DataAgendamentoHora', hora);
      pedido = fetch('/agendar/' + encodeURIComponent(codigoAtual), {
        method: 'POST', body: fd, headers: { 'X-Requested-With': 'fetch' }
      }).then(function (r) { return r.json().then(function (d) {
        return { ok: d && d.ok, erro: d && d.erro }; }); });
    }

    pedido
      .then(function (res) {
        if (res.ok) {
          if (typeof showToast === 'function') {
            showToast(reagendarId ? 'Reagendamento realizado.' : 'Agendamento criado com sucesso.', 'success');
          }
          fecharModalAgendar();
          setTimeout(function () { window.location.reload(); }, 350);
        } else {
          mostrarErro(res.erro || 'Não foi possível concluir.');
          btn.disabled = false; btn.textContent = rotulo;
        }
      })
      .catch(function () {
        mostrarErro('Falha de comunicação. Tente novamente.');
        btn.disabled = false; btn.textContent = rotulo;
      });
  };

  // Abre pelo botão "Agendar" dos cards/tabela (delegado — pega itens que
  // aparecem depois de filtrar/trocar de view sem re-vincular nada).
  document.addEventListener('click', function (ev) {
    var b = ev.target.closest('.js-agendar');
    if (b) {
      ev.preventDefault();
      abrirModalAgendar(b.dataset.codigo, b.dataset.paciente, b.dataset.cod);
      return;
    }
    var r = ev.target.closest('.js-reagendar');
    if (r) {
      ev.preventDefault();
      abrirModalReagendar(r.dataset.id, r.dataset.paciente, r.dataset.orientador);
    }
  });

  document.addEventListener('DOMContentLoaded', function () {
    var o = el('mag-orientador'), d = el('mag-data');
    if (o) o.addEventListener('change', carregarHorarios);
    if (d) d.addEventListener('change', carregarHorarios);
    document.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape' && modal() && modal().classList.contains('is-open')) {
        fecharModalAgendar();
      }
    });
  });
})();
