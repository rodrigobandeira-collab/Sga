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
  var formaEl = document.getElementById('forma_pagamento');
  var descontoSel = document.getElementById('desconto_pct');
  var descEl = document.getElementById('total-desconto');
  var rotuloEl = document.getElementById('total-rotulo');
  var aVista = formaEl ? (formaEl.getAttribute('data-a-vista') || '').toLowerCase().split('|') : [];

  // Desconto só com pagamento à vista: fora dele o campo trava em "Sem desconto"
  // (o servidor confere de novo ao salvar).
  function formaAVista() {
    return !!formaEl && aVista.indexOf(formaEl.value.trim().toLowerCase()) >= 0;
  }
  // Geral particular: desconto avulso (%, valor ou cortesia), com comprovante.
  var tipoGeral = document.getElementById('desconto_tipo');
  var valorGeral = document.getElementById('desconto_valor');
  var campoValor = document.getElementById('campo-desconto-valor');
  var campoAnexo = document.getElementById('campo-desconto-anexo');
  function descontoGeral(total) {
    var tipo = tipoGeral.value;
    campoValor.hidden = !(tipo === 'pct' || tipo === 'valor' || tipo === 'final');
    campoAnexo.hidden = !tipo;
    document.getElementById('desconto-valor-rotulo').textContent = tipo === 'pct' ? 'Percentual do desconto (%)'
      : tipo === 'final' ? 'Valor final que o paciente paga (R$)' : 'Valor do desconto (R$)';
    descontoInvalido = false;
    var r = (function () {
      if (!tipo) return { valor: 0, rotulo: '' };
      if (tipo === 'cortesia') return { valor: total, rotulo: 'cortesia' };
      var n = numero(valorGeral.value);
      if (tipo === 'pct') {
        descontoInvalido = !(n > 0 && n <= 100);
        return descontoInvalido ? { valor: 0, rotulo: '' }
          : { valor: Math.round(total * n) / 100, rotulo: String(n).replace('.', ',') + '%' };
      }
      if (tipo === 'final') {
        descontoInvalido = !(n > 0 && n < total);
        var d = Math.round((total - n) * 100) / 100;
        return descontoInvalido ? { valor: 0, rotulo: '' } : { valor: d, rotulo: brl(d) };
      }
      descontoInvalido = !(n > 0 && n <= total);
      return descontoInvalido ? { valor: 0, rotulo: '' } : { valor: n, rotulo: brl(n) };
    })();
    // Confere na hora o que vai ficar: quanto é o desconto e quanto o paciente paga.
    var ajuda = document.getElementById('desconto-valor-ajuda');
    if (ajuda) {
      ajuda.textContent = (tipo === 'pct' || tipo === 'valor' || tipo === 'final') && r.valor > 0
        ? 'Desconto de ' + brl(r.valor) + ' · o paciente paga ' + brl(total - r.valor) : '';
    }
    return r;
  }
  if (tipoGeral) {
    tipoGeral.addEventListener('change', function () { recalcular(); });
    ['input', 'change'].forEach(function (ev) { valorGeral.addEventListener(ev, function () { recalcular(); }); });
  }

  function descontoAtivo() {
    if (!descontoSel) return 0;
    var pode = formaAVista();
    descontoSel.disabled = !pode;
    if (!pode) descontoSel.value = '';
    // Só números inteiros, até 2 dígitos (o maxlength corta o resto).
    var limpo = String(descontoSel.value || '').replace(/\D/g, '').slice(0, 2);
    if (limpo !== descontoSel.value) descontoSel.value = limpo;
    var pct = parseInt(limpo, 10) || 0;
    // Fora de 1–10% não entra na conta: a barra avisa e o servidor recusa.
    descontoInvalido = pct !== 0 && (pct < 1 || pct > 10);
    descontoSel.classList.toggle('is-erro', descontoInvalido);
    return descontoInvalido ? 0 : pct;
  }
  var descontoInvalido = false;
  if (formaEl) formaEl.addEventListener('change', function () { recalcular(); });
  if (descontoSel) ['input', 'change'].forEach(function (ev) {
    descontoSel.addEventListener(ev, function () { recalcular(); });
  });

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

    // Desconto à vista: o total mostrado (e gravado) é o líquido.
    var pct, desconto, rotuloDesc;
    if (tipoGeral) {
      var dg = descontoGeral(total);
      desconto = dg.valor; rotuloDesc = dg.rotulo; pct = desconto > 0 ? 1 : 0;
    } else {
      pct = descontoAtivo();
      desconto = Math.round(total * pct) / 100;
      rotuloDesc = String(pct).replace('.', ',') + '%';
    }
    var liquido = total - desconto;
    totalEl.textContent = brl(liquido);
    if (descEl) {
      descEl.hidden = !pct;
      descEl.textContent = pct ? brl(total) + ' − ' + rotuloDesc + ' (' + brl(desconto) + ')' : '';
    }
    if (rotuloEl) rotuloEl.textContent = pct ? 'Total com desconto' : 'Total geral';
    total = liquido;
    if (contadorItens) {
      var n = corpo.querySelectorAll('.item').length;
      contadorItens.textContent = n + (n === 1 ? ' item' : ' itens');
    }

    var faltas = [];
    if (!document.getElementById('nm_paciente').value.trim()) faltas.push('nome do paciente');
    if (!validos) faltas.push('pelo menos um item com procedimento e valor');
    if (descontoInvalido) faltas.push(tipoGeral ? 'valor do desconto' : 'desconto de 1% a 10%');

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

  // Cada linha tem duas buscas: a principal (tabelas de preço do SGI) e a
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
             + (fonte ? '&fonte=' + fonte : '')
             + (corpo.getAttribute('data-geral') === '1' ? '&geral=1' : '');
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
      // Item achado no outro tipo (pacote × procedimento): a linha passa a ser desse tipo.
      if (p.tipo && tipoSel && tipoSel.value !== p.tipo && tipoSel.querySelector('option[value="' + p.tipo + '"]')) {
        tipoSel.value = p.tipo;
        if (linha) linha.setAttribute('data-tipo', p.tipo);
      }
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
      vazio: corpo.getAttribute('data-geral') === '1' ? 'Nada encontrado no MV'
                                                       : 'Nada na tabela do SGI — tente o campo "Buscar no MV"',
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
      return;
    }
    // Item digitado sem escolher na lista fica sem código (o MV recusa ao salvar).
    var semCodigo = Array.prototype.filter.call(corpo.querySelectorAll('.item'), function (l) {
      var txt = l.querySelector('[name="item_pro_fat[]"]').value.trim();
      var cod = (l.querySelector('[name="item_cd_pro_fat[]"]') || {}).value || '';
      return txt && !cod.trim() && !/^[0-9]{1,8}(\s|$)/.test(txt);
    });
    if (semCodigo.length) {
      ev.preventDefault();
      var inp = semCodigo[0].querySelector('[name="item_pro_fat[]"]');
      statusEl.textContent = 'O item "' + inp.value.trim().slice(0, 60) + '" não foi escolhido na lista: busque e clique no procedimento para ele ter o código do MV.';
      inp.focus();
      return;
    }
    avisarPendentes(ev, nome);
  });

  /* --- orçamento NOVO para paciente que já tem outro em aberto --- */
  var dlg = document.getElementById('dlg-pendentes');
  var confirmar = document.getElementById('confirmar_pendente');
  var ultimoBotao = null;

  function esc(t) {
    return String(t == null ? '' : t).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function enviar() {
    confirmar.value = '1';
    // Reenvia pelo mesmo botão (Salvar ou Gerar PDF), para a "acao" ir junto.
    if (form.requestSubmit) form.requestSubmit(ultimoBotao || undefined); else form.submit();
  }

  function avisarPendentes(ev, nome) {
    var edicao = (form.querySelector('[name="cd_orcamento"]').value || '').trim();
    if (!dlg || !confirmar || edicao || confirmar.value === '1') return;
    // Botão "Continuar" do aviso que o servidor mostrou: já é a confirmação.
    if (ev.submitter && ev.submitter.name === 'confirmar_pendente') return;
    ev.preventDefault();
    ultimoBotao = ev.submitter || null;
    var url = dlg.getAttribute('data-url') + '?cd_paciente=' +
      encodeURIComponent(document.getElementById('cd_paciente').value || '') +
      '&nome=' + encodeURIComponent(nome);
    fetch(url, { credentials: 'same-origin' })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        var lista = (d && d.orcamentos) || [];
        if (!lista.length) { enviar(); return; }
        document.getElementById('dlg-pendentes-lista').innerHTML = lista.map(function (p) {
          var acao = p.url_editar
            ? '<a class="btn btn--sm" href="' + esc(p.url_editar) + '">Editar nº ' + esc(p.numero) + '</a>'
            : '<a class="btn btn--sm" href="' + esc(p.url_ver) + '" target="_blank" rel="noopener">Ver nº ' + esc(p.numero) + '</a>';
          return '<li><span class="mono">Nº ' + esc(p.numero) + '</span> · ' + esc(p.data) +
            ' · <strong class="mono">' + esc(p.total_fmt) + '</strong>' +
            (p.forma ? ' · ' + esc(p.forma) : '') + ' · válido até ' + esc(p.validade || '—') +
            (p.criado_por ? ' · por ' + esc(p.criado_por) : '') + ' ' + acao + '</li>';
        }).join('');
        dlg.showModal();
      })
      // Sem conseguir checar, segue: o servidor confere de novo ao salvar.
      .catch(function () { enviar(); });
  }

  if (dlg) {
    document.getElementById('dlg-pendentes-voltar').addEventListener('click', function () { dlg.close(); });
    document.getElementById('dlg-pendentes-continuar').addEventListener('click', function () {
      dlg.close();
      enviar();
    });
  }

  // Comprovante do desconto (Geral): Ctrl+V cola o print direto no anexo, sem
  // salvar arquivo antes. Vale em qualquer lugar da tela enquanto o campo está
  // aberto; texto colado num campo segue normal (só arquivo vira anexo).
  (function () {
    var campo = document.getElementById('campo-desconto-anexo');
    var input = document.getElementById('desconto_anexo');
    if (!campo || !input) return;
    var zona = document.getElementById('desconto-colar');
    var vazio = document.getElementById('desconto-colar-vazio');
    var previa = document.getElementById('desconto-colar-previa');
    var img = document.getElementById('desconto-colar-img');
    var nome = document.getElementById('desconto-colar-nome');
    var url = null;
    function mostrar() {
      var f = input.files && input.files[0];
      if (url) { URL.revokeObjectURL(url); url = null; }
      vazio.hidden = !!f; previa.hidden = !f;
      if (!f) return;
      nome.textContent = f.name + ' · ' + Math.max(1, Math.round(f.size / 1024)) + ' KB';
      if (/^image\//.test(f.type)) { url = URL.createObjectURL(f); img.src = url; img.hidden = false; }
      else { img.hidden = true; img.removeAttribute('src'); }
    }
    function anexar(f) {
      if (!f) return false;
      if (!/^image\//.test(f.type) && f.type !== 'application/pdf') return false;
      var ext = f.type === 'application/pdf' ? 'pdf' : (f.type.split('/')[1] || 'png').replace('jpeg', 'jpg');
      var d = new Date(), p2 = function (n) { return String(n).padStart(2, '0'); };
      var nm = f.name && f.name !== 'image.png' ? f.name
        : 'print-desconto-' + d.getFullYear() + p2(d.getMonth() + 1) + p2(d.getDate()) + '-' + p2(d.getHours()) + p2(d.getMinutes()) + p2(d.getSeconds()) + '.' + ext;
      var dt = new DataTransfer();
      dt.items.add(new File([f], nm, { type: f.type }));
      input.files = dt.files;
      mostrar();
      zona.classList.add('colar-anexo--ok');
      return true;
    }
    document.addEventListener('paste', function (e) {
      if (campo.hidden || !e.clipboardData) return;
      var arq = Array.prototype.find.call(e.clipboardData.files || [], function (f) {
        return /^image\//.test(f.type) || f.type === 'application/pdf';
      });
      if (!arq) return;               // texto: deixa colar no campo
      e.preventDefault();
      anexar(arq);
    });
    zona.addEventListener('click', function (e) { if (e.target.tagName !== 'BUTTON' && e.target.tagName !== 'LABEL') zona.focus(); });
    zona.addEventListener('dragover', function (e) { e.preventDefault(); zona.classList.add('colar-anexo--sobre'); });
    zona.addEventListener('dragleave', function () { zona.classList.remove('colar-anexo--sobre'); });
    zona.addEventListener('drop', function (e) {
      e.preventDefault(); zona.classList.remove('colar-anexo--sobre');
      anexar(e.dataTransfer.files && e.dataTransfer.files[0]);
    });
    input.addEventListener('change', mostrar);
    document.getElementById('desconto-colar-tirar').addEventListener('click', function () {
      input.value = ''; zona.classList.remove('colar-anexo--ok'); mostrar();
    });
  })();

  recalcular();
})();
