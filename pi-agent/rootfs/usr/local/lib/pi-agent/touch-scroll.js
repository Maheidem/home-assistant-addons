// Touch scroll for the ttyd page of the Pi Agent add-on.
// xterm.js scrolls on wheel events only. A swipe in the Android WebView gives touch events, not wheel events.
// This script turns a one-finger vertical swipe into wheel events on the terminal element.
// Then xterm.js does the work: with mouse tracking on (tmux, pi) it sends wheel reports to the program.
// Without mouse tracking (plain bash) it scrolls its own buffer.
(function () {
  // A desktop with a mouse has no touch support: do nothing.
  if (!('ontouchstart' in window) && !navigator.maxTouchPoints) return;
  var STEP = 24;  // pixels of finger move for one wheel step
  var START = 8;  // pixels of move before a touch counts as a swipe
  var box, x0, y0, last, acc, swiping;

  // Pinch zoom stays on. The browser does not pan the terminal, so touchmove can be cancelled.
  var css = document.createElement('style');
  css.textContent = '.xterm{touch-action:pinch-zoom}';
  document.head.appendChild(css);

  document.addEventListener('touchstart', function (e) {
    box = e.touches.length === 1 && e.target.closest ? e.target.closest('.xterm') : null;
    if (!box) return;
    x0 = e.touches[0].clientX; y0 = last = e.touches[0].clientY; acc = 0; swiping = false;
  }, { capture: true, passive: true });

  document.addEventListener('touchmove', function (e) {
    if (!box || e.touches.length !== 1) { box = null; return; }
    var t = e.touches[0];
    if (!swiping) {
      var dx = Math.abs(t.clientX - x0), dy = Math.abs(t.clientY - y0);
      if (dx < START && dy < START) return;
      if (dx > dy) { box = null; return; }  // horizontal move: not ours
      swiping = true;
    }
    e.preventDefault();
    e.stopPropagation();  // xterm.js must not scroll by its own touch code too
    acc += last - t.clientY;  // finger down gives a negative value: older text
    last = t.clientY;
    for (; Math.abs(acc) >= STEP; acc -= Math.sign(acc) * STEP) {
      box.dispatchEvent(new WheelEvent('wheel', {
        bubbles: true, cancelable: true, clientX: t.clientX, clientY: t.clientY,
        deltaMode: 1, deltaY: Math.sign(acc)  // one line step
      }));
    }
  }, { capture: true, passive: false });

  function end() { box = null; }
  document.addEventListener('touchend', end, true);
  document.addEventListener('touchcancel', end, true);
})();
