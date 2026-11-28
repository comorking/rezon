import {createThinkingIndicator} from './thinking-cubes.mjs';

const history = document.querySelector('#conversation');
const motion = matchMedia('(prefers-reduced-motion: reduce)');
const indicator = createThinkingIndicator(document.querySelector('#agent-thinking'));
let scheduled = false;

function updateHistory() {
  scheduled = false;
  const middle = innerHeight / 2;
  const turns = history.querySelectorAll('.turn');
  for (const turn of turns) {
    const row = turn.getBoundingClientRect();
    const isLatest = turn === turns[turns.length-1] || turn === turns[turns.length-2];
    const isCentered = row.top <= middle && row.bottom >= middle;
    const distance = isLatest || isCentered ? 0 : Math.min(1, Math.abs(row.top + row.height / 2 - middle) / Math.max(1, middle));
    const effect = Math.max(0, (distance - 0.3) / 0.7);
    turn.style.setProperty('--thread-blur', (effect * (row.top > middle ? 8 : 3)).toFixed(1) + 'px');
    turn.style.setProperty('--thread-shift', (effect * (turn.classList.contains('user') ? 8 : -8)).toFixed(1) + 'px');
    turn.style.setProperty('--thread-opacity', (1 - effect * 0.44).toFixed(2));
  }
}

function scheduleHistory() {
  if (scheduled) return;
  scheduled = true;
  requestAnimationFrame(updateHistory);
}

window.addEventListener('scroll', scheduleHistory, {passive:true});
new ResizeObserver(scheduleHistory).observe(history);
new MutationObserver(scheduleHistory).observe(history, {childList:true,subtree:true});

let waveFrame = 0;
let pointerX = .5;
let pointerY = .36;
function moveLight(event) {
  if (motion.matches || document.body.dataset.still === 'true') return;
  pointerX = Math.max(0,Math.min(1,event.clientX / innerWidth));
  pointerY = Math.max(0,Math.min(1,event.clientY / innerHeight));
  if (waveFrame) return;
  waveFrame = requestAnimationFrame(() => {
    waveFrame = 0;
    const style = document.body.style;
    style.setProperty('--wave-x', (10 + 80 * pointerX) + '%');
    style.setProperty('--wave-y', (10 + 80 * pointerY) + '%');
    style.setProperty('--wave-tilt', (113 + 6 * pointerX) + 'deg');
    style.setProperty('--wave-offset', (-16 + 16 * pointerX) + 'px');
  });
}
window.addEventListener('pointermove',moveLight,{passive:true});
window.addEventListener('pointerdown',moveLight,{passive:true});

window.rezonThinking = indicator;
