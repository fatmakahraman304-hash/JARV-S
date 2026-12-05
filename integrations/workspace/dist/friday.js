/* Native FRIDAY integration. Credentials stay in config_manager on the server. */
let fridayInfo={providers:[],roles:{},routing:{},recent:[]};
let fridayInfoAt=0;
// Old links remain valid, but each identical screen has one navigation entry.
const fridayPageAliases={'Ajanlar':'Görev Merkezi','Sağlayıcılar':'Modeller'};
const fridayPage=target=>fridayPageAliases[target]||target;
for(const items of [nav,menuReference]){
 const seen=new Set();
 const unique=items.filter(item=>{const target=fridayPage(item[item.length===3?2:1]);if(seen.has(target))return false;seen.add(target);return true;});
 items.splice(0,items.length,...unique);
}
const fridayNavigationGroups=[['Çalışma alanın',['Sohbet','Görev Merkezi','Projeler','Kod Asistanı','Kod Arenası','Tartışma']],['Üretim stüdyosu',['YouTube','Müzik Üret','Kendi Dosyamdan','Video Üret','Ekran Kaydı','Ses Üretim','FramePack','Üretimler']],['Yönetim',['Modeller','İşlem İzleri','Hafıza','Depolama','Güvenlik','Ayarlar','Kalite Kontrol','Araçlar']]];
drawReferenceNavigation=function(){
 $('#nav').innerHTML=fridayNavigationGroups.map(([label,targets])=>`<div class="nav-section">${label}</div>`+targets.map(target=>{const entry=menuReference.find(item=>item[2]===target);return entry?`<button data-ref-page="${target}" aria-label="${esc(entry[1])}" title="${esc(entry[1])}" class="${page===target?'active':''}"><span>${entry[0]}</span><span class="label">${entry[1]}</span></button>`:'';}).join('')).join('');
 document.querySelectorAll('[data-ref-page]').forEach(button=>button.onclick=()=>navigate(button.dataset.refPage));
};
const fridayNavigate=navigate;
navigate=function(target){return fridayNavigate(fridayPage(target));};
// The command palette uses the same canonical destinations as the sidebar.
for(const item of nav)item[1]=fridayPage(item[1]);
window.applyFridayTheme=function(p,font,mono){
 const names={BG:'bg',PANEL:'panel',PANEL2:'panel2',BORDER:'line',PRI:'pri',PRI_DIM:'pri-dim',ACC:'acc',GREEN:'green',RED:'red',TEXT:'text',TEXT_DIM:'muted'};
 for(const [key,name] of Object.entries(names)){document.documentElement.style.setProperty('--'+name,p[key]);document.body.style.setProperty('--'+name,p[key]);}
 document.documentElement.style.setProperty('--purple',p.PRI);
 document.documentElement.style.setProperty('--display-font',font);
 document.documentElement.style.setProperty('--mono-font',mono);
};
async function readFriday(force=false){if(!serviceReady)return fridayInfo;if(force||Date.now()-fridayInfoAt>3000){fridayInfo=await api('friday');fridayInfoAt=Date.now();}return fridayInfo;}
openSettings=function(){if(serviceReady)api('friday-settings',{}).catch(e=>toast(e.message));};
$('#settings').onclick=openSettings;
syncConfig=async function(){};
resetKeySync=function(){};
function routeOptions(selected=''){
 return `<option value="">Otomatik görev dağılımı</option>`+fridayInfo.providers.map(p=>`<option value="${esc(p.id)}" ${p.id===selected?'selected':''}>${esc(p.name)} · ${esc(p.model)}</option>`).join('');
}
providersPage=async function(){
 await readFriday(true);if(!['Sağlayıcılar','Modeller'].includes(page))return;
 $('#content').innerHTML=heading('Görev dağılımı','FRIDAY’de kayıtlı sağlayıcılar ve modeller kullanılır. Otomatik seçim görev türünü ve mevcut iş yükünü dikkate alır.')+
 `<section class="reference-panel"><div class="friday-section-head"><h2>Bağlı sağlayıcılar</h2><button class="secondary" id="friday-providers">Motor ve Sağlayıcılar</button></div><p class="hint">Buradaki liste yapılandırmayı gösterir. Her sağlayıcının erişimi görev sırasında doğrulanır. Üretim motorları Motorlar ekranından ayrıca bağlanır.</p><div class="friday-provider-grid">${fridayInfo.providers.map(p=>`<article class="card"><span class="tag">${p.local?'YEREL':'BULUT'}</span><h3>${esc(p.name)}</h3><p>${esc(p.model)}</p><p class="hint">${p.tools?'Araç çağrısı açık':'Araç çağrısı kapalı'} · ${p.vision?'Görsel analiz açık':'Metin görevleri'}</p><button class="secondary" data-friday-test="${esc(p.id)}">Bağlantıyı test et</button><p class="hint" data-friday-result="${esc(p.id)}"></p></article>`).join('')||'<p>Henüz uygun sağlayıcı yok. FRIDAY’in Motor ve Sağlayıcılar ayarlarından kullandığın modelleri yapılandır.</p>'}</div></section>`+
 `<form class="reference-panel" id="friday-routing"><h2>Hangi işi hangi model yapsın?</h2><div class="friday-routing-grid">${Object.entries(fridayInfo.roles).map(([id,name])=>`<label>${esc(name)}<select data-friday-role="${id}">${routeOptions(fridayInfo.routing[id]||'')}</select></label>`).join('')}</div><p class="hint">Elle seçilen rol başka sağlayıcıya aktarılmaz. Otomatik görevler yalnızca yapılandırılmış uygun modeller arasında geçiş yapar. Yerel kullanım tercihi korunur.</p><button class="primary">Görev dağılımını kaydet</button></form><section class="reference-panel"><h2>Son model istekleri</h2><div class="friday-routes">${fridayInfo.recent.slice(-12).reverse().map(r=>`<p><b>${esc(fridayInfo.roles[r.role]||r.role)}</b> · ${esc(r.provider)} · ${r.status==='success'?'Yanıt alındı':'Yanıt alınamadı'} · ${r.elapsed_ms} ms</p>`).join('')||'<p>Bu oturumda henüz model isteği yok.</p>'}</div></section>`;
 $('#friday-providers').onclick=openSettings;
 $('#friday-routing').onsubmit=action(async()=>{const routing={};document.querySelectorAll('[data-friday-role]').forEach(s=>routing[s.dataset.fridayRole]=s.value);await api('friday-routing',{routing});await readFriday(true);toast('Görev dağılımı kaydedildi.');});
 document.querySelectorAll('[data-friday-test]').forEach(button=>button.onclick=action(async()=>{button.disabled=true;const id=button.dataset.fridayTest;const output=[...document.querySelectorAll('[data-friday-result]')].find(e=>e.dataset.fridayResult===id);output.textContent='Model yanıtı bekleniyor…';try{const result=await api('friday-test',{provider:id});output.textContent=(result.ok?'Yanıt alındı':'Yanıt alınamadı')+' · '+new Date(result.at*1000).toLocaleTimeString('tr-TR');}finally{button.disabled=false;}}));
};
referenceSettings=function(){
 $('#content').innerHTML=heading('FRIDAY / Çalışma Merkezi ayarları','API anahtarları FRIDAY’in mevcut ayarlarında yönetilir.')+`<div class="reference-settings-grid">${[['Sağlayıcılar','Görev dağılımı','API sağlayıcılarını ve uzmanlık rollerini yönet.'],['Motorlar','Üretim motorları','ComfyUI, müzik, video ve yerel ses motorlarını bağla.'],['Hafıza','Çalışma hafızası','FRIDAY tercihlerini ve kaynak belgelerini düzenle.'],['Sistem','Laptop durumu','İşlemci, bellek ve mevcut GPU ölçümlerini incele.']].map(([target,title,note])=>`<button class="reference-panel" data-friday-page="${target}"><h2>${title}</h2><p>${note}</p></button>`).join('')}</div><section class="reference-panel"><h2>Tek sağlayıcı ayarı</h2><p>Anahtarlarını yeniden girmen gerekmez. Model ve anahtar değişiklikleri FRIDAY’in Motor ve Sağlayıcılar ekranından yapılır.</p><button class="primary" id="friday-native-settings">Motor ve Sağlayıcılar</button></section>`;
 document.querySelectorAll('[data-friday-page]').forEach(b=>b.onclick=()=>navigate(b.dataset.fridayPage));$('#friday-native-settings').onclick=openSettings;
};
const fridayDebate=referenceDebate;
referenceDebate=async function(){
 fridayDebate();await readFriday();if(page!=='Tartışma')return;
 for(const [id,role] of [['debate-model-a','general'],['debate-model-b','review'],['debate-model-judge','review']]){
  const old=$('#'+id);if(!old)continue;const select=document.createElement('select');select.id=id;
  select.innerHTML=`<option value="${role}">Otomatik · ${fridayInfo.roles[role]||role}</option>`+fridayInfo.providers.map(p=>`<option value="provider:${esc(p.id)}">${esc(p.name)} · ${esc(p.model)}</option>`).join('');old.replaceWith(select);
 }
};
const fridayArena=arenaPage;
arenaPage=async function(){
 fridayArena();await readFriday();if(page!=='Kod Arenası')return;
 for(const id of ['arena-0','arena-1','arena-2','arena-judge']){
  const old=$('#'+id);if(!old)continue;const select=document.createElement('select');select.id=id;
  select.innerHTML=`<option value="${id==='arena-judge'?'review':'coding'}">Otomatik görev dağılımı</option>`+fridayInfo.providers.map(p=>`<option value="provider:${esc(p.id)}">${esc(p.name)} · ${esc(p.model)}</option>`).join('');old.replaceWith(select);
 }
};
const fridayRender=render;
render=function(){
 if(page==='Modeller'){providersPage().catch(e=>toast(e.message));}else fridayRender();
 $('#connection').textContent='Kişisel çalışma alanın';
 const welcome=$('.welcome');if(welcome){welcome.querySelector('.eyebrow').textContent='FİKİRLERİN İÇİN YER AÇ';welcome.querySelector('h1').textContent='Birlikte neye hayat verelim?';}
};
document.body.classList.add('friday-workspace');
document.title='FRIDAY / Çalışma Merkezi';
document.querySelector('.brand>span+span').firstChild.textContent='FRIDAY';
document.querySelector('.brand small').textContent='KİŞİSEL ÇALIŞMA ALANIN';
document.querySelectorAll('.download-app').forEach(e=>e.remove());
document.querySelector('footer').innerHTML='<span>FRIDAY / Çalışma Merkezi</span><span id="foot-status">Hazır</span><span>Mevcut FRIDAY sağlayıcıları</span>';
render();

window.FridayDesktop={workspaceTarget:()=> 'local',workspaceRequest:command=>api('command',command),
 workspacePages:{agents:'Görev Merkezi',outputs:'Üretimler',models:'Modeller',memory:'Hafıza'},
 workspaceNavigate(tab){const target=this.workspacePages[tab];if(target)navigate(target);},
 async workspaceDownload(name){
 const response=await fetch(artifactURL(name),{headers:{'X-FRIDAY-Token':window.FRIDAY_TOKEN}});
 if(!response.ok)throw new Error('Çıktı indirilemedi');
 const a=document.createElement('a');a.href=URL.createObjectURL(await response.blob());a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
}};
