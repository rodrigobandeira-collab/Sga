/* Novo orçamento: itens repetíveis, máscaras, subtotais, total e validação. */
(function () {
  'use strict';

  var form = document.getElementById('form-orcamento');
  if (!form) return;

  var corpo = document.getElementById('itens-corpo');
  var tpl = document.getElementById('tpl-item');
  var totalEl = document.getElementById('total-geral');
  var statusEl = document.getElementById('status-validacao');
  var contadorItens = document.getElementById('itens-contador');
  var btnSalvar = document.getElementById('btn-salvar');

  function numero(v) {
    if (!v) return 0;
    var s = String(v).replace(/\s/g, '').replace(/\./g, '').replace(',', '.');
    var n = parseFloat(s.replace(/[^0-9.\-]/g, ''));
    return isNaN(n) ? 0 : n;
  }

  function brl(n) {
    return 'R$ ' + n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function recalcular() {
    var total = 0;
    var validos = 0;

    corpo.querySelectorAll('.item').forEach(function (linha) {
      var qtd = parseInt(linha.querySelector('[name="item_qtde[]"]').value, 10) || 0;
      var valor = numero(linha.querySelector('.js-valor').value);
      var porte = numero(linha.querySelector('.js-porte').value);
      var sub = valor * qtd + porte;
      linha.querySelector('.item__subtotal').textContent = brl(sub);
      total += sub;
      if (linha.querySelector('[name="item_pro_fat[]"]').value.trim() && valor > 0) validos++;
    });

    totalEl.textContent = brl(total);
    if (contadorItens) {
      var n = corpo.querySelectorAll('.item').length;
      contadorItens.textContent = n + (n === 1 ? ' item' : ' itens');
    }

    var faltas = [];
    if (!document.getElementById('nm_paciente').value.trim()) faltas.push('nome do paciente');
    if (!validos) faltas.push('pelo menos um item com procedimento e valor');

    if (statusEl) {
      statusEl.textContent = faltas.length
        ? 'Pendente: ' + faltas.join(' · ')
        : validos + (validos === 1 ? ' item válido' : ' itens válidos') + ' · total ' + brl(total);
    }
    form.querySelectorAll('.btn--primary').forEach(function (b) {
      b.classList.toggle('is-off', faltas.length > 0);
    });
  }

  /* --- adicionar / remover itens --- */
  var seq = corpo.querySelectorAll('.item').length;

  document.getElementById('btn-add-item').addEventListener('click', function () {
    var html = tpl.innerHTML.replace(/__IDX__/g, String(seq++));
    corpo.insertAdjacentHTML('beforeend', html);
    var nova = corpo.lastElementChild;
    if (typeof wireProc === 'function') wireProc(nova.querySelector('[name="item_pro_fat[]"]'));
    nova.querySelector('[name="item_pro_fat[]"]').focus();
    recalcular();
  });

  corpo.addEventListener('click', function (ev) {
    var btn = ev.target.closest('.js-remover-item');
    if (!btn) return;
    if (corpo.querySelectorAll('.item').length === 1) {
      btn.closest('.item').querySelectorAll('input').forEach(function (i) {
        i.value = i.name === 'item_qtde[]' ? '1' : '';
      });
    } else {
      btn.closest('.item').remove();
    }
    recalcular();
  });

  corpo.addEventListener('input', recalcular);
  document.getElementById('nm_paciente').addEventListener('input', recalcular);

  /* --- máscaras simples --- */
  var cpf = document.getElementById('cpf');
  if (cpf) {
    cpf.addEventListener('input', function () {
      var d = cpf.value.replace(/\D/g, '').slice(0, 11);
      cpf.value = d
        .replace(/(\d{3})(\d)/, '$1.$2')
        .replace(/(\d{3})\.(\d{3})(\d)/, '$1.$2.$3')
        .replace(/(\d{3})\.(\d{3})\.(\d{3})(\d{1,2})/, '$1.$2.$3-$4');
    });
  }

  var tel = document.getElementById('nr_telefone');
  if (tel) {
    tel.addEventListener('input', function () {
      var d = tel.value.replace(/\D/g, '').slice(0, 11);
      tel.value = d.length > 10
        ? d.replace(/(\d{2})(\d{5})(\d{0,4})/, '($1) $2-$3')
        : d.replace(/(\d{2})(\d{4})(\d{0,4})/, '($1) $2-$3');
    });
  }

  var obs = document.getElementById('ds_especificacao');
  var obsContador = document.getElementById('obs-contador');
  if (obs && obsContador) {
    var contar = function () { obsContador.textContent = obs.value.length + '/1000'; };
    obs.addEventListener('input', contar);
    contar();
  }

  /* --- busca de paciente por CPF --- */
  var btnBuscar = document.getElementById('btn-buscar-paciente');
  if (btnBuscar) {
    btnBuscar.addEventListener('click', function () {
      var nota = document.getElementById('busca-nota');
      var url = btnBuscar.getAttribute('data-url') + '?cpf=' + encodeURIComponent(cpf.value);
      nota.classList.remove('is-ok');
      nota.textContent = 'Buscando no MV…';

      fetch(url, { headers: { 'X-Requested-With': 'fetch' } })
        .then(function (r) { return r.json(); })
        .then(function (d) {
          if (d && d.cd_paciente) {
            document.getElementById('nm_paciente').value = d.nm_paciente || '';
            document.getElementById('cd_paciente').value = d.cd_paciente;
            document.getElementById('cd_paciente_view').value = d.cd_paciente;
            if (d.nr_telefone && tel) tel.value = d.nr_telefone;
            nota.textContent = 'Paciente localizado no MV · cód. ' + d.cd_paciente;
            nota.classList.add('is-ok');
          } else {
            document.getElementById('cd_paciente').value = '';
            document.getElementById('cd_paciente_view').value = '';
            nota.textContent = 'Não encontrado. Informe o nome para orçar sem cadastro.';
          }
          recalcular();
        })
        .catch(function () { nota.textContent = 'Falha na busca. Tente de novo.'; });
    });
  }

  /* --- preço do convênio para itens sem valor --- */
  var btnPrecos = document.getElementById('btn-precos');
  if (btnPrecos) {
    btnPrecos.addEventListener('click', function () {
      var convenio = form.querySelector('[name="cd_convenio"]').value;
      corpo.querySelectorAll('.item').forEach(function (linha) {
        var campoValor = linha.querySelector('.js-valor');
        var proc = linha.querySelector('[name="item_cd_pro_fat[]"]').value
          || linha.querySelector('[name="item_pro_fat[]"]').value;
        if (!proc || numero(campoValor.value) > 0) return;

        fetch(btnPrecos.getAttribute('data-url') + '?pro_fat=' + encodeURIComponent(proc) + '&convenio=' + encodeURIComponent(convenio))
          .then(function (r) { return r.json(); })
          .then(function (d) {
            if (d && d.valor != null) {
              campoValor.value = Number(d.valor).toLocaleString('pt-BR', { minimumFractionDigits: 2 });
              if (d.porte != null) linha.querySelector('.js-porte').value = Number(d.porte).toLocaleString('pt-BR', { minimumFractionDigits: 2 });
              recalcular();
            }
          })
          .catch(function () {});
      });
    });
  }

  /* --- typeahead reutilizável (busca ao vivo no MV) --- */
  function makeTypeahead(input, opts) {
    if (!input || input.dataset.acWired) return;
    input.dataset.acWired = '1';
    // A lista fica no <body> com position:fixed para não ser cortada pelos
    // containers com overflow (.bloco overflow:hidden, .itens overflow:auto).
    var lista = document.createElement('ul');
    lista.className = 'orc-ac__lista orc-ac__lista--float';
    lista.setAttribute('role', 'listbox');
    lista.hidden = true;
    document.body.appendChild(lista);
    input.setAttribute('autocomplete', 'off');
    input.setAttribute('role', 'combobox');
    input.setAttribute('aria-expanded', 'false');
    var timer = null, seq = 0, ativo = -1, itens = [];

    function posicionar() {
      var r = input.getBoundingClientRect();
      lista.style.left = r.left + 'px';
      lista.style.top = (r.bottom + 4) + 'px';
      lista.style.width = r.width + 'px';
    }
    function aoRolar() { if (!lista.hidden) posicionar(); }
    window.addEventListener('scroll', aoRolar, true);
    window.addEventListener('resize', aoRolar);

    function fechar() {
      lista.hidden = true; lista.innerHTML = ''; ativo = -1; itens = [];
      input.setAttribute('aria-expanded', 'false');
    }

    function escolher(it) { opts.onPick(it, input); fechar(); }

    function render(dados) {
      itens = dados || [];
      if (!itens.length) {
        lista.innerHTML = '<li class="orc-ac__vazio" aria-disabled="true">' +
          (opts.vazio || 'Nada encontrado no MV') + '</li>';
        lista.hidden = false; posicionar(); input.setAttribute('aria-expanded', 'true'); ativo = -1;
        return;
      }
      lista.innerHTML = itens.map(function (_, i) {
        return '<li class="orc-ac__item" role="option" data-i="' + i + '">' +
          '<span class="orc-ac__nome"></span><span class="orc-ac__cod mono"></span></li>';
      }).join('');
      Array.prototype.forEach.call(lista.querySelectorAll('.orc-ac__item'), function (li, i) {
        var f = opts.format(itens[i]);
        li.querySelector('.orc-ac__nome').textContent = f.titulo;
        li.querySelector('.orc-ac__cod').textContent = f.sub;
      });
      lista.hidden = false; posicionar(); input.setAttribute('aria-expanded', 'true'); ativo = -1;
    }

    function buscar(q) {
      var atual = ++seq;
      var extra = (typeof opts.params === 'function') ? (opts.params() || '') : '';
      fetch(opts.url + '?q=' + encodeURIComponent(q) + extra, { headers: { 'X-Requested-With': 'fetch' } })
        .then(function (r) { return r.json(); })
        .then(function (d) { if (atual === seq) render(d); })
        .catch(function () { if (atual === seq) fechar(); });
    }

    function marcar(n) {
      var els = lista.querySelectorAll('.orc-ac__item');
      if (!els.length) return;
      ativo = (n + els.length) % els.length;
      Array.prototype.forEach.call(els, function (li, i) {
        li.classList.toggle('is-active', i === ativo);
      });
      els[ativo].scrollIntoView({ block: 'nearest' });
    }

    input.addEventListener('input', function () {
      if (opts.onType) opts.onType(input);
      var q = input.value.trim();
      clearTimeout(timer);
      if (q.length < 2) { fechar(); return; }
      timer = setTimeout(function () { buscar(q); }, 250);
    });
    input.addEventListener('keydown', function (ev) {
      if (lista.hidden) return;
      if (ev.key === 'ArrowDown') { ev.preventDefault(); marcar(ativo + 1); }
      else if (ev.key === 'ArrowUp') { ev.preventDefault(); marcar(ativo - 1); }
      else if (ev.key === 'Enter' && ativo >= 0 && itens[ativo]) { ev.preventDefault(); escolher(itens[ativo]); }
      else if (ev.key === 'Escape') { fechar(); }
    });
    lista.addEventListener('mousedown', function (ev) {
      var li = ev.target.closest('.orc-ac__item');
      if (!li) return;
      ev.preventDefault();
      escolher(itens[parseInt(li.getAttribute('data-i'), 10)]);
    });
    document.addEventListener('click', function (ev) {
      if (ev.target !== input && !lista.contains(ev.target)) fechar();
    });
  }

  /* médico (PRESTADOR) */
  (function () {
    var box = document.getElementById('ac-medico');
    if (!box) return;
    var hidden = document.getElementById('cd_prestador');
    makeTypeahead(document.getElementById('prestador_busca'), {
      url: box.getAttribute('data-url'),
      vazio: 'Nenhum médico encontrado no MV',
      format: function (m) {
        return { titulo: m.nome + (m.conselho ? ' — ' + m.conselho : ''), sub: 'cód. ' + m.codigo };
      },
      onType: function () { hidden.value = ''; },   // digitou = ainda não escolheu
      onPick: function (m, input) {
        hidden.value = m.codigo;
        input.value = m.codigo + ' · ' + m.nome + (m.conselho ? ' (' + m.conselho + ')' : '');
      }
    });
  })();

  /* procedimento / OPME (PRO_FAT) em cada item */
  var urlProc = corpo.getAttribute('data-url-proc');
  function convenioAtual() {
    var el = form.querySelector('[name="cd_convenio"]');
    return el ? el.value : '';
  }
  // Só escreve em campo vazio: valor negociado à mão não pode ser sobrescrito
  // por uma nova busca.
  function preencher(campo, valor) {
    if (!campo || numero(campo.value) !== 0) return;
    campo.value = Number(valor).toLocaleString('pt-BR',
      { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function wireProc(input) {
    if (!urlProc || !input) return;
    var linha = input.closest('.item');
    var hidden = input.closest('.item__proc').querySelector('[name="item_cd_pro_fat[]"]');
    makeTypeahead(input, {
      url: urlProc,
      vazio: 'Nenhum procedimento com valor nesse convênio',
      // manda o convênio selecionado (a busca traz só os que têm valor nele) e
      // o TIPO da linha, que recorta o catálogo: PCT só pacote, OPME só
      // material especial, honorário traz o valor do honorário médico.
      params: function () {
        var c = convenioAtual();
        var t = linha ? linha.querySelector('.js-tipo-item') : null;
        return (c ? '&convenio=' + encodeURIComponent(c) : '')
             + (t && t.value ? '&tipo=' + encodeURIComponent(t.value) : '');
      },
      format: function (p) {
        var sub = 'cód. ' + p.codigo + (p.valor != null ? ' · ' + brl(p.valor) : '');
        // O pacote da casa é hospital + honorário; mostrar os dois evita a
        // conferência "por que o total não bate com a tabela".
        if (p.porte) sub += ' + honor. ' + brl(p.porte);
        if (p.aviso) sub += ' · ' + p.aviso;
        return { titulo: p.nome, sub: sub };
      },
      onType: function () { if (hidden) hidden.value = ''; },
      onPick: function (p, inp) {
        if (hidden) hidden.value = p.codigo;
        inp.value = p.nome;
        // Preenche o campo certo conforme o tipo: honorário vai para a coluna
        // Porte / honorário, o resto para o valor unitário. Só se estiver vazio,
        // para não apagar um valor negociado à mão.
        if (linha) {
          var tipoSel = linha.querySelector('.js-tipo-item');
          var ehHonorario = tipoSel && tipoSel.value === 'honorario';
          if (p.valor != null) {
            preencher(linha.querySelector(ehHonorario ? '.js-porte' : '.js-valor'), p.valor);
          }
          // Pacote traz os dois lados do preço de uma vez.
          if (!ehHonorario && p.porte) preencher(linha.querySelector('.js-porte'), p.porte);
        }
        recalcular();
      }
    });
  }
  Array.prototype.forEach.call(
    corpo.querySelectorAll('.item .item__proc [name="item_pro_fat[]"]'), wireProc);

  // Trocar o tipo invalida o item já escolhido — ele veio de outro recorte do
  // catálogo. Limpa e devolve o foco à busca, já com a lista nova.
  corpo.addEventListener('change', function (ev) {
    var sel = ev.target.closest('.js-tipo-item');
    if (!sel) return;
    var linha = sel.closest('.item');
    var busca = linha.querySelector('[name="item_pro_fat[]"]');
    var hidden = linha.querySelector('[name="item_cd_pro_fat[]"]');
    if (busca) { busca.value = ''; busca.focus(); }
    if (hidden) hidden.value = '';
    recalcular();
  });

  corpo.addEventListener('click', function (ev) {
    var btn = ev.target.closest('.js-buscar-proc');
    if (!btn) return;
    var inp = btn.closest('.item__proc').querySelector('[name="item_pro_fat[]"]');
    if (inp) inp.focus();
  });

  form.addEventListener('submit', function (ev) {
    var nome = document.getElementById('nm_paciente').value.trim();
    var temItem = Array.prototype.some.call(corpo.querySelectorAll('.item'), function (l) {
      return l.querySelector('[name="item_pro_fat[]"]').value.trim() && numero(l.querySelector('.js-valor').value) > 0;
    });
    if (!nome || !temItem) {
      ev.preventDefault();
      statusEl.textContent = 'Informe o nome do paciente e ao menos um item com procedimento e valor.';
      (nome ? corpo.querySelector('[name="item_pro_fat[]"]') : document.getElementById('nm_paciente')).focus();
    }
  });

  recalcular();
})();
