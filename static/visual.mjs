import {createThinkingIndicator} from './thinking-cubes.mjs';

const history = document.querySelector('#conversation');
const motion = matchMedia('(prefers-reduced-motion: reduce)');
const indicator = createThinkingIndicator(document.querySelector('#agent-thinking'));
let scheduled = false;

function updateHistory() {
  scheduled = false;
  const viewport = history.getBoundingClientRect();
  const middle = viewport.top + viewport.height / 2;
  const atLatest = history.scrollHeight - history.scrollTop <= history.clientHeight + 16;
  for (const turn of history.querySelectorAll('.turn')) {
    const row = turn.getBoundingClientRect();
    const isLatest = atLatest && (turn === history.lastElementChild || turn === history.lastElementChild?.previousElementSibling);
    const isCentered = row.top <= middle && row.bottom >= middle;
    const distance = isLatest || isCentered ? 0 : Math.min(1, Math.abs(row.top + row.height / 2 - middle) / Math.max(1, viewport.height * 0.8));
    const effect = Math.max(0, (distance - 0.3) / 0.7);
    turn.style.setProperty('--thread-blur', (effect * (row.top > middle ? 8 : 3)).toFixed(1) + 'px');
    turn.style.setProperty('--thread-shift', (effect * (turn.classList.contains('user') ? 22 : -22)).toFixed(1) + 'px');
    turn.style.setProperty('--thread-opacity', (1 - effect * 0.44).toFixed(2));
  }
}

function scheduleHistory() {
  if (scheduled) return;
  scheduled = true;
  requestAnimationFrame(updateHistory);
}

history.addEventListener('scroll', scheduleHistory, {passive:true});
new ResizeObserver(scheduleHistory).observe(history);
new MutationObserver(() => {
  const latest = history.lastElementChild;
  if (latest && latest.offsetHeight > history.clientHeight) {
    history.scrollTop += latest.getBoundingClientRect().top - history.getBoundingClientRect().top;
  } else {
    history.scrollTop = history.scrollHeight;
  }
  scheduleHistory();
}).observe(history, {childList:true,subtree:true});

window.addEventListener('pointermove', event => {
  if (event.pointerType !== 'mouse' || motion.matches || document.body.dataset.still === 'true') return;
  const x = event.clientX / innerWidth;
  const y = event.clientY / innerHeight;
  document.body.style.setProperty('--wave-x', (25 + 50 * x) + '%');
  document.body.style.setProperty('--wave-y', (15 + 50 * y) + '%');
  document.body.style.setProperty('--wave-tilt', (111 + 10 * x) + 'deg');
}, {passive:true});

window.rezonThinking = indicator;
