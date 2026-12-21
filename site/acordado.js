/* Anti-repouso das TVs (21/12/2026): um vídeo de verdade tocando sem parar atrás da tela.
   A TV só deixa de entrar em repouso quando vê vídeo tocando. Antes era o NoSleep.js, mas nos navegadores que
   têm "wakeLock" ele não toca vídeo nenhum (só pede o wakeLock, que o sistema da TV ignora) — e a TV dormia.
   Aqui: vídeo escuro de 20 s em repetição, mudo, em tela cheia atrás do conteúdo, conferido a cada 15 s
   (se parou, toca de novo) + wakeLock quando existir. Se a TV exigir um toque para tocar vídeo, o 1º OK do
   controle já liga. Basta incluir <script src="acordado.js"></script> na página. */
(function () {
  if (window.__acordado) return;
  window.__acordado = true;

  function montar() {
    var v = document.createElement('video');
    v.id = 'acordado';
    v.muted = true; v.defaultMuted = true; v.loop = true; v.autoplay = true; v.playsInline = true;
    ['muted', 'loop', 'autoplay', 'playsinline', 'webkit-playsinline'].forEach(function (a) { v.setAttribute(a, ''); });
    v.setAttribute('aria-hidden', 'true'); v.tabIndex = -1;
    // tela cheia, atrás de tudo e sem receber clique (algumas TVs não contam vídeo minúsculo ou fora da tela)
    v.style.cssText = 'position:fixed;inset:0;width:100vw;height:100vh;object-fit:cover;z-index:-1;pointer-events:none;background:#0b0b0b';
    [['acordado.mp4', 'video/mp4'], ['acordado.webm', 'video/webm']].forEach(function (s) {
      var e = document.createElement('source'); e.src = s[0]; e.type = s[1]; v.appendChild(e);
    });
    document.body.insertBefore(v, document.body.firstChild);

    function toca() {
      if (!v.paused && !v.ended) return;
      try { var p = v.play(); if (p && p.catch) p.catch(function () {}); } catch (e) {}
    }
    var trava = null;
    function pedeTrava() {
      if (!('wakeLock' in navigator) || document.visibilityState !== 'visible' || trava) return;
      navigator.wakeLock.request('screen').then(function (t) {
        trava = t; t.addEventListener('release', function () { trava = null; });
      }).catch(function () {});
    }
    function tudo() { toca(); pedeTrava(); }

    v.addEventListener('pause', function () { setTimeout(toca, 1000); });
    v.addEventListener('ended', toca);
    v.addEventListener('stalled', function () { try { v.load(); } catch (e) {} toca(); });
    ['keydown', 'click', 'touchstart', 'pointerdown'].forEach(function (ev) { document.addEventListener(ev, tudo, true); });
    document.addEventListener('visibilitychange', function () { if (document.visibilityState === 'visible') tudo(); });
    setInterval(tudo, 15000);
    tudo();
  }

  if (document.body) montar();
  else document.addEventListener('DOMContentLoaded', montar);
})();
