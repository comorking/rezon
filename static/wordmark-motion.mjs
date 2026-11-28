import {letters,view} from './wordmark-data.mjs';

const ns = 'http://www.w3.org/2000/svg';
const node = name => document.createElementNS(ns,name);
const clamp = (value,min,max) => Math.max(min,Math.min(max,value));
const heading = document.querySelector('.intro h1');
const svg = node('svg');
svg.setAttribute('viewBox',`0 0 ${view[0]} ${view[1]}`);
svg.setAttribute('aria-hidden','true');
svg.setAttribute('class','wordmark-outline');

const defs = node('defs');
const spectrum = node('linearGradient');
spectrum.id = 'wordmark-spectrum';
spectrum.setAttribute('gradientUnits','userSpaceOnUse');
spectrum.setAttribute('x2',view[0]);
for (const [offset,color] of [['0%','#476e79'],['43%','#516880'],['71%','#626585'],['100%','#845e82']]) {
  const stop = node('stop');
  stop.setAttribute('offset',offset);
  stop.setAttribute('stop-color',color);
  spectrum.append(stop);
}
defs.append(spectrum);
svg.append(defs);
const paths = letters.map((_,index)=>{
  const path = node('path');
  path.setAttribute('fill','none');
  path.setAttribute('stroke','url(#wordmark-spectrum)');
  path.setAttribute('stroke-width','1');
  path.setAttribute('stroke-linejoin','round');
  path.setAttribute('vector-effect','non-scaling-stroke');
  if(index === letters.length - 1) path.setAttribute('class','wordmark-dot');
  svg.append(path);
  return path;
});
heading.setAttribute('aria-label','РЕЗОН');
heading.replaceChildren(svg);

const motion = matchMedia('(prefers-reduced-motion: reduce)');
const pointer = {x:0,y:0,strength:0,target:0};
let frame = 0;
let impulseAt = -Infinity;
let scrollDirection = 1;
let previousScroll = scrollY;
const enabled = () => !motion.matches && document.body.dataset.still !== 'true';

function draw(time) {
  frame = 0;
  if(!enabled()){pointer.strength=0;pointer.target=0;impulseAt=-Infinity}
  pointer.strength += (pointer.target - pointer.strength) * .19;
  const age = Math.max(0,(time - impulseAt) / 1000);
  const ripple = age < 1.65;
  const active = ripple || pointer.strength > .006;
  letters.forEach((glyph,index)=>{
    const d = glyph.map(([command,...points])=>{
      if(!active)return command+points.join(' ');
      const displaced = [];
      for(let i=0;i<points.length;i+=2){
        const x=points[i],y=points[i+1];
        const dx=pointer.x-x,dy=pointer.y-y;
        const pull=Math.exp(-(dx*dx+dy*dy)/(2*390*390))*pointer.strength*.24;
        const column=scrollDirection>0?x/view[0]:1-x/view[0];
        const front=age*1.05-column;
        const wave=ripple?Math.sin(front*13)*Math.exp(-front*front*12)*Math.exp(-age*.85)*57:0;
        displaced.push((x+clamp(dx*pull,-70,70)).toFixed(1),(y+clamp(dy*pull,-65,65)+wave).toFixed(1));
      }
      return command+displaced.join(' ');
    }).join('');
    paths[index].setAttribute('d',d);
  });
  if(ripple || Math.abs(pointer.target-pointer.strength)>.006)wake();
}

function wake(){if(!frame)frame=requestAnimationFrame(draw)}
function movePointer(event){
  if(!enabled())return;
  const box=svg.getBoundingClientRect();
  pointer.x=(event.clientX-box.left)*view[0]/box.width;
  pointer.y=(event.clientY-box.top)*view[1]/box.height;
  pointer.target=event.clientX>=box.left-75&&event.clientX<=box.right+75&&event.clientY>=box.top-75&&event.clientY<=box.bottom+75?1:0;
  wake();
}
window.addEventListener('pointermove',event=>{
  if(event.pointerType==='mouse')movePointer(event);
},{passive:true});
svg.addEventListener('pointerdown',event=>{
  if(event.pointerType==='mouse'||!enabled())return;
  movePointer(event);
  scrollDirection=pointer.x<view[0]/2?1:-1;
  impulseAt=performance.now();
},{passive:true});
svg.addEventListener('pointermove',event=>{
  if(event.pointerType!=='mouse'&&event.buttons)movePointer(event);
},{passive:true});
function releaseTouch(event){
  if(event.pointerType!=='mouse'){pointer.target=0;wake()}
}
window.addEventListener('pointerup',releaseTouch,{passive:true});
window.addEventListener('pointercancel',releaseTouch,{passive:true});

function scrollImpulse(position) {
  if(!enabled())return;
  const box=svg.getBoundingClientRect();
  if(box.bottom<0 || box.top>innerHeight)return;
  scrollDirection=position>=previousScroll?1:-1;
  previousScroll=position;
  if(performance.now()-impulseAt>190)impulseAt=performance.now();
  wake();
}
window.addEventListener('scroll',()=>scrollImpulse(scrollY),{passive:true});
const conversation=document.querySelector('#conversation');
conversation.addEventListener('scroll',()=>scrollImpulse(conversation.scrollTop),{passive:true});
document.querySelector('#motion').addEventListener('click',wake);
motion.addEventListener('change',wake);
draw(performance.now());
