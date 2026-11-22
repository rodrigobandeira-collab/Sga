/* Configurações › Tratamento ocular — incluir, editar e ligar/desligar os
   procedimentos que vão para a Quimio ocular. Mesmo jeito dos Convênios: a
   chave só muda depois que o servidor confirma. */
(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const form = $('toForm');
  if (!form) return;
  const avisar = (m) => (window.avisar || window.alert)(m);

  async function postar(url, corpo) {
    const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                 body: JSON.stringify(corpo) });
    const dados = await r.json().catch(() => ({}));
    if (!r.ok || !dados.success) throw new Error(dados.error || ('HTTP ' + r.status));
    return dados;
  }

  function preencher(d) {
    $('toPid').value = d.pid || '';
    $('toTuss').value = d.tuss || '';
    $('toRotulo').value = d.rotulo || '';
    $('toMed').value = d.med || '';
    $('toFormTitulo').textContent = d.editando ? 'Editar procedimento ' + d.pid : 'Incluir procedimento';
  }
  function limpar() { $('toBusca').value = ''; preencher({}); }
  $('toLimpar').addEventListener('click', limpar);

  // Busca no catálogo de cirurgias do MV: traz o código da cirurgia e o TUSS
  // (CD_PRO_FAT) juntos — são os dois que o sistema precisa reconhecer.
  const busca = $('toBusca'), lista = $('toLista');
  let espera = null;
  busca.addEventListener('input', () => {
    clearTimeout(espera);
    const q = busca.value.trim();
    if (q.length < 3) { lista.hidden = true; return; }
    espera = setTimeout(async () => {
      try {
        const itens = await (await fetch('/buscar_cirurgia?q=' + encodeURIComponent(q))).json();
        lista.innerHTML = '';
        if (!itens.length) {
          lista.innerHTML = '<li><small>Nada encontrado</small></li>';
        }
        itens.forEach((it) => {
          const li = document.createElement('li');
          const nome = document.createElement('span');
          nome.textContent = it.ProcedimentoNome || '';
          const sub = document.createElement('small');
          sub.textContent = 'cirurgia ' + it.ProcedimentoID + (it.CodigoFaturamento ? ' · TUSS ' + it.CodigoFaturamento : '');
          li.append(nome, sub);
          li.addEventListener('click', () => {
            busca.value = it.ProcedimentoNome || '';
            preencher({ pid: it.ProcedimentoID, tuss: it.CodigoFaturamento,
                        rotulo: $('toRotulo').value || it.ProcedimentoNome });
            lista.hidden = true;
          });
          lista.appendChild(li);
        });
        lista.hidden = false;
      } catch (e) { lista.hidden = true; }
    }, 300);
  });
  document.addEventListener('click', (ev) => { if (!ev.target.closest('.to-ac')) lista.hidden = true; });

  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    try {
      await postar('/configuracoes/tratamento_ocular/salvar', {
        procedimento_id: $('toPid').value, tuss: $('toTuss').value,
        rotulo: $('toRotulo').value, medicamento: $('toMed').value,
      });
      location.reload();
    } catch (e) { avisar('Não foi possível salvar: ' + e.message); }
  });

  const tabela = $('toTabela');
  if (!tabela) return;
  tabela.addEventListener('click', (ev) => {
    const b = ev.target.closest('.to-editar');
    if (!b) return;
    const l = b.closest('.cv-linha');
    busca.value = '';
    preencher({ pid: l.dataset.pid, tuss: l.dataset.tuss, rotulo: l.dataset.rotulo,
                med: l.dataset.med, editando: true });
    form.scrollIntoView({ behavior: 'smooth', block: 'start' });
    $('toTuss').focus();
  });
  tabela.addEventListener('change', async (ev) => {
    const check = ev.target.closest('.to-check');
    if (!check) return;
    const linha = check.closest('.cv-linha');
    const desejado = check.checked;
    check.disabled = true;
    try {
      const d = await postar('/configuracoes/tratamento_ocular/alternar',
                             { procedimento_id: linha.dataset.pid, ativo: desejado });
      check.checked = !!d.ativo;
      linha.classList.toggle('cv-linha--off', !d.ativo);
    } catch (e) {
      check.checked = !desejado;
      avisar('Não foi possível gravar: ' + e.message);
    } finally { check.disabled = false; }
  });
})();
