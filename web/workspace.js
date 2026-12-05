/* One FRIDAY command center for the native window, paired dashboard and PWA. */
(() => {
 'use strict';
 const api=window.FridayDesktop||window.FridayDashboard||window.FRIDAY;
 if(!api?.workspaceRequest)return;
 const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const id=()=>crypto.randomUUID?.()||Date.now().toString(36)+Math.random().toString(36).slice(2);
 const key='friday.command.pending';
 let pending;try{pending=JSON.parse(localStorage.getItem(key)||'null');if(pending&&(!pending.op||!pending.request_id||typeof pending.data!=='object'))pending=null;}catch{pending=null;}
 let catalog=null,status=null,health=null,busy=false,preparing=false,tab='jobs',refreshOnReturn=false;
 const drafts={},draftFields=['fc-prompt','fc-role','fc-project','fc-tool-name','fc-tool-args','fc-note'];
 const panel=document.createElement('section');panel.id='friday-command-center';panel.hidden=true;panel.setAttribute('role','dialog');panel.setAttribute('aria-label','FRIDAY Komuta Merkezi');
 const style=document.createElement('style');style.textContent=`
 #friday-command-center{position:fixed;inset:max(12px,env(safe-area-inset-top,0px)) max(12px,env(safe-area-inset-right,0px)) max(12px,env(safe-area-inset-bottom,0px)) max(12px,env(safe-area-inset-left,0px));z-index:10000;max-width:1100px;margin:auto;background:var(--bg,#060b16);color:var(--text,#e8f2ff);border:1px solid var(--line2,#376481);border-radius:20px;box-shadow:0 12px 80px #000b;padding:20px;overflow:auto;font:15px/1.5 system-ui,sans-serif;overscroll-behavior:contain}
 #friday-command-center[hidden]{display:none}#friday-command-center *{box-sizing:border-box}#friday-command-center h2{margin:0;font-size:23px}#friday-command-center h3{margin:0 0 8px}#friday-command-center .fc-head,#friday-command-center .fc-tabs,#friday-command-center .fc-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}#friday-command-center .fc-head{justify-content:space-between;margin-bottom:16px}#friday-command-center button,#friday-command-center select,#friday-command-center input,#friday-command-center textarea{font:inherit;font-size:16px;border:1px solid var(--line,#253d57);background:var(--panel2,#10213a);color:var(--text,#e8f2ff);border-radius:10px;padding:10px;max-width:100%;min-height:42px}#friday-command-center button{cursor:pointer}#friday-command-center button:disabled{opacity:.5;cursor:wait}#friday-command-center .fc-primary,#friday-command-center .fc-tabs .active{background:var(--pri,#67defa);color:var(--bg,#060b16)}#friday-command-center .fc-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:14px 0}#friday-command-center article,#friday-command-center form{background:var(--panel,#0b1628);border:1px solid var(--line,#253d57);border-radius:12px;padding:15px;min-width:0}#friday-command-center label{display:block;margin:10px 0}#friday-command-center label>*{display:block;width:100%;margin-top:5px}#friday-command-center pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px;font-family:ui-monospace,monospace}#friday-command-center .fc-note{color:var(--dim,#93aac5)}#friday-command-center .fc-message{white-space:pre-wrap;margin:12px 0;color:var(--pri,#67defa)}#friday-command-center summary{cursor:pointer}#friday-command-center button:focus-visible,#friday-command-center input:focus-visible,#friday-command-center textarea:focus-visible{outline:2px solid var(--pri,#67defa);outline-offset:2px}
 @media(max-width:650px){#friday-command-center{inset:max(6px,env(safe-area-inset-top,0px)) max(6px,env(safe-area-inset-right,0px)) max(6px,env(safe-area-inset-bottom,0px)) max(6px,env(safe-area-inset-left,0px));padding:14px;border-radius:14px}#friday-command-center .fc-grid{grid-template-columns:1fr}#friday-command-center h2{font-size:20px}}
 `;
 document.head.append(style);document.body.append(panel);
 function note(text){const e=panel.querySelector('.fc-message');if(e)e.textContent=text;}
 function clearSubmittedPrompt(prompt){if(typeof prompt!=='string')return;const field=panel.querySelector('#fc-prompt');if(field?.value===prompt)field.value='';if(drafts['fc-prompt']===prompt)drafts['fc-prompt']='';}
 async function request(op,data={}){
  const mutation=['submit','project','cancel','restart','approve','routing','remember'].includes(op);
  let command={op,data};
  if(mutation){
   if(pending||preparing)throw new Error('Önce bekleyen isteğin sonucunu yeniden kontrol et.');
   preparing=true;try{command.target=await api.workspaceTarget?.();command.request_id=id();pending=command;localStorage.setItem(key,JSON.stringify(pending));}finally{preparing=false;}
  }
  const result=await api.workspaceRequest(command);
  if(result.ok&&op==='submit')clearSubmittedPrompt(data.payload?.prompt);
  if(mutation&&result.error!=='outcome_unknown'){pending=null;localStorage.removeItem(key);}
  if(!result.ok)throw new Error(result.message||result.error||'İşlem tamamlanmadı');
  return result.data;
 }
 function options(){return '<option value="">Proje seçme</option>'+(status?.projects||[]).map(p=>`<option value="${esc(p.id)}">${esc(p.name)}</option>`).join('');}
 function render(){
  for(const id of draftFields){const field=panel.querySelector('#'+id);if(field)drafts[id]=field.value;}
  panel.innerHTML=`<div class="fc-head"><div><h2>FRIDAY Komuta Merkezi</h2><span class="fc-note">Aynı ajanlar, aynı görevler, bütün cihazlar</span></div><div class="fc-actions">${window.FRIDAY?'<button data-fc="update">Bu cihazı güncelle</button>':''}<button data-fc="refresh">Yenile</button><button data-fc="close" aria-label="Komuta merkezini kapat">Kapat</button></div></div><nav class="fc-tabs">${[['jobs','Görevler'],['agents','Ajanlar'],['tools','Araçlar'],['outputs','Üretimler'],['models','Modeller'],['memory','Hafıza'],['health','Sağlık ve kurulum']].map(([key,title])=>`<button data-tab="${key}" class="${tab===key?'active':''}">${title}</button>`).join('')}</nav><p class="fc-message" role="status">${busy?'Bilgisayardan durum bekleniyor…':''}</p>${pending?'<article><p>Son isteğin yanıtı henüz doğrulanmadı. Aynı kimlikle kontrol ederek ikinci bir iş başlamasını önleyebilirsin.</p><button data-fc="retry">Son isteği kontrol et</button></article>':''}<div class="fc-body"></div><pre class="fc-result"></pre>`;
  const body=panel.querySelector('.fc-body');
  if(tab==='jobs'){
   body.innerHTML=`<form id="fc-task"><h3>FRIDAY’e görev ver</h3><label>İsteğin<textarea id="fc-prompt" required rows="3" placeholder="Araştır, kod yaz, bir video hazırla…"></textarea></label><div class="fc-grid"><label>Uzmanlık<select id="fc-role"><option value="">Otomatik</option>${(catalog?.agents||[]).map(a=>`<option value="${esc(a.id)}">${esc(a.name)}</option>`).join('')}</select></label><label>Proje<select id="fc-project">${options()}</select></label></div><button class="fc-primary" ${busy||pending?'disabled':''}>Görevi başlat</button><p class="fc-note">Kod ajanı için proje seçmezsen yeni proje oluşturulur. Üretim işlemleri bilgisayarda bağlı motorları kullanır.</p></form><div class="fc-grid">${(status?.approvals||[]).map(a=>`<article><h3>Onay bekliyor</h3><pre>${esc(JSON.stringify(a.action,null,2))}</pre><button data-approval="${esc(a.id)}" data-allow="true">Onayla</button><button data-approval="${esc(a.id)}" data-allow="false">Reddet</button></article>`).join('')}${(status?.jobs||[]).map(j=>`<article><h3>${esc(j.title)}</h3><p>${esc(j.status)} · ${esc(j.kind)}</p>${j.error?`<p>${esc(j.error)}</p>`:''}<div class="fc-actions"><button data-job="${esc(j.id)}">Günlük ve sonuç</button>${['queued','running','waiting'].includes(j.status)?`<button data-cancel="${esc(j.id)}">Durdur</button>`:''}${['failed','cancelled','interrupted'].includes(j.status)?`<button data-restart="${esc(j.id)}">Yeniden başlat</button>`:''}</div></article>`).join('')}</div>`;
   body.querySelector('#fc-task').onsubmit=guard(async e=>{e.preventDefault();const role=body.querySelector('#fc-role').value;const payload={prompt:body.querySelector('#fc-prompt').value};if(role)payload.role=role;const project=body.querySelector('#fc-project').value;if(project)payload.project_id=project;const result=await request('submit',{kind:role?'agent':'auto',payload,source:'command-center'});await refresh();note('Görev sıraya alındı · '+result.id);});
  }else if(tab==='health'){
   const names={healthy:'Çalışıyor',starting:'Başlıyor',degraded:'Kontrol gerekli',stopped:'Durduruldu',configured:'Yapılandırılmış',missing:'Eksik',unknown:'Doğrulanamadı'};
   body.innerHTML=health?`<article><h3>Çalışma durumu: ${esc(names[health.runtime.state]||health.runtime.state)}</h3><p>${esc(health.notice)}</p><p>Son kontrol: ${esc(new Date(health.checked_at*1000).toLocaleString('tr-TR'))} · Güncel durum için Yenile.</p><p>Bu oturum: ${Math.floor(health.runtime.uptime_seconds)} saniye · ${health.configured}/${health.total} bileşen yapılandırılmış</p>${health.resource_policy?`<p>Yerel GPU iş sırası: ${health.resource_policy.local_gpu_slots} · ${esc(health.resource_policy.notice)}</p>`:''}<p>Görev kuyruğu: ${esc(names[health.runtime.components.queue.state])} · Zamanlayıcı: ${esc(names[health.runtime.components.clock.state])}</p></article><div class="fc-grid">${health.components.map(c=>`<article><h3>${esc(c.name)}</h3><p>${esc(names[c.state]||c.state)}</p><p>${esc(c.next_step)}</p></article>`).join('')}</div>`:'<p>Kurulum kontrolü için Yenile düğmesine bas.</p>';
  }else if(tab==='agents')body.innerHTML='<div class="fc-grid">'+(catalog?.agents||[]).map(a=>`<article><h3>${esc(a.name)}</h3><p>${esc(a.instructions)}</p><button data-agent="${esc(a.id)}">Bu ajanla çalış</button></article>`).join('')+'</div>';
  else if(tab==='tools'){
   body.innerHTML=`<p class="fc-note">FRIDAY’in mevcut kayıtlarından gelen etkin araçlar. Her etkili çağrı görev günlüğünde onaya sunulur.</p><form id="fc-tool"><label>Araç<select id="fc-tool-name">${(catalog?.tools||[]).map(t=>`<option value="${esc(t.name)}">${esc(t.name)}</option>`).join('')}</select></label><details><summary>Parametre şeması</summary><pre id="fc-tool-schema"></pre></details><label>Parametreler<textarea id="fc-tool-args" rows="4">{}</textarea></label><button class="fc-primary" ${!catalog?.tools?.length||pending?'disabled':''}>Göreve ekle</button></form>`;
   const select=body.querySelector('#fc-tool-name');const schema=()=>{body.querySelector('#fc-tool-schema').textContent=JSON.stringify(catalog?.tools?.find(t=>t.name===select.value)||{},null,2);};select.onchange=schema;schema();
   body.querySelector('#fc-tool').onsubmit=guard(async e=>{e.preventDefault();await request('submit',{kind:'friday_tool',payload:{name:select.value,arguments:JSON.parse(body.querySelector('#fc-tool-args').value)},source:'command-center'});tab='jobs';await refresh();});
  }else if(tab==='outputs')body.innerHTML='<div class="fc-grid">'+(status?.artifacts||[]).map(a=>`<article><h3>${esc(a.name)}</h3><p>${Math.ceil(a.size/1024)} KB</p><button data-file="${esc(a.name)}">${api.workspaceDownload?'İndir':'Aç'}</button></article>`).join('')+'</div>';
  else if(tab==='memory'){
   body.innerHTML='<form id="fc-memory"><h3>FRIDAY’in ortak hafızası</h3><p class="fc-note">Notlar laptopun mevcut hafızasına kaydedilir ve mevcut cihaz eşitlemesini kullanır.</p><label>Hatırlanacak not<textarea id="fc-note" rows="3" required></textarea></label><button class="fc-primary">Hatırla</button><button type="button" id="fc-memory-read">Hafızayı oku</button></form>';
   body.querySelector('#fc-memory').onsubmit=guard(async e=>{e.preventDefault();await request('remember',{text:body.querySelector('#fc-note').value});note('Not FRIDAY hafızasına kaydedildi.');});
   body.querySelector('#fc-memory-read').onclick=guard(async()=>{const r=await request('memory');panel.querySelector('.fc-result').textContent=r.text||'Henüz kayıt yok.';});
  }else body.innerHTML=`<div class="fc-grid">${(catalog?.models?.providers||[]).map(m=>`<article><h3>${esc(m.name)}</h3><p>${esc(m.model)}</p><p>${m.local?'Yerel':'Bulut'} · ${m.tools?'Araç çağrısı açık':'Metin görevleri'}</p></article>`).join('')}</div><p class="fc-note">API anahtarları bilgisayarda kalır. Görev dağılımını FRIDAY’in model ayarlarından değiştirebilirsin.</p>`;
  if(tab==='health'){
   const ios=/iPhone|iPad|iPod/.test(navigator.userAgent)||(navigator.platform==='MacIntel'&&navigator.maxTouchPoints>1);
   const installed=window.matchMedia?.('(display-mode: standalone)').matches||navigator.standalone===true;
   if(ios)body.insertAdjacentHTML('beforeend',`<article data-fc-device><h3>iPhone / iPad bağlantısı</h3><p>${installed?'Ana ekran uygulaması açık.':'Safari → Paylaş → Ana Ekrana Ekle ile FRIDAY’i ayrı uygulama olarak açabilirsin.'}</p><p>Uzun görevler laptopta yürür. iOS arka plandaki web oturumunu duraklatabilir; sürekli dinleme garantisi yoktur. Geri döndüğünde durum yeniden okunur; bekleyen etkili komut otomatik tekrarlanmaz.</p><p>Güvenli bağlantı: ${window.isSecureContext?'evet':'hayır'} · Mikrofon API’si: ${navigator.mediaDevices?.getUserMedia?'var':'yok'} · Bildirim API’si: ${'Notification' in window&&'PushManager' in window?'var; ayrıca izin ve bağlantı gerekir':'yok; ana ekran uygulamasında kontrol et'}</p></article>`);
  }
  for(const id of draftFields){const field=panel.querySelector('#'+id);if(field&&Object.hasOwn(drafts,id))field.value=drafts[id];}
  const toolSelect=panel.querySelector('#fc-tool-name');if(toolSelect&&toolSelect.onchange)toolSelect.onchange();
  panel.querySelector('[data-fc="close"]').onclick=()=>{panel.hidden=true;};
  panel.querySelector('[data-fc="refresh"]').onclick=guard(refresh);
  const update=panel.querySelector('[data-fc="update"]');if(update)update.onclick=()=>document.querySelector('#upd-this')?.click();
  panel.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>{
   const next=b.dataset.tab;
   // Native desktop already has these screens. Phone/dashboard keep the
   // shared views because they do not have the desktop workspace navigation.
   if(api.workspacePages?.[next]&&typeof api.workspaceNavigate==='function'){
    panel.hidden=true;api.workspaceNavigate(next);return;
   }
   tab=next;render();if(tab==='health')guard(refresh)();
  });
  panel.querySelectorAll('[data-agent]').forEach(b=>b.onclick=()=>{tab='jobs';render();panel.querySelector('#fc-role').value=b.dataset.agent;panel.querySelector('#fc-prompt').focus();});
  panel.querySelectorAll('[data-job]').forEach(b=>b.onclick=guard(async()=>{const result=await request('job',{id:b.dataset.job});panel.querySelector('.fc-result').textContent=JSON.stringify(result,null,2);}));
  panel.querySelectorAll('[data-cancel]').forEach(b=>b.onclick=guard(async()=>{await request('cancel',{id:b.dataset.cancel});await refresh();}));
  panel.querySelectorAll('[data-restart]').forEach(b=>b.onclick=guard(async()=>{if(!confirm('İşlemin hesabında tamamlanıp tamamlanmadığını kontrol ettin mi? Kaydedilmiş başarılı sonuçlar yeniden kullanılır.'))return;await request('restart',{id:b.dataset.restart,acknowledged:true});await refresh();}));
  panel.querySelectorAll('[data-approval]').forEach(b=>b.onclick=guard(async()=>{const allowed=b.dataset.allow==='true';if(allowed&&!confirm('Ekranda gösterilen araç işlemine izin verilsin mi?'))return;await request('approve',{id:b.dataset.approval,allowed});await refresh();}));
  panel.querySelectorAll('[data-file]').forEach(b=>b.onclick=guard(async()=>{const name=b.dataset.file;if(api.workspaceDownload){await api.workspaceDownload(name);return;}const r=await request('read_artifact',{name});if(r.text!==undefined)panel.querySelector('.fc-result').textContent=r.text;else{const bytes=Uint8Array.from(atob(r.base64),c=>c.charCodeAt(0));const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([bytes]));a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);}}));
  const retry=panel.querySelector('[data-fc="retry"]');if(retry)retry.onclick=guard(async()=>{const command=pending;const result=await api.workspaceRequest(command);if(result.ok&&command.op==='submit')clearSubmittedPrompt(command.data?.payload?.prompt);if(result.ok||result.error==='invalid_request'){pending=null;localStorage.removeItem(key);await refresh();}if(!result.ok)note(result.message||result.error);});
 }
 function guard(fn){return async e=>{try{await fn(e);}catch(error){note(error.message);if(pending&&!panel.querySelector('[data-fc="retry"]')){render();note(error.message);}}};}
 async function refresh(){if(busy)return;busy=true;note('Bilgisayardan durum bekleniyor…');try{if(tab==='health')health=await request('health');else{catalog=await request('catalog');status=await request('status');}}finally{busy=false;render();if(refreshOnReturn&&!panel.hidden&&document.visibilityState==='visible'){refreshOnReturn=false;queueMicrotask(()=>guard(refresh)());}}}
 function resumeReads(){if(panel.hidden||document.visibilityState!=='visible')return;if(busy){refreshOnReturn=true;return;}refreshOnReturn=false;guard(refresh)();}
 document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='visible')resumeReads();});
 window.addEventListener('pageshow',e=>{if(e.persisted)resumeReads();});
 function open(){panel.hidden=false;render();guard(refresh)();}
 let button=document.querySelector('#m-workspace');
 if(!button){button=document.createElement('button');button.type='button';button.textContent='✧ Komuta Merkezi';button.id='t-workspace';button.className=window.FRIDAY?'chip':'secondary';const host=document.querySelector('.desktop-actions')||document.querySelector('#t-pc')?.parentElement;host?.append(button);}
 button.onclick=open;
 document.addEventListener('keydown',e=>{if(e.key==='Escape')panel.hidden=true;});
 window.FridayCommandCenter={open,refresh,request,get pending(){return pending;}};
 window.FRIDAY?.tool({name:'friday_workspace',description:'Bilgisayardaki FRIDAY komuta merkezinden ajanları kullan, kalıcı görev başlat, durum ve sonuçları sorgula.',parameters:{type:'OBJECT',properties:{action:{type:'STRING',enum:['open','status','health','start','job']},task:{type:'STRING'},role:{type:'STRING'},job_id:{type:'STRING'}},required:['action']}},async p=>{if(p.action==='open'){open();return 'FRIDAY komuta merkezi açıldı.';}if(p.action==='start'){const payload={prompt:String(p.task||'')};if(p.role)payload.role=p.role;return JSON.stringify(await request('submit',{kind:'agent',payload,source:'phone-voice'}));}return JSON.stringify(await request(p.action==='job'?'job':p.action==='health'?'health':'status',p.action==='job'?{id:p.job_id}:{}));});
})();
