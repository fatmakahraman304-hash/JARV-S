/* FRIDAY Rose workspace shell. Existing production, permission and model handlers remain the source of truth. */
(() => {
 const modes=[['Sohbet','Sohbet',['Sohbet','Hafıza']],['Stüdyo','YouTube',['YouTube','Video Üret','Müzik Üret','Görsel Üret','Ses Üretim','Kendi Dosyamdan','Ekran Kaydı','FramePack','Altyazı','Medya Araçları','Kanal Video Havuzu','Üretimler']],['Geliştir','Kod Asistanı',['Kod Asistanı','Kod Arenası','Tartışma','Kendini Eğit','Kendini Geliştir']],['Düzenle','Görev Merkezi',['Görev Merkezi','Projeler','Yayın Planı','Hatırlatmalar','Kanallar','Finans','Otonom Asistan']],['Bağlan','Modeller',['Modeller','Motorlar','Sistem','Termal Kontrol','Depolama','Güvenlik','Kalite Kontrol','Araçlar','Ayarlar','İşlem İzleri','FRIDAY Mod']]];
 const glyph=`<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 3C12 8 8 12 3 12c5 0 9 4 9 9 0-5 4-9 9-9-5 0-9-4-9-9Z" stroke="currentColor" stroke-width="1.3"/></svg>`;
 const sidebar=document.querySelector('aside');sidebar.className='rose-navigation';
 const header=document.querySelector('header');header.classList.add('rose-header');
 const content=document.querySelector('#content');content.before(sidebar);
 sidebar.querySelector('.brand')?.remove();sidebar.querySelector('.sidebar-bottom')?.remove();sidebar.querySelector('.nav-label')?.remove();
 const quick=document.createElement('details');quick.className='rose-quick';quick.innerHTML='<summary>İşlemler</summary>';quick.append(document.querySelector('.desktop-actions'));header.append(quick);
 document.querySelectorAll('.header-right .avatar').forEach(e=>e.remove());
 const search=document.createElement('button');search.className='rose-search';search.textContent='Bir alan, araç veya ajan bul…';search.onclick=()=>openCommandPalette();header.prepend(search);
 const crumb=header.querySelector('div:not(.desktop-actions)');if(crumb&&crumb!==search)crumb.classList.add('rose-breadcrumb');
 drawReferenceNavigation=function(){
  const active=modes.find(([,root,pages])=>pages.includes(page))||modes[0];
  document.querySelector('#nav').innerHTML=`<div class="rose-mode-tabs" role="navigation" aria-label="Çalışma bölümleri">${modes.map(([label,root])=>`<button data-rose-mode="${root}" aria-current="${root===active[1]?'page':'false'}">${label}</button>`).join('')}</div><div class="rose-page-tabs" aria-label="${esc(active[0])}">${active[2].map(target=>`<button data-ref-page="${target}" class="${page===target?'active':''}">${target==='Görev Merkezi'?'Ajanlar ve görevler':target}</button>`).join('')}</div>`;
  sidebar.querySelectorAll('[data-rose-mode]').forEach(b=>b.onclick=()=>navigate(b.dataset.roseMode));
  sidebar.querySelectorAll('[data-ref-page]').forEach(b=>b.onclick=()=>navigate(b.dataset.refPage));
 };
 const previous=render;
 render=function(){
  previous();drawReferenceNavigation();
  document.body.dataset.rosePage=page;
  document.querySelectorAll('.rose-quick[open]').forEach(e=>e.open=false);
  const welcome=document.querySelector('.welcome');
  if(welcome){
   const suggestions=welcome.querySelector('.suggestions');
   const lead=document.createElement('div');lead.className='rose-lead';
   lead.innerHTML=`<div class="rose-kicker">BİRLİKTE BİR ADIM İLERİ</div><h1>Fikirlerin burada<br><em>çiçek açsın.</em></h1><p>Bir cümleyle başla. FRIDAY ile üret, keşfet ve işlerine yeni bir alan aç.</p><div class="rose-starter-grid">${[['Video hazırlayalım','Video Üret'],['Bir fikir geliştirelim','Kod Asistanı'],['İşlerini toparlayalım','Görev Merkezi']].map(([label,target],i)=>`<button data-rose-route="${target}"><span class="rose-step">0${i+1}</span><b>${label}</b><span>↗</span></button>`).join('')}</div><div class="rose-petal">${glyph}</div>`;
   welcome.replaceChildren(lead);if(suggestions){suggestions.classList.add('rose-suggestions');welcome.append(suggestions);}
  }
  const chat=document.querySelector('.chat-workspace');
  if(chat){
   for(const [selector,title] of [['.conversation-panel','Sohbetlerin ve projelerin'],['.system-panel','Bağlı modeller ve cihazın']]){
    const panel=chat.querySelector(selector);if(!panel||panel.closest('details'))continue;
    const detail=document.createElement('details');detail.className='rose-context';detail.innerHTML=`<summary>${title}</summary>`;panel.before(detail);detail.append(panel);
   }
  }
  for(const heading of content.querySelectorAll('h1')){const first=heading.firstChild;if(first?.nodeType===Node.TEXT_NODE)first.textContent=first.textContent.replace(/^[^\p{L}\p{N}]+/u,'');}
  content.querySelectorAll('[data-rose-route]').forEach(b=>b.onclick=()=>navigate(b.dataset.roseRoute));
 };
 document.body.classList.add('rose-studio');render();
})();
