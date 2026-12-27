/* Glint: glass controls catch the light where the pointer is. CSS draws a soft radial highlight
   (::after, under the label) at --gx/--gy; this only feeds it the pointer position, once per frame. */
const GLINT = ".btn,.card,.lchip,.check-grid label,.plan-pill,.gs-main,.mode-seg";

function initGlint() {
  let el = null,
    x = 0,
    y = 0,
    raf = 0;
  const paint = () => {
    raf = 0;
    if (!el || !el.isConnected) return;
    const r = el.getBoundingClientRect();
    el.style.setProperty("--gx", (x - r.left).toFixed(1) + "px");
    el.style.setProperty("--gy", (y - r.top).toFixed(1) + "px");
  };
  const track = (e) => {
    const t = e.target instanceof Element ? e.target.closest(GLINT) : null;
    if (!t) return;
    el = t;
    x = e.clientX;
    y = e.clientY;
    if (!raf) raf = requestAnimationFrame(paint);
  };
  document.addEventListener("pointermove", track, { passive: true });
  document.addEventListener("pointerdown", track, { passive: true });
}

export { initGlint };
