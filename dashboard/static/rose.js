/* The Rose conversation shell adapts the same live controls to each device. */
(() => {
 const app=document.querySelector('.app')||document.querySelector('.wrap');
 if(!app)return;
 document.body.classList.add('friday-rose');
 const core=document.querySelector('.core')||document.querySelector('.reactor');
 const title=document.querySelector('#st-title'),sub=document.querySelector('#st-sub');
 if(core&&title){
  const hero=document.createElement('section');hero.className='rose-companion';
  hero.innerHTML='<div class="rose-companion-copy"><span class="rose-overline">FRIDAY, SENİNLE.</span><h1>Gününe biraz<br><em>ilham katalım.</em></h1><div class="rose-live-status" aria-live="polite"></div></div><div class="rose-companion-art"></div>';
  const main=document.querySelector('.main')||app;
  if(main===app)document.querySelector('.top').after(hero);else main.prepend(hero);
  hero.querySelector('.rose-companion-art').append(core);
  hero.querySelector('.rose-live-status').append(title);if(sub)hero.querySelector('.rose-live-status').append(sub);
 }
 const ask=document.querySelector('.ask');
 if(ask){
  const tools=document.querySelector('.tools');
  if(tools){const drawer=document.createElement('details');drawer.className='rose-toolbox';drawer.innerHTML='<summary>Diğer işlemler <span>＋</span></summary>';tools.before(drawer);drawer.append(tools);}
  const nav=document.createElement('nav');nav.className='rose-device-nav';nav.setAttribute('aria-label','FRIDAY bölümleri');
  nav.innerHTML='<button data-rose-device="chat" aria-current="page">Konuş</button><button data-rose-device="workspace">Çalışma alanı</button><button data-rose-device="devices">Cihazlar</button>';
  (document.querySelector('.bottom')||app).append(nav);
  nav.querySelectorAll('button').forEach(button=>button.onclick=()=>{
   if(button.dataset.roseDevice==='workspace'){window.FridayCommandCenter?.open();return;}
   if(button.dataset.roseDevice==='devices'){(document.querySelector('#t-devs')||document.querySelector('#m-refresh'))?.click();return;}
   const panel=document.querySelector('#friday-command-center');if(panel)panel.hidden=true;document.querySelector('#inp')?.focus();
  });
 }
 const icon=(path)=>`<svg viewBox="0 0 24 24" fill="none" width="20" height="20" aria-hidden="true"><path d="${path}" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
 for(const [ids,path] of [[['mic','mic-btn'],'M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0ZM6 10v2a6 6 0 0 0 12 0v-2M12 18v4M8 22h8'],[['b-menu','menu-btn'],'M4 7h16M4 12h16M4 17h10'],[['b-chat'],'M5 4h14v12H9l-4 4Z'],[['b-set'],'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8ZM12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2']]){
  for(const id of ids){const b=document.getElementById(id);if(b)b.innerHTML=icon(path);}
 }
})();
