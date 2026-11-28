import {createThinkingIndicator} from './thinking-cubes.mjs';

const history = document.querySelector('#conversation');
const motion = matchMedia('(prefers-reduced-motion: reduce)');
const indicator = createThinkingIndicator(document.querySelector('#agent-thinking'));
let scheduled = false;

const wave = document.querySelector('.wave-field');
const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
svg.setAttribute('viewBox','0 0 1440 960');
svg.setAttribute('preserveAspectRatio','xMidYMid slice');
svg.innerHTML = '<defs><linearGradient id="facet" x1="0%" y1="1%" x2="100%" y2="96%"><stop offset="0%" stop-color="#c8e8e9" stop-opacity=".05"/><stop offset="38%" stop-color="#a1b9df" stop-opacity=".24"/><stop offset="67%" stop-color="#e3bfdf" stop-opacity=".30"/><stop offset="100%" stop-color="#ffffff" stop-opacity=".16"/></linearGradient><linearGradient id="edge" x1="0%" y1="0%" x2="100%" y2="100%"><stop offset="0%" stop-color="#537ea9" stop-opacity="0"/><stop offset="46%" stop-color="#7a8eb9" stop-opacity=".34"/><stop offset="100%" stop-color="#b790b1" stop-opacity="0"/></linearGradient></defs>';
for(let band=-7;band<28;band++){
  const y=band*63;
  const boundary=(d)=>`M -90 ${y+d+326} C 290 ${y+d+182}, 555 ${y+d+353}, 845 ${y+d+161} C 1080 ${y+d+4}, 1270 ${y+d-128}, 1530 ${y+d-76}`;
  const facet=document.createElementNS(svg.namespaceURI,'path');
  facet.setAttribute('d',boundary(0)+` L 1530 ${y-45} C 1270 ${y-100},1080 ${y+32},845 ${y+190} C 555 ${y+384},290 ${y+212},-90 ${y+353} Z`);
  facet.setAttribute('fill','url(#facet)');
  const edge=document.createElementNS(svg.namespaceURI,'path');
  edge.setAttribute('d',boundary(1));
  edge.setAttribute('class','wave-edge');
  edge.setAttribute('fill','none');
  edge.setAttribute('stroke','url(#edge)');
  edge.setAttribute('stroke-width','1');
  svg.append(facet,edge);
}
wave.append(svg);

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
  document.body.style.setProperty('--ripple-x', ((x-.5)*22) + 'px');
  document.body.style.setProperty('--ripple-y', ((y-.5)*18) + 'px');
  document.body.style.setProperty('--title-shift', ((x-.5)*5) + 'px');
}, {passive:true});

window.rezonThinking = indicator;
