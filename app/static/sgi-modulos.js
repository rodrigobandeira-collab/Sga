/* Menu de módulos: atalho para os outros sistemas do hospital (SGI, SGI Saúde Integrada, RH, Notas fiscais, Repasse, BI).
 *
 * O MESMO arquivo (e o sgi-modulos.css e o sgi_modulos.py) fica em cada sistema: SGI (Cirurgia), SGI Saúde Integrada,
 * RH, Consulta NF e Repasse Médico. Quem muda a lista muda nos cinco (cópia idêntica).
 * O servidor de cada sistema põe a tag antes do </body> só para a equipe logada (sgi_modulos.py):
 *   <script src=".../sgi-modulos.js" data-atual="rh" data-alvo="#appNavbar .navbar-brand|depois" defer></script>
 * data-alvo: lugares onde o botão entra, "seletor|modo" separados por ";" (o primeiro visível ganha);
 * modo = inicio | fim | antes | depois. Nenhum visível: botão flutuante no canto.
 * data-ir: rota /sso/ir/ deste sistema: o clique passa por ela e entra no outro com a conta da pessoa (sgi_modulos.py),
 * na mesma aba. Sem data-ir, o link vai direto para o endereço do sistema. */
(function () {
  'use strict';
  var eu = document.currentScript;
  if (!eu || document.getElementById('sgi-mod-btn')) return;

  var MODULOS = [
    { id: 'sgi', nome: 'SGI', desc: 'Cirurgias, OPME e agendamentos', sigla: 'SGI', cor: '#1f5fbf',
      url: 'https://agendamento.maxdayhospital.com/' },
    { id: 'sgi-saude', nome: 'SGI Saúde Integrada', desc: 'Agenda, recepção, caixa e faturamento do MV', sigla: 'SI', cor: '#0f8a7e',
      url: 'https://agendamento.maxdayhospital.com/max/' },
    { id: 'rh', nome: 'RH', desc: 'Colaboradores, folha e benefícios', sigla: 'RH', cor: '#7a3fb8',
      url: 'https://rh.maxdayhospital.com/login/rh' },
    { id: 'nf', nome: 'Notas fiscais', desc: 'Notas recebidas, aprovação e crédito', sigla: 'NF', cor: '#c2620a',
      url: 'http://192.168.1.90:5004/', obs: 'Só na rede do hospital' },
    { id: 'repasse', nome: 'Repasse Médico', desc: 'Repasse, notas e pagamentos dos médicos', sigla: 'RM', cor: '#b8324a',
      url: 'https://medicos.maxdayhospital.com/' },
    { id: 'bi', nome: 'BI', desc: 'Painéis e indicadores (Metabase)', sigla: 'BI', cor: '#2f6f3e',
      url: 'http://192.168.1.11:3021/', obs: 'Só na rede do hospital' }
  ];
  var atual = eu.getAttribute('data-atual') || '';
  var ir = eu.getAttribute('data-ir') || '';

  function el(tag, cls, txt) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (txt) e.textContent = txt;
    return e;
  }

  function icone() {  // grade 3x3, sem depender da biblioteca de ícones de cada sistema
    var ns = 'http://www.w3.org/2000/svg', svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('width', '16');
    svg.setAttribute('height', '16');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('focusable', 'false');
    [4, 12, 20].forEach(function (y) {
      [4, 12, 20].forEach(function (x) {
        var c = document.createElementNS(ns, 'circle');
        c.setAttribute('cx', x); c.setAttribute('cy', y); c.setAttribute('r', '2.2'); c.setAttribute('fill', 'currentColor');
        svg.appendChild(c);
      });
    });
    return svg;
  }

  function visivel(n) {
    if (!n || !n.getClientRects().length) return false;
    var s = getComputedStyle(n);
    return s.visibility !== 'hidden' && s.display !== 'none';
  }

  // ---------------------------------------------------------------- botão
  var btn = el('button', 'sgi-mod-btn');
  btn.type = 'button';
  btn.id = 'sgi-mod-btn';
  btn.setAttribute('aria-haspopup', 'true');
  btn.setAttribute('aria-expanded', 'false');
  btn.setAttribute('aria-controls', 'sgi-mod-painel');
  btn.title = 'Outros sistemas do hospital';
  btn.appendChild(icone());
  btn.appendChild(el('span', 'sgi-mod-btn-txt', 'Módulos'));

  // ---------------------------------------------------------------- painel
  var painel = el('div', 'sgi-mod-painel');
  painel.id = 'sgi-mod-painel';
  painel.hidden = true;
  painel.setAttribute('role', 'dialog');
  painel.setAttribute('aria-label', 'Sistemas do hospital');
  painel.appendChild(el('p', 'sgi-mod-tit', 'Sistemas do hospital'));
  var lista = el('ul', 'sgi-mod-lista');
  MODULOS.forEach(function (m) {
    var li = el('li'), aqui = m.id === atual;
    var a = el(aqui ? 'span' : 'a', 'sgi-mod-item' + (aqui ? ' aqui' : ''));
    if (!aqui) {
      a.href = ir ? ir + encodeURIComponent(m.id) : m.url;
      a.title = 'Ir para ' + m.nome;
    } else {
      a.setAttribute('aria-current', 'page');
    }
    var selo = el('span', 'sgi-mod-selo', m.sigla);
    selo.style.background = m.cor;
    selo.setAttribute('aria-hidden', 'true');
    var txt = el('span', 'sgi-mod-txt');
    txt.appendChild(el('b', '', m.nome));
    txt.appendChild(el('span', '', m.desc));
    if (m.obs) txt.appendChild(el('small', '', m.obs));
    a.appendChild(selo);
    a.appendChild(txt);
    if (aqui) a.appendChild(el('em', 'sgi-mod-aqui', 'Você está aqui'));
    else {
      var seta = el('em', 'sgi-mod-nova', '\u203a');
      seta.setAttribute('aria-hidden', 'true');
      a.appendChild(seta);
    }
    li.appendChild(a);
    lista.appendChild(li);
  });
  painel.appendChild(lista);
  painel.appendChild(el('p', 'sgi-mod-rod', ir ? 'Você entra com a sua conta de cada sistema.' : 'Cada sistema pede o próprio login.'));

  // ---------------------------------------------------------------- onde o botão entra
  function montar() {
    var alvos = (eu.getAttribute('data-alvo') || '').split(';'), feito = false;
    for (var i = 0; i < alvos.length && !feito; i++) {
      var p = alvos[i].split('|'), sel = (p[0] || '').trim(), modo = (p[1] || 'fim').trim();
      if (!sel) continue;
      var n;
      try { n = document.querySelector(sel); } catch (e) { n = null; }
      if (!n) continue;
      var pai = (modo === 'antes' || modo === 'depois') ? n.parentNode : n;
      if (!visivel(pai)) continue;
      if (modo === 'inicio') n.insertBefore(btn, n.firstChild);
      else if (modo === 'antes') n.parentNode.insertBefore(btn, n);
      else if (modo === 'depois') n.parentNode.insertBefore(btn, n.nextSibling);
      else n.appendChild(btn);
      btn.classList.add('sgi-mod-' + modo);
      feito = true;
    }
    if (!feito) {
      btn.classList.add('sgi-mod-flutua');
      document.body.appendChild(btn);
    }
    document.body.appendChild(painel);
  }

  function posicionar() {
    var r = btn.getBoundingClientRect(), w = Math.min(340, innerWidth - 16);
    painel.style.width = w + 'px';
    var x = Math.min(Math.max(8, r.left), innerWidth - w - 8);
    var h = painel.offsetHeight, y = r.bottom + 6;
    if (y + h > innerHeight - 8 && r.top - h - 6 > 8) y = r.top - h - 6;  // sem espaço embaixo: abre para cima
    painel.style.left = x + 'px';
    painel.style.top = Math.max(8, y) + 'px';
  }

  function abrir(teclado) {
    painel.hidden = false;
    btn.setAttribute('aria-expanded', 'true');
    posicionar();
    var p = painel.querySelector('a.sgi-mod-item');
    if (p && teclado) p.focus();  // pelo teclado (Enter/espaço) o foco vai para a lista; no clique do mouse, não
  }

  function fechar(voltar) {
    if (painel.hidden) return;
    painel.hidden = true;
    btn.setAttribute('aria-expanded', 'false');
    if (voltar) btn.focus();
  }

  btn.addEventListener('click', function (e) {
    e.preventDefault();
    e.stopPropagation();
    if (painel.hidden) abrir(e.detail === 0); else fechar(false);
  });
  document.addEventListener('click', function (e) {
    if (!painel.hidden && !painel.contains(e.target) && e.target !== btn) fechar(false);
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && !painel.hidden) fechar(true);
  });
  painel.addEventListener('keydown', function (e) {  // setas andam pela lista
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    var itens = [].slice.call(painel.querySelectorAll('a.sgi-mod-item')), i = itens.indexOf(document.activeElement);
    if (!itens.length) return;
    e.preventDefault();
    i = e.key === 'ArrowDown' ? (i + 1) % itens.length : (i - 1 + itens.length) % itens.length;
    itens[i].focus();
  });
  addEventListener('resize', function () { if (!painel.hidden) posicionar(); });
  addEventListener('scroll', function () { if (!painel.hidden) posicionar(); }, true);
  painel.addEventListener('click', function (e) {  // mostra que está indo (a outra tela pode levar alguns segundos)
    var a = e.target.closest && e.target.closest('a.sgi-mod-item');
    if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
    a.classList.add('indo');
    var s = a.querySelector('.sgi-mod-nova');
    if (s) s.textContent = 'Abrindo…';
  });

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', montar);
  else montar();
})();
