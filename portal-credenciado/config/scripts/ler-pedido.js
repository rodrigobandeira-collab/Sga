// Lê o pedido já pesquisado. Devolve {pronto, dados}; dados null = o portal não mostra o pedido.
// LER é cópia de _JS_LER (app/utils/medsenior_portal.py); tests/unit/test_medsenior_importar.py cobra que sejam iguais.
({ numero }) => {
  if (window.__sgi_antiga === 1) return { pronto: false }; // ainda é a página anterior
  if (document.readyState === "loading") return { pronto: false }; // tabela ainda chegando: leria pela metade
  const LER =
() => {
  const v = n => { const e = document.querySelector('[name="' + n + '"]'); return e ? (e.value || '').trim() : ''; };
  const txt = e => (e ? e.textContent : '').replace(/ /g, ' ').replace(/\s+/g, ' ').trim();
  const out = {numero: v('num_pedido'), situacao: v('nom_situacao'), data_situacao: v('data_situacao'),
               motivo_situacao: v('nom_situacao_ap'), beneficiario: v('nome_associado_cons'),
               carteira: v('num_associado'), data_solicitacao: v('data_solicitacao'),
               sequencias: [], itens: [], glosas: [], mensagem: ''};
  const tb = document.getElementById('tbTodosProcedimentos');
  if (tb) {
    // Mapeia pelo cabeçalho: a coluna "Prazos de Atendimento" só aparece em alguns pedidos.
    let tipo = null, cab = [];
    const col = (tds, nome) => { const i = cab.findIndex(h => h.startsWith(nome)); return i >= 0 && tds[i] ? txt(tds[i]) : ''; };
    for (const tr of tb.querySelectorAll('tr')) {
      const tds = Array.from(tr.children).filter(c => c.tagName === 'TD');
      if (!tds.length) continue;
      if (tds[0].classList.contains('grid_cabec')) {
        cab = tds.map(txt);
        tipo = cab[0].startsWith('Sequ') ? 'seq' : (/^C.digo/.test(cab[0]) ? 'item' : null);
        continue;
      }
      if (tipo === 'seq') {
        out.sequencias.push({seq: col(tds, 'Sequ'), carater: col(tds, 'Carater'), situacao: col(tds, 'Situa'),
                             critica: col(tds, 'Cr'), data_autorizacao: col(tds, 'Data autoriza'), senha: col(tds, 'Senha')});
      } else if (tipo === 'item') {
        out.itens.push({seq: tr.getAttribute('data-seq') || '', codigo: col(tds, 'C'), descricao: col(tds, 'Descri'),
                        qtd_solicitada: col(tds, 'Qtd. Solicitada') || col(tds, 'Qtd.Solicitada') || txt(tds[2]),
                        qtd_autorizada: col(tds, 'Qtd. Autorizada') || col(tds, 'Qtd.Autorizada') || txt(tds[3]),
                        situacao: col(tds, 'Situa')});
      }
    }
  }
  const xml = document.querySelector('[name="xml_autorizacao_glosa"]');
  if (xml && xml.value) {
    const d = new DOMParser().parseFromString(xml.value, 'text/xml');
    for (const g of d.querySelectorAll('DADOS')) {
      const c = k => { const e = g.querySelector(k); return e ? e.textContent.trim() : ''; };
      out.glosas.push({codigo: c('COD_MOTIVO_GLOSA'), liberacao: c('IND_LIBERACAO'), descricao: c('DESC_MOTIVO_GLOSA'),
                       obs: c('TXT_OBS'), seq: c('NUM_SEQ_PEDIDO'), item: c('NUM_SEQ_ITEM')});
    }
  }
  // Ocorrências do pedido (XML num textarea): é aqui que está a Carta Negativa com a glosa e o motivo.
  out.ocorrencias = [];
  for (const ta of document.querySelectorAll('textarea')) {
    if ((ta.value || '').indexOf('<AUTORIZACAO_OCORRENCIA>') < 0) continue;
    const d = new DOMParser().parseFromString(ta.value, 'text/xml');
    for (const g of d.querySelectorAll('DADOS')) {
      const c = k => { const e = g.querySelector(k); return e ? e.textContent.trim() : ''; };
      out.ocorrencias.push({data: c('DT_OCORRENCIA'), tipo: c('NOM_TIPO_OCORRENCIA'), obs_operadora: c('TXT_OBS_OPERADORA'),
                            obs: c('TXT_OBS'), seq: c('NUM_SEQ_PEDIDO')});
    }
  }
  out.mensagem = Array.from(document.querySelectorAll('[data-notify="message"]')).map(txt).join(' ');
  return out;
};
  const d = LER();
  if (d.mensagem.toLowerCase().includes("não encontrado")) return { pronto: true, dados: null };
  if (d.numero !== numero || !d.situacao || !d.sequencias.length || !d.itens.length) return { pronto: false };
  delete d.beneficiario; // o SGI não precisa, e não deve ficar em arquivo
  delete d.carteira;
  return { pronto: true, dados: d };
}
