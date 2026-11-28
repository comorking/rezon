const cubes = [
  ['01_razmyshlyayu', 'Размышляю…'],
  ['02_dumayu', 'Думаю…'],
  ['03_proveryayu', 'Проверяю…'],
  ['04_pomogayu', 'Помогаю…'],
  ['05_utochnyayu', 'Уточняю…'],
];
const errorCube = ['06_error', 'Провал 404'];

export function createThinkingIndicator(host, {
  assetBaseUrl = new URL('./assets/', import.meta.url),
  timeoutMs = 0,
} = {}) {
  if (!Number.isFinite(timeoutMs) || timeoutMs < 0) throw new RangeError('Invalid timeoutMs');
  const dir = new URL(String(assetBaseUrl), import.meta.url);
  if (!dir.pathname.endsWith('/')) dir.pathname += '/';
  const image = host.ownerDocument.createElement('img');
  image.width = 288;
  image.height = 288;
  image.decoding = 'async';
  image.className = 'thinking-cube__image';
  host.classList.add('thinking-cube');
  host.setAttribute('role', 'status');
  host.setAttribute('aria-live', 'polite');
  host.replaceChildren(image);
  const motion = globalThis.matchMedia?.('(prefers-reduced-motion: reduce)');
  let counter = 0;
  let requestId = null;
  let nextCube = 0;
  let displayed = null;
  let timer;
  let destroyed = false;

  function paint() {
    if (!displayed) return;
    const [file, label] = displayed;
    const ending = motion?.matches ? '_poster.webp' : '.webp';
    image.src = new URL(file + ending, dir).href;
    image.alt = label;
  }

  function hide() {
    clearTimeout(timer);
    timer = undefined;
    requestId = null;
    displayed = null;
    host.hidden = true;
    host.dataset.state = 'idle';
    image.removeAttribute('src');
    image.alt = '';
  }

  function fail(id) {
    if (destroyed || requestId === null || id !== requestId) return false;
    clearTimeout(timer);
    timer = undefined;
    displayed = errorCube;
    host.dataset.state = 'error';
    paint();
    return true;
  }

  motion?.addEventListener?.('change', paint);
  hide();
  return {
    beginRequest() {
      if (destroyed) throw new Error('Thinking indicator was destroyed');
      clearTimeout(timer);
      const id = ++counter;
      requestId = id;
      displayed = cubes[nextCube];
      nextCube = (nextCube + 1) % cubes.length;
      host.hidden = false;
      host.dataset.state = 'thinking';
      paint();
      if (timeoutMs > 0) timer = setTimeout(() => fail(id), timeoutMs);
      return id;
    },
    finish(id) {
      if (destroyed || requestId === null || id !== requestId) return false;
      hide();
      return true;
    },
    fail,
    destroy() {
      if (destroyed) return;
      hide();
      motion?.removeEventListener?.('change', paint);
      host.replaceChildren();
      destroyed = true;
    },
  };
}
