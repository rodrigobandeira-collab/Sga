/* Painel por etapa: recolher filtros e tela cheia só dos cards. */
(function () {
  var filtros = document.getElementById('filtros');
  var toggle = document.getElementById('toggle-filtros');
  if (toggle && filtros) {
    toggle.addEventListener('click', function () {
      var oculto = filtros.hasAttribute('hidden');
      if (oculto) { filtros.removeAttribute('hidden'); toggle.textContent = 'Ocultar filtros'; }
      else { filtros.setAttribute('hidden', ''); toggle.textContent = 'Filtros'; }
    });
  }

  var etapas = document.getElementById('etapas');
  var abrir = document.getElementById('btn-fullscreen');
  var sair = document.getElementById('btn-sair-fullscreen');
  if (!etapas || !abrir) return;

  function entrar() {
    document.body.classList.add('is-fullpanel');
    if (document.documentElement.requestFullscreen) {
      document.documentElement.requestFullscreen().catch(function () {});
    }
  }
  function fechar() {
    document.body.classList.remove('is-fullpanel');
    if (document.fullscreenElement && document.exitFullscreen) {
      document.exitFullscreen().catch(function () {});
    }
  }

  abrir.addEventListener('click', entrar);
  if (sair) sair.addEventListener('click', fechar);
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') fechar();
  });
  document.addEventListener('fullscreenchange', function () {
    if (!document.fullscreenElement) document.body.classList.remove('is-fullpanel');
  });
})();
