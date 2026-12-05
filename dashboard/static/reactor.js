/* FRIDAY Atelier aperture. Public state/level/fps API shared by all devices. */
(function(){'use strict';
 window.FridayReactor=function(canvas,opts={}){
  const ctx=canvas.getContext('2d');
  const api={state:'idle',level:0,name:opts.name||'',fps:opts.fps||0,paused:false};
  const reduced=window.matchMedia('(prefers-reduced-motion: reduce)');
  let t=0,last=performance.now(),drawn=0,amp=0;
  function frame(now){
   requestAnimationFrame(frame);
   const cap=api.fps||(reduced.matches?12:opts.small?24:40);
   if(api.paused||document.hidden||now-drawn<1000/cap-1)return;
   drawn=now;const dt=Math.min(.1,Math.max(0,(now-last)/1000));last=now;
   const asleep=['sleeping','offline'].includes(api.state);
   if(!reduced.matches)t+=dt*(asleep?.12:api.state==='thinking'?.7:.3);
   amp+=((api.state==='speaking'?Math.max(0,Math.min(1,api.level)):.02)-amp)*.2;
   const dpr=Math.min(devicePixelRatio||1,opts.small?1.5:2);
   const w=Math.max(1,Math.round(canvas.clientWidth*dpr)),h=Math.max(1,Math.round(canvas.clientHeight*dpr));
   if(canvas.width!==w||canvas.height!==h){canvas.width=w;canvas.height=h;}
   ctx.clearRect(0,0,w,h);const x=w/2,y=h*.46,r=Math.min(w,h)*.34;
   const css=getComputedStyle(document.documentElement),gold=css.getPropertyValue('--pri').trim()||'#d8bd91',ivory=css.getPropertyValue('--text').trim()||'#f2ede5';
   const halo=ctx.createRadialGradient(x,y,0,x,y,r*1.35);halo.addColorStop(0,gold+'18');halo.addColorStop(1,gold+'00');
   ctx.fillStyle=halo;ctx.fillRect(0,0,w,h);ctx.lineWidth=Math.max(.8,dpr*.7);
   for(let band=0;band<5;band++){
    const spread=.11*band,sway=Math.sin(t*.2+band*.18)*(.08+amp*.08);
    ctx.beginPath();ctx.moveTo(x+r*.1,y+r*.8);
    ctx.bezierCurveTo(x-r*(1.1-spread),y+r*.1,x-r*(.9-spread),y-r*(.7+sway),x+r*.05,y-r*.8);
    ctx.bezierCurveTo(x+r*(1-spread),y-r*.7,x+r*(.9-spread),y+r*.2,x-r*.1,y+r*.75);
    ctx.bezierCurveTo(x+r*(.55-spread*.2),y+r*.3,x-r*.55,y-r*.2,x+r*.05,y-r*.8);
    ctx.globalAlpha=(.35+band*.1)*(asleep?.35:1);ctx.strokeStyle=band%2?gold:ivory;ctx.stroke();
   }
   ctx.globalAlpha=1;
   if(api.name){ctx.font=`500 ${Math.max(10,r*.1)}px system-ui`;ctx.textAlign='center';ctx.fillText(api.name,x,y+r*1.35);}
  }
  requestAnimationFrame(frame);return api;
 };
})();
