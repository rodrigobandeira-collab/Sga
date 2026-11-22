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
      // O porte é por unidade, mesmo digitado à mão: multiplica pela quantidade.
      var sub = (valor + porte) * qtd;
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
  // O campo de busca do paciente não tem máscara: aceita nome, CPF ou código.
  var cpf = document.getElementById('cpf');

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

  /* --- busca de paciente: nome, CPF ou código do MV ---
     Era só CPF: paciente sem o documento na mão ficava "sem cadastro" mesmo
     existindo no MV. Agora é o mesmo campo único das outras telas
     (/buscar_paciente), com a lista para escolher. */
  function escolherPaciente(p) {
    var nota = document.getElementById('busca-nota');
    document.getElementById('nm_paciente').value = p.PacienteNome || '';
    document.getElementById('cd_paciente').value = p.PacienteID;
    document.getElementById('cd_paciente_view').value = p.PacienteID;
    if (p.PacienteTelefone && tel) tel.value = p.PacienteTelefone;
    if (cpf) cpf.value = p.PacienteCPF || p.PacienteNome || '';
    nota.textContent = 'Paciente localizado no MV · cód. ' + p.PacienteID;
    nota.classList.add('is-ok');
    recalcular();
  }

  if (cpf) {
    makeTypeahead(cpf, {
      url: (document.getElementById('ac-paciente') || { getAttribute: function () { return null; } })
             .getAttribute('data-url') || '/buscar_paciente',
      vazio: 'Não encontrado no MV — informe o nome para orçar sem cadastro',
      format: function (p) {
        return { titulo: p.PacienteNome,
                 sub: ['cód. MV ' + p.PacienteID, p.PacienteCPF && 'CPF ' + p.PacienteCPF,
                       p.PacienteNascimento].filter(Boolean).join(' · ') };
      },
      onType: function () {
        // Digitou de novo: o paciente escolhido antes deixa de valer.
        var nota = document.getElementById('busca-nota');
        document.getElementById('cd_paciente').value = '';
        document.getElementById('cd_paciente_view').value = '';
        nota.textContent = '';
        nota.classList.remove('is-ok');
      },
      onPick: function (p) { escolherPaciente(p); }
    });
  }

  var btnBuscar = document.getElementById('btn-buscar-paciente');
  if (btnBuscar && cpf) {
    // O botão continua para quem prefere clicar: dispara a mesma busca.
    btnBuscar.addEventListener('click', function () {
      cpf.dispatchEvent(new Event('input'));
      cpf.focus();
    });
    // Enter no campo de busca busca, não envia o orçamento pela metade.
    cpf.addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter' && !ev.defaultPrevented) { ev.preventDefault(); btnBuscar.click(); }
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

    function render(dados, truncado, vazio) {
      itens = dados || [];
      if (!itens.length) {
        lista.innerHTML = '<li class="orc-ac__vazio" aria-disabled="true">' +
          (vazio || opts.vazio || 'Nada encontrado no MV') + '</li>';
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
      // A lista tem um teto. Quando ele é atingido, dizer que há mais é o que
      // separa "não existe" de "não coube": procurando a segunda lente, quem
      // não vê este aviso conclui que o catálogo acabou.
      if (truncado) {
        var mais = document.createElement('li');
        mais.className = 'orc-ac__mais';
        mais.setAttribute('aria-disabled', 'true');
        mais.textContent = 'Há mais resultados — escreva mais da marca ou do modelo';
        lista.appendChild(mais);
      }
      lista.hidden = false; posicionar(); input.setAttribute('aria-expanded', 'true'); ativo = -1;
    }

    function buscar(q) {
      var atual = ++seq;
      var extra = (typeof opts.params === 'function') ? (opts.params() || '') : '';
      fetch(opts.url + '?q=' + encodeURIComponent(q) + extra, { headers: { 'X-Requested-With': 'fetch' } })
        .then(function (r) { return r.json(); })
        .then(function (d) {
          if (atual !== seq) return;
          // Duas formas de resposta: a busca de médico devolve um array puro; a
          // de procedimento/OPME devolve {itens, truncado}, porque precisa
          // dizer quando a lista foi cortada.
          if (d && !Array.isArray(d) && d.itens) render(d.itens, d.truncado, d.vazio);
          else render(d);
        })
        // Sessão vencida ou erro no servidor: dizer, em vez de parecer que o item
        // não existe.
        .catch(function () {
          if (atual === seq) render([], false, 'Não foi possível buscar. Atualize a página e entre de novo, se preciso.');
        });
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
  // Escolher um item é escolher o preço dele: trocar o produto troca o valor.
  // (Antes só escrevia em campo vazio, e o preço do item anterior ficava.)
  // Valor negociado à mão se digita DEPOIS de escolher o item.
  function preencher(campo, valor) {
    if (!campo) return;
    campo.value = valor == null ? '' : Number(valor).toLocaleString('pt-BR',
      { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  // Cada linha tem duas buscas: a principal (tabelas de preço do SGA) e a
  // "Buscar no MV" (catálogo inteiro do MV, inclusive o que não tem preço no
  // convênio). As duas preenchem o MESMO item: descrição, código e valor.
  function wireProc(input) {
    if (!urlProc || !input) return;
    var linha = input.closest('.item');
    var proc = input.closest('.item__proc');
    var hidden = proc.querySelector('[name="item_cd_pro_fat[]"]');
    var buscaMv = proc.querySelector('.js-busca-mv');
    var tipoSel = linha ? linha.querySelector('.js-tipo-item') : null;
    if (linha && tipoSel) linha.setAttribute('data-tipo', tipoSel.value);

    function params(fonte) {
      return function () {
        var c = convenioAtual();
        return (c ? '&convenio=' + encodeURIComponent(c) : '')
             + (tipoSel && tipoSel.value ? '&tipo=' + encodeURIComponent(tipoSel.value) : '')
             + (fonte ? '&fonte=' + fonte : '');
      };
    }
    function format(p) {
      var sub = 'cód. ' + p.codigo + (p.valor != null ? ' · ' + brl(p.valor) : '');
      // O pacote da casa é hospital + honorário; mostrar os dois evita a
      // conferência "por que o total não bate com a tabela".
      if (p.porte) sub += ' + honor. ' + brl(p.porte);
      if (p.aviso) sub += ' · ' + p.aviso;
      return { titulo: p.nome, sub: sub };
    }
    function escolher(p) {
      if (hidden) hidden.value = p.codigo;
      input.value = p.nome;
      if (buscaMv) buscaMv.value = '';
      // Preenche o campo certo conforme o tipo: honorário vai para a coluna
      // Porte / honorário, o resto para o valor unitário. Sempre substitui o
      // preço do item anterior da linha.
      if (linha) {
        var ehHonorario = tipoSel && tipoSel.value === 'honorario';
        preencher(linha.querySelector(ehHonorario ? '.js-porte' : '.js-valor'), p.valor);
        // Pacote traz os dois lados do preço; item sem honorário zera o
        // porte que tinha ficado do item anterior.
        if (!ehHonorario) preencher(linha.querySelector('.js-porte'), p.porte || null);
      }
      recalcular();
    }

    makeTypeahead(input, {
      url: urlProc,
      vazio: 'Nada na tabela do SGA — tente o campo "Buscar no MV"',
      params: params(''),
      format: format,
      onType: function () { if (hidden) hidden.value = ''; },
      onPick: function (p) { escolher(p); }
    });
    if (buscaMv) {
      makeTypeahead(buscaMv, {
        url: urlProc,
        vazio: 'Nada encontrado no MV',
        params: params('mv'),
        format: format,
        onPick: function (p) { escolher(p); }
      });
    }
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
    var buscaMv = linha.querySelector('.js-busca-mv');
    linha.setAttribute('data-tipo', sel.value);
    if (buscaMv) buscaMv.value = '';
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
