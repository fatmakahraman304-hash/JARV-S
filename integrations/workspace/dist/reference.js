/* Screens matched to the user-provided FRIDAY desktop references. */
let referenceCategory = 'Tümü';
let referenceQuery = '';
let youtubeTab = 'Genel Bakış';
let referenceModelRows = [];
let selectedModel = '';
let productionType = 'Tümü';
let productionQuery = '';
let productionSelected = '';
let productionSort = 'Yeni';
let productionPage = 0;
let productionProjectFilter = '';
let productionListMode = false;
let debateJobId = '';
let screenDialog = null;
const referenceRenderBefore = render;
const referenceNavigateBefore = navigate;
const referenceUpdateBefore = updateState;
const menuReference = [
 ['💬','Sohbet','Sohbet'],['🧩','Görev Merkezi','Görev Merkezi'],['▸','YouTube','YouTube'],
 ['♫','Müzik Üret','Müzik Üret'],['📁','Kendi Dosyamdan','Kendi Dosyamdan'],['🎬','Video Üret','Video Üret'],
 ['▣','Ekran Kaydı','Ekran Kaydı'],['🎤','Ses Üretim','Ses Üretim'],['▱','FramePack','FramePack'],
 ['💻','Kod','Kod Asistanı'],['⚔','Kod Arenası','Kod Arenası'],['📁','Projeler','Projeler'],
 ['🤖','Ajanlar','Ajanlar'],['◧','Tartışma','Tartışma'],['▣','Finans','Finans'],['🧊','Modeller','Modeller'],
 ['▧','İşlem İzleri','İşlem İzleri'],['▥','Üretimler','Üretimler'],['◉','Hafıza','Hafıza'],
 ['▣','Depolama','Depolama'],['🛡','Güvenlik','Güvenlik'],['⚙','Ayarlar','Ayarlar'],
 ['✓','Kalite Kontrol','Kalite Kontrol'],['🔗','Araçlar','Araçlar']
];
for(const name of ['Ayarlar','Kalite Kontrol','Araçlar'])if(!nav.some(([,n])=>n===name))nav.push(['⚙',name]);
function drawReferenceNavigation(){
 $('#nav').innerHTML=menuReference.map(([icon,label,target])=>`<button data-ref-page="${target}" class="${page===target?'active':''}"><span>${icon}</span><span class="label">${label}</span></button>`).join('');
 document.querySelectorAll('[data-ref-page]').forEach(button=>button.onclick=()=>navigate(button.dataset.refPage));
}
navigate=function(target){if(screenDialog){screenDialog.close();screenDialog=null;}const result=referenceNavigateBefore(target);drawReferenceNavigation();return result;};
function localRibbon(){return serviceReady?'':`<div class="local-ribbon"><span>Motorlar ve bilgisayar işlemleri için yerel uygulamayı başlat.</span><a href="workspace-local.zip" download>Yerel sürümü indir</a></div>`;}
function referenceHero(title,subtitle=''){
 return `<section class="reference-hero"><h1>${esc(title)}</h1>${subtitle?`<p>${esc(subtitle)}</p>`:''}</section>`;
}
function emptyNote(message){return `<p class="reference-empty">${esc(message)}</p>`;}
function needLocal(){if(!serviceReady)throw new Error('Bu işlem için yerel sürümü indirip Baslat.bat veya Masaustu.bat ile aç.');}
async function loadReferenceAgents(){
 if(!specialistCatalog.length){specialistCatalog=serviceReady?(await api('catalog')).agents:await (await fetch('agents.json')).json();}
 return specialistCatalog;
}
render=function(){
 $('#content').classList.remove('workspace-reference-mode','reference-code-content');
 document.body.classList.add('reference-theme');
 if(['Görev Merkezi','Ajanlar'].includes(page))referenceTasks();
 else if(page==='YouTube')referenceYoutube();
 else if(page==='Modeller')referenceModels();
 else if(page==='Tartışma')referenceDebate();
 else if(page==='Kod Asistanı')referenceCode();
 else if(page==='FRIDAY Mod')referenceUmayMode();
 else if(page==='Kendini Eğit')renderTraining();
 else if(page==='Üretimler')referenceProductions();
 else if(page==='Ayarlar')referenceSettings();
 else if(page==='Kalite Kontrol')referenceQuality();
 else if(page==='Araçlar')referenceTools();
 else referenceRenderBefore();
 if(page==='Sohbet')decorateReferenceChat();
 document.body.classList.toggle('chat-layout-active',page==='Sohbet');
 drawReferenceNavigation();
};
function categoryFor(role){
 if(/ses|muzik|video|gorsel|kurgu|animasyon|shorts|miksaj|dublaj|fotograf|kanal-logo|kanal-kapak|klip-hiz|havuz|medya/.test(role))return 'Medya';
 if(/veri|csv|kitle|performans/.test(role))return 'Veri_Analiz';
 if(/finans|muhasebe/.test(role))return 'Finans';
 if(/egit|ders/.test(role))return 'Eğitim';
 if(/haber|trend|web/.test(role))return 'Haber';
 if(/sosyal|pazarlama|youtube|rakip/.test(role))return 'Sosyal Medya';
 if(/plan|otomasyon|hatirlatma/.test(role))return 'Otomasyon';
 if(/kod|test|proje|paket|pc|masaustu|motor|bakim|disk|yedek|guvenlik|depo|kasa/.test(role))return 'Sistem';
 return 'İçerik';
}
const roleIcons={medya:'🎬',ses:'🎤',havuz:'▥',yardim:'❓',youtube:'▶', 'is-yuku':'📈',gelistirme:'🧬',belge:'📄',veri:'📊'};
const roleQuotes={medya:'Klaket! Üçüncü çekim…',ses:'Görev ver, gerisini bana bırak.',havuz:'Havuz doldukça kurgu kolaylaşır.',yardim:'Soru sormaktan çekinme.',youtube:'Başlık, kapak ve içerik birlikte çalışır.', 'is-yuku':'İş yükünü birlikte inceleyelim.'};
async function referenceTasks(){
 const counts=[['queued','📋','Sırada','Başlatacağın ajanı seç'],['running','⚙','Çalışıyor','Aktif işler işlem izlerinde görünür'],['waiting','⌛','Onay Bekliyor','İzin isteyen adımlar sana sorulur'],['completed','✅','Tamamlandı','Sonuç sohbet ve üretimlerinde']];
 $('#content').innerHTML=localRibbon()+`<p class="task-instruction">Ajanını bul, Başlat’a tıkla; gerekirse onayla ve sonucu incele.</p><div class="reference-statuses">${counts.map(([status,icon,title,description])=>`<button class="reference-status status-${status}" data-status-view="${status}"><span>${icon}</span><div><b>${title}</b><small>${description}</small></div><strong>${serviceReady?localState.jobs.filter(job=>job.status===status).length:0}</strong></button>`).join('')}</div><div class="reference-section-title">Popüler Ajanlar</div><div class="popular-agents">${['medya','ses','havuz','yardim'].map(role=>`<button class="secondary" data-popular-role="${role}">${roleIcons[role]} ${role==='medya'?'Medya araçları':role==='ses'?'Ses üretim ajanı':role==='havuz'?'Kanal video havuzu':'Yardım'}</button>`).join('')}</div><div class="reference-section-title">Kategoriler</div><div class="category-pills">${['Tümü','Medya','İçerik','Veri_Analiz','Otomasyon','Sistem','Finans','Eğitim','Haber','Sosyal Medya'].map(name=>`<button data-category="${name}" class="${referenceCategory===name?'active':''}">${name}</button>`).join('')}</div><div class="reference-agent-heading"><span>Tüm ajanlar</span><input id="reference-agent-search" type="search" value="${esc(referenceQuery)}" placeholder="Ajan ara"></div><div class="reference-agent-grid" id="reference-agent-grid"></div><details class="task-history" id="task-history" ${referenceTaskOpen?'open':''}><summary>Görevler, onaylar ve işlem günlüğü</summary><div id="reference-live-tasks"></div></details>`;
 $('#task-history').ontoggle=()=>referenceTaskOpen=$('#task-history').open;
 document.querySelectorAll('[data-category]').forEach(button=>button.onclick=()=>{referenceCategory=button.dataset.category;referenceTasks();});
 $('#reference-agent-search').oninput=event=>{referenceQuery=event.target.value;drawAgentCards();};
 document.querySelectorAll('[data-popular-role]').forEach(button=>button.onclick=()=>openAgentTask(button.dataset.popularRole));
 document.querySelectorAll('[data-status-view]').forEach(button=>button.onclick=()=>{$('#task-history').open=true;$('#task-history').scrollIntoView({behavior:'smooth'});});
 if(serviceReady)buildLiveTaskHistory();else $('#reference-live-tasks').innerHTML=emptyNote('Yerel görevler uygulama başlatıldığında burada görünür.');
 try{await loadReferenceAgents();if($('#reference-agent-grid'))drawAgentCards();}catch(error){if($('#reference-agent-grid'))$('#reference-agent-grid').textContent=error.message;}
}
function drawAgentCards(){
 const target=$('#reference-agent-grid');if(!target)return;
 const favorite=['medya','ses','havuz','yardim','youtube','is-yuku','gelistirme','belge','veri'];
 const roles=[...specialistCatalog].sort((a,b)=>(favorite.includes(a.id)?favorite.indexOf(a.id):999)-(favorite.includes(b.id)?favorite.indexOf(b.id):999));
 const query=referenceQuery.toLocaleLowerCase('tr');
 target.innerHTML=roles.filter(role=>(referenceCategory==='Tümü'||categoryFor(role.id)===referenceCategory)&&role.name.toLocaleLowerCase('tr').includes(query)).map(role=>`<article class="reference-agent-card"><div class="agent-card-title"><span>${roleIcons[role.id]||'✧'}</span><div><h3>${esc(role.name)}</h3><em>“${esc(roleQuotes[role.id]||'Görevini birlikte tamamlayalım.')}”</em></div><button class="agent-info" data-info-role="${role.id}" aria-label="${esc(role.name)} bilgisi">!</button></div><p>${esc(role.instructions)}</p><div class="agent-capabilities"><span>${serviceReady?'Ajan tanımlı':'Model gerekli'}</span><span>${['yardim','belge','veri','kitle','haber','ceviri'].includes(role.id)?'bilgi işler':'araç kullanır'}</span></div><div class="agent-card-actions"><button class="primary" data-start-role="${role.id}">▸ Başlat</button><button class="secondary" data-open-role="${role.id}">${role.id==='havuz'?'Havuzları göster':role.id==='medya'?'Medya komutları':'Görev yaz'}</button><button class="secondary train-agent" data-train-role="${role.id}">⚗ Eğit</button></div></article>`).join('')||emptyNote('Seçilen kategoride eşleşen ajan yok.');
 document.querySelectorAll('[data-start-role]').forEach(button=>button.onclick=()=>openAgentTask(button.dataset.startRole));
 document.querySelectorAll('[data-open-role]').forEach(button=>button.onclick=()=>{const role=button.dataset.openRole;if(role==='havuz')navigate('Kanal Video Havuzu');else if(role==='medya')navigate('Medya Araçları');else openAgentTask(role);});
 document.querySelectorAll('[data-train-role]').forEach(button=>button.onclick=()=>openTrainingDialog(button.dataset.trainRole));
 document.querySelectorAll('[data-info-role]').forEach(button=>button.onclick=()=>{toast(specialistCatalog.find(role=>role.id===button.dataset.infoRole)?.instructions||'');});
}
function buildLiveTaskHistory(){
 const host=$('#reference-live-tasks');
 if(!host)return;
 host.innerHTML=approvalsHTML()+`<div class="reference-job-list">${localState.jobs.map(job=>`<div class="task"><button class="job-link" data-reference-job="${job.id}"><b>${esc(job.label||job.kind)}</b><small>${new Date(job.created*1000).toLocaleString('tr-TR')}</small></button><span class="tag">${statusText(job.status)}</span><button class="secondary" data-reference-detail="${job.id}">Günlük ve sonuç</button>${['queued','running','waiting'].includes(job.status)?`<button class="secondary" data-reference-cancel="${job.id}">Durdur</button>`:''}</div>`).join('')||emptyNote('Henüz görev yok.')}</div><div id="job-detail" class="card"></div>`;
 document.querySelectorAll('[data-reference-job],[data-reference-detail]').forEach(button=>button.onclick=()=>openReferenceJob(button.dataset.referenceJob||button.dataset.referenceDetail));
 document.querySelectorAll('[data-reference-cancel]').forEach(button=>button.onclick=action(async()=>{await api('cancel',{id:button.dataset.referenceCancel});await updateState();}));
 document.querySelectorAll('[data-approval]').forEach(button=>{button.onclick=action(async()=>{await api('approve',{id:button.dataset.approval,allowed:button.dataset.allowed==='true'});await updateState();});if(button.dataset.allowed==='true'){const always=document.createElement('button');always.className='secondary';always.textContent='Bu araca oturum boyunca izin ver';always.onclick=action(async()=>{await api('approve',{id:button.dataset.approval,allowed:true,always:true});await updateState();});button.after(always);}});
 if(activeJob)loadJob();
}
async function openReferenceJob(identifier){
 activeJob=identifier;
 await loadJob();
 const target=$('#job-detail');
 if(activeJob!==identifier||!target||!target.isConnected)return;
 target.tabIndex=-1;
 target.focus({preventScroll:true});
 target.scrollIntoView({block:'start',behavior:'auto'});
}
function makeDialog(title,html){
 if(screenDialog)screenDialog.close();
 const dialog=document.createElement('dialog');dialog.className='reference-dialog';dialog.innerHTML=`<div class="dialog-head"><h2>${esc(title)}</h2><button class="icon-btn" data-close-dialog aria-label="Kapat">×</button></div>${html}`;
 document.body.append(dialog);screenDialog=dialog;dialog.onclose=()=>{if(screenDialog===dialog)screenDialog=null;dialog.remove();};dialog.querySelector('[data-close-dialog]').onclick=()=>dialog.close();dialog.showModal();return dialog;
}
async function openAgentTask(roleId){
 await loadReferenceAgents();const role=specialistCatalog.find(item=>item.id===roleId);if(!role)return;
 const dialog=makeDialog(role.name,`<p>${esc(role.instructions)}</p><form id="agent-task-dialog"><label>Proje<select id="dialog-agent-project">${projectOptions(true)}</select></label><label>İsteğin<textarea id="dialog-agent-prompt" required rows="6"></textarea></label><button class="primary">▸ Başlat</button></form>`);
 dialog.querySelector('form').onsubmit=action(async()=>{needLocal();await submit('agent',{role:roleId,project_id:$('#dialog-agent-project').value||undefined,prompt:$('#dialog-agent-prompt').value});});
}
async function openTrainingDialog(roleId){
 await loadReferenceAgents();
 const content=$('#content');const saved=document.createDocumentFragment();while(content.firstChild)saved.append(content.firstChild);
 renderTraining();
 const body=document.createElement('div');while(content.firstChild)body.append(content.firstChild);
 content.append(saved);
 const dialog=makeDialog('Kendini Eğit','');dialog.append(body);
 if(roleId)setTimeout(()=>{dialog.querySelectorAll('[name="learning-role"]').forEach(input=>{input.checked=input.value===roleId;input.dispatchEvent(new Event('change'));});},100);
}
function openImprovementDialog(){
 const dialog=makeDialog('Kendini Geliştir',`<form id="improvement-dialog"><label>Hangi ajan?<select id="improvement-role">${specialistCatalog.map(role=>`<option value="${role.id}">Bir ajan · ${esc(role.name)}</option>`).join('')}</select></label><label>Proje<select id="improvement-project">${projectOptions()}</select></label><label>Geliştirmek istediğin alan<textarea id="improvement-goal" required placeholder="Bu ajanda hangi özellikleri geliştirelim?"></textarea></label><p class="hint">Seçilen proje incelenir. Önerilen dosya ve komut işlemleri onayına sunulur.</p><button class="primary">Geliştirmeyi başlat</button></form>`);
 dialog.querySelector('form').onsubmit=action(async()=>{needLocal();if(!$('#improvement-project').value)throw new Error('İncelenecek projeyi seç.');await submit('improve',{role:$('#improvement-role').value,project_id:$('#improvement-project').value,prompt:$('#improvement-goal').value});});
}
function referenceYoutube(){
 const active=localState.jobs.find(job=>job.kind==='pipeline'&&['running','waiting','queued'].includes(job.status));
 const ready=localState.artifacts.filter(item=>item.name.endsWith('-final.mp4')).length;
 const published=localState.jobs.filter(job=>job.kind==='youtube_upload'&&job.status==='completed').length;
 $('#content').innerHTML=localRibbon()+`<section class="youtube-reference-hero"><h1>▸ YouTube Otomasyon</h1><h2>Kanalını seç · üretimi planla · yayını kontrol et</h2><p>İçeriğine uygun kanal önerilir. Eşleşme belirsizse kanal seçimi istenir.</p><div class="channel-meters">${[['KANAL',(localState.channels||[]).length],['BAĞLI HESAP',serviceReady&&localState.youtube_connected?1:0],['HAZIR VİDEO',ready],['YAYIN GÖREVİ',published]].map(([label,count],index)=>`<div class="channel-counter"><div class="counter-orbit orbit-${index}"><b>${count}</b></div><small>${label}</small></div>`).join('')}</div></section><div class="production-status">${active?'⌛ Üretim akışı · '+statusText(active.status):'✦ Üretim hattı hazır olduğunda görevini başlat.'}</div><div class="reference-tabs">${['Genel Bakış','Plan ve Kuyruk','Haftalık Plan','Kanallar ve Ayarlar'].map(tab=>`<button data-youtube-tab="${tab}" class="${youtubeTab===tab?'active':''}">${tab}</button>`).join('')}</div><div id="youtube-tab-body"></div>`;
 document.querySelectorAll('[data-youtube-tab]').forEach(button=>button.onclick=()=>{youtubeTab=button.dataset.youtubeTab;referenceYoutube();});
 if(youtubeTab==='Genel Bakış')drawYoutubeOverview(active);
 else if(youtubeTab==='Plan ve Kuyruk')drawYoutubeQueue();
 else if(youtubeTab==='Haftalık Plan')drawYoutubeSchedule();
 else drawYoutubeSettings();
}
function drawYoutubeOverview(active){
 $('#youtube-tab-body').innerHTML=`<form class="reference-panel one-click" id="reference-production"><h2>🚀 Tek tuşla üretim</h2><div class="form-row"><label for="ref-channel">Kanal</label><select id="ref-channel">${channelOptions()}</select><button type="button" class="secondary gold-button" id="ref-analyze">◉ Analiz et</button></div><div class="form-row"><label for="ref-topic">Konu</label><input id="ref-topic" placeholder="Boş bırak · kanal profiline göre planlansın"></div><div class="form-row"><label for="ref-type">Tür</label><select id="ref-type"><option value="music">Uzun müzik videosu</option><option value="story">Film / hikâye / animasyon</option><option value="voice">Seslendirme</option></select></div><div class="form-row"><label for="ref-duration">Süre</label><select id="ref-duration"><option value="0">Kanal alışkanlığına göre</option><option value="180">3 dakika</option><option value="300">5 dakika</option><option value="600">10 dakika</option><option value="3600">1 saat</option></select></div><div class="form-row"><label for="ref-voice">Anlatım sesi</label><select id="ref-voice"><option>Otomatik</option><option>Piper yerel ses</option></select><button type="button" class="secondary" id="ref-listen">◖ Dinle</button></div><div class="form-row"><label for="ref-count">Adet</label><input id="ref-count" type="number" value="1" min="1" max="100" required></div><div class="form-row"><label for="ref-privacy">Görünürlük</label><select id="ref-privacy"><option value="private">Gizli</option><option value="unlisted">Liste dışı</option><option value="public">Herkese açık</option></select></div><div class="form-row"><label for="ref-region">Bölge</label><input id="ref-region" value="TR" maxlength="2"><select id="ref-language" aria-label="Dil"><option value="tr">Türkçe</option><option value="en">İngilizce</option></select></div><div class="form-row"><label for="ref-sources">Web kaynaklar</label><textarea id="ref-sources" rows="3" placeholder="Üretim için notlarını veya kaynak adreslerini ekle"></textarea></div><details class="advanced-production"><summary>Üretim ayrıntıları</summary><div class="grid"><label>Klip sayısı<input id="ref-clips" type="number" value="1" min="1" max="100"></label><label>Müzik sayısı<input id="ref-tracks" type="number" value="1" min="1" max="100"></label></div><label><input id="ref-model-plan" type="checkbox" checked> Kanal bilgisiyle sahne planını modele hazırlat</label><label><input id="ref-auto-publish" type="checkbox"> Üretim sonrası kanala yükle</label><label><input id="ref-publish-shorts" type="checkbox"> Kısa videoyu da yükle</label></details><div id="ref-analysis-summary"></div><button class="primary produce-full" type="submit">▸ TEK TUŞLA ÜRET</button></form><div class="youtube-reference-bottom"><div><section class="reference-panel"><h2>▦ İçerik Üretim Hattı</h2><div class="production-stages">${['Araçlar kontrol','Klipler üretiliyor','Şarkılar üretiliyor','Müzikler birleştiriliyor','Kurgu','Son kalite kontrol'].map((stage,index)=>`<div class="production-stage ${active&&((active.phase==='plan'&&index===0)||(active.phase==='verify'&&index===5))?'is-current':''}"><span>${['📜','🎬','♫','🎧','✂','✓'][index]}</span><small>${stage}</small></div>`).join('')}</div><p class="hint">${active?statusText(active.status)+' · etkin aşamalar işlem günlüğünde görünür.':'Henüz etkin üretim yok.'}</p></section><section class="reference-panel"><h2>🏡 Aktif Proje</h2>${active?`<h3>${esc(active.label||'Uzun müzik videosu')}</h3><progress ${active.status==='completed'?'value="100" max="100"':''}></progress><p>${statusText(active.status)}</p>`:emptyNote('Üretimi başlattığında aktif projen burada görünür.')}</section><section class="reference-panel"><h2>📊 Kanal Analitikleri</h2><div id="ref-channel-statistics" class="channel-statistics">${emptyNote('Kanalını seçip Analiz et düğmesine bas.')}</div></section></div><div><button class="primary produce-full" id="new-reference-video">＋ Yeni Video Üret</button><section class="reference-panel"><h2>🤖 Üretim Ajanları</h2>${[['Video stüdyo ajanı','video_workflow'],['Uzun video hattı','video_workflow'],['Müzik ajanı','music_workflow'],['Seslendirme ajanı','piper_model']].map(([label,key])=>`<div class="production-agent"><b>${label}</b><span>${localState.engines[key]?'Tanımlı':'Kurulum gerekli'}</span></div>`).join('')}</section><section class="reference-panel"><h2>◷ Aktivite Günlüğü</h2><pre class="activity-mini" id="youtube-live-events">${active?'İşlem günlüğü okunuyor…':'Henüz etkin üretim yok.'}</pre></section></div></div>`;
 $('#reference-production').onsubmit=action(async()=>{needLocal();const profile=(localState.channels||[]).find(channel=>channel.id===$('#ref-channel').value);let prompt=$('#ref-topic').value.trim();if(!prompt&&profile)prompt='Kanal konusuna uygun yeni içerik üret: '+profile.topics;if(!prompt)throw new Error('Bir konu yaz veya kanal profili seç.');if($('#ref-type').value==='voice'){const count=Number($('#ref-count').value);await syncConfig();let first='';for(let index=0;index<count;index++){const queued=await api('job',{kind:'tts',payload:{text:prompt}});if(!first)first=queued.id;}activeJob=first;await updateState();navigate('Görev Merkezi');return;}await submit('pipeline',{prompt,music_prompt:prompt,count:Number($('#ref-count').value),duration:Number($('#ref-duration').value)||(profile?.duration||180),channel_id:profile?.id,clip_count:Number($('#ref-clips').value),music_count:Number($('#ref-tracks').value),auto_publish:$('#ref-auto-publish').checked,publish_shorts:$('#ref-publish-shorts').checked,plan_with_model:$('#ref-model-plan').checked,privacy:$('#ref-privacy').value,language:$('#ref-language').value,region:$('#ref-region').value.toUpperCase(),sources:$('#ref-sources').value});});
 $('#ref-analyze').onclick=action(async()=>{needLocal();if(!$('#ref-channel').value)throw new Error('Analiz edilecek kanalı seç.');await submit('channel_analysis',{channel_id:$('#ref-channel').value});});
 $('#ref-channel').onchange=action(async()=>{const profile=(localState.channels||[]).find(channel=>channel.id===$('#ref-channel').value);if(profile){$('#ref-region').value=profile.region||'TR';$('#ref-language').value=profile.language||'tr';$('#ref-privacy').value=profile.privacy||'private';if(serviceReady){const analysis=await api('channel-analysis?id='+profile.id);showChannelAnalysis(analysis);}}});
 $('#ref-listen').onclick=action(async()=>{if($('#ref-voice').value==='Piper yerel ses'){needLocal();await submit('tts',{text:'Merhaba, ben FRIDAY. Üretiminde sana yardımcı olacağım.'});}else speak('Merhaba, ben FRIDAY. Üretiminde sana yardımcı olacağım.');});
 $('#new-reference-video').onclick=()=>{$('#ref-topic').focus();$('#reference-production').scrollIntoView({behavior:'smooth'});};
 if(serviceReady&&active)api('job?id='+active.id).then(result=>{if($('#youtube-live-events'))$('#youtube-live-events').textContent=result.events.slice(-8).map(event=>event.message).join('\n\n');}).catch(error=>toast(error.message));
}
function showChannelAnalysis(analysis){
 if(!analysis?.data){$('#ref-channel-statistics').innerHTML=emptyNote('Bu kanal için henüz analiz yok.');return;}
 const stats=analysis.data.channel.statistics||{};
 $('#ref-channel-statistics').innerHTML=[['Görüntülenme',stats.viewCount],['Abone',stats.subscriberCount],['Video',stats.videoCount]].map(([title,value])=>`<div><small>${title}</small><b>${value===undefined?'—':Number(value).toLocaleString('tr-TR')}</b></div>`).join('');
 $('#ref-analysis-summary').innerHTML=`<p class="hint">Son ölçüm ${new Date(analysis.measured_at*1000).toLocaleString('tr-TR')}</p><pre class="analysis-excerpt">${esc(analysis.answer||'')}</pre>`;
}
function drawYoutubeQueue(){
 $('#youtube-tab-body').innerHTML=`<section class="reference-panel"><h2>Plan ve Kuyruk</h2>${localState.jobs.filter(job=>['pipeline','comfy','youtube_upload','channel_analysis'].includes(job.kind)).map(job=>`<div class="task"><b>${esc(job.label||job.kind)}</b><span class="tag">${statusText(job.status)}</span><button class="secondary" data-youtube-job="${job.id}">İncele</button></div>`).join('')||emptyNote('Henüz planlanmış üretim yok.')}</section>`;
 document.querySelectorAll('[data-youtube-job]').forEach(button=>button.onclick=()=>{activeJob=button.dataset.youtubeJob;navigate('Görev Merkezi');referenceTaskOpen=true;referenceTasks();});
}
function drawYoutubeSchedule(){
 $('#youtube-tab-body').innerHTML=`<section class="reference-panel"><h2>Haftalık Plan</h2>${(localState.schedules||[]).map(schedule=>`<div class="task"><b>${esc(schedule.title)}</b><span>${new Date(schedule.due*1000).toLocaleString('tr-TR')}</span><span class="tag">${schedule.enabled?'Etkin':'Kapalı'}</span></div>`).join('')||emptyNote('Haftalık yayın planı henüz oluşturulmadı.')}<button class="primary" id="open-weekly-planner">Yayın planını düzenle</button></section>`;
 $('#open-weekly-planner').onclick=()=>navigate('Yayın Planı');
}
function drawYoutubeSettings(){
 $('#youtube-tab-body').innerHTML=`<div class="reference-settings-grid">${[['Kanallar','Kanal ve rakip profilleri'],['Motorlar','Video ve müzik workflow bağlantıları'],['Sağlayıcılar','Yerel ve bulut model bağlantıları'],['Yayın Planı','Zamanlanmış üretim görevleri']].map(([pageName,description])=>`<button class="reference-panel" data-youtube-setting="${pageName}"><h2>${pageName}</h2><p>${description}</p></button>`).join('')}</div><section class="reference-panel"><h2>YouTube hesap bağlantısı</h2><p>Google Cloud masaüstü OAuth istemci JSON dosyasını seçip hesabını bağla.</p><input id="reference-youtube-client" type="file" accept=".json"><button id="reference-youtube-connect" class="primary">YouTube hesabını bağla</button><div class="manual-upload"><h3>Hazır videoyu yükle</h3><button class="secondary" id="reference-manual-upload">Yükleme formunu aç</button></div></section>`;
 document.querySelectorAll('[data-youtube-setting]').forEach(button=>button.onclick=()=>navigate(button.dataset.youtubeSetting));
 $('#reference-youtube-client').onchange=action(async event=>{needLocal();await api('config',{youtube_client:JSON.parse(await event.target.files[0].text())});toast('OAuth istemcisi kaydedildi.');});
 $('#reference-youtube-connect').onclick=action(async()=>{needLocal();await submit('youtube_auth',{});});
 $('#reference-manual-upload').onclick=()=>{if(!serviceReady){toast('Yerel sürümü başlat.');return;}const content=$('#content');const saved=document.createDocumentFragment();while(content.firstChild)saved.append(content.firstChild);previousYouTube();const form=$('#upload-video');const edit=$('#youtube-edit');const dialog=makeDialog('YouTube video yükle','');if(form)dialog.append(form);if(edit)dialog.append(edit);content.innerHTML='';content.append(saved);};
}
function referenceModels(){
 $('#content').innerHTML=localRibbon()+referenceHero('🧊 Model & Runtime','Yerel modeller, GPU belleği ve çalışma motorları')+`<section class="model-memory"><h3>GPU belleği</h3><div class="memory-track"><div id="reference-memory-fill"></div></div><p id="reference-memory-caption">${serviceReady?'Ölçümler alınıyor…':'Yerel donanım bağlantısı gerekli.'}</p></section><h3 class="reference-section-title">Modeller</h3><div class="reference-model-layout"><div class="reference-panel model-table-container"><table class="reference-table"><thead><tr><th>Model</th><th>Boyut</th><th>Durum</th><th>Bellekte</th><th>GPU payı</th><th>Ayrıntı</th></tr></thead><tbody id="reference-model-table"></tbody></table><div id="reference-model-error"></div></div><div class="reference-model-details"><div class="reference-panel" id="reference-model-detail">Ayrıntı için bir model seç.</div><button class="secondary" id="reference-model-load">Belleğe yükle</button><button class="secondary" id="reference-model-unload">Bellekten çıkar</button><button class="secondary" id="reference-model-add">Model ekle / model merkezi</button></div></div><h3 class="reference-section-title">Çalışma motorları</h3><section class="reference-panel"><table class="reference-table"><thead><tr><th>Motor</th><th>Bağlantı</th><th>Ayrıntı</th></tr></thead><tbody>${[['Ollama (yerel modeller)','ollama'],['ComfyUI · Video / görsel','comfy'],['ComfyUI · Müzik','music'],['FramePack · ComfyUI','framepack'],['Piper · Seslendirme','piper_model']].map(([label,key])=>`<tr><td>${label}</td><td>${localState.engines[key]?'Tanımlı':'Yapılandırılmalı'}</td><td>${esc(localState.engines[key]||'—')}</td></tr>`).join('')}</tbody></table></section>`;
 $('#reference-model-load').onclick=action(async()=>{needLocal();if(!selectedModel)throw new Error('Model seç.');await api('model-load',{model:selectedModel,load:true});await refreshReferenceModels();});
 $('#reference-model-unload').onclick=action(async()=>{needLocal();if(!selectedModel)throw new Error('Model seç.');await api('model-load',{model:selectedModel,load:false});await refreshReferenceModels();});
 $('#reference-model-add').onclick=()=>{const dialog=makeDialog('Model ekle',`<form id="reference-pull-form"><label>Ollama model adı<input id="reference-pull-model" required placeholder="qwen2.5-coder:7b"></label><button class="primary">Modeli indir</button></form><button class="secondary" id="reference-model-connection">Sohbet bağlantısını düzenle</button>`);dialog.querySelector('form').onsubmit=action(async()=>{needLocal();await submit('model_pull',{model:$('#reference-pull-model').value});});$('#reference-model-connection').onclick=openSettings;};
 drawReferenceModelRows();if(serviceReady)refreshReferenceModels();
}
async function refreshReferenceModels(){
 try{
 const [models,metrics]=await Promise.all([api('models'),api('diagnostics')]);
 referenceModelRows=models.installed.map(model=>({...model,runtime:models.running.find(item=>item.name===model.name)}));
 if(page!=='Modeller')return;
 const gpu=metrics.gpus?.[0];
 if(gpu&&Number(gpu.memory_total)>0){const used=Number(gpu.memory_used),total=Number(gpu.memory_total);$('#reference-memory-fill').style.width=Math.min(100,used/total*100)+'%';$('#reference-memory-caption').textContent='Toplam '+(total/1024).toFixed(1)+' GB · Kullanılan '+(used/1024).toFixed(1)+' GB · Boş '+((total-used)/1024).toFixed(1)+' GB';}
 else $('#reference-memory-caption').textContent='GPU belleği ölçümü alınamadı.';
 drawReferenceModelRows();
 }catch(error){if($('#reference-model-error'))$('#reference-model-error').textContent=error.message;}
}
function drawReferenceModelRows(){
 const table=$('#reference-model-table');if(!table)return;
 table.innerHTML=referenceModelRows.length?referenceModelRows.map((model,index)=>`<tr data-reference-model="${index}" class="${selectedModel===model.name?'selected':''}"><td>${esc(model.name)}</td><td>${(model.size/1024**3).toFixed(1)} GB</td><td class="${model.runtime?'model-ready':''}">${model.runtime?'Hazır':'Kurulu'}</td><td>${model.runtime?(model.runtime.size_vram/1024**3).toFixed(1)+' GB':'—'}</td><td>${model.runtime?.size?Math.round(model.runtime.size_vram/model.runtime.size*100)+'%':'—'}</td><td>${esc([model.details?.parameter_size,model.details?.quantization_level].filter(Boolean).join(' · ')||'—')}</td></tr>`).join(''):'<tr><td colspan="6">Kurulu modeller yerel Ollama bağlantısından okunur.</td></tr>';
 document.querySelectorAll('[data-reference-model]').forEach(row=>row.onclick=()=>{const model=referenceModelRows[Number(row.dataset.referenceModel)];selectedModel=model.name;drawReferenceModelRows();$('#reference-model-detail').innerHTML=`<h3>${esc(model.name)}</h3><pre>${esc(JSON.stringify(model.details||{},null,2))}</pre>`;});
}
function referenceDebate(){
 $('#content').innerHTML=localRibbon()+`<div class="reference-debate-layout"><div><section class="reference-panel debate-header"><span class="debate-icon">♟♟</span><div><h1>Çift Ajanlı Tartışma & Çözüm Merkezi</h1><p>İki yapay zekâ ajanı, verdiğin konu üzerinde tartışır ve çözüm geliştirir.</p></div><button class="secondary" id="open-code-arena">Çoklu ajan</button></section><form class="reference-panel debate-topic" id="reference-debate-form"><label>KONU / HEDEF<textarea id="reference-debate-topic" required placeholder="Örn: YouTube için yeni bir içerik serisi öner, üretim planı ve yayın stratejisi oluştur."></textarea></label><button class="primary">Tartışmayı Başlat ▸</button></form><div class="debate-agents"><section class="debate-agent agent-a"><div class="debate-agent-top"><div class="agent-portrait portrait-a"></div><div><h2>AJAN A</h2><b>ÇÖZÜM ÜRETİCİ / MİMAR</b><label>Model (A)<input id="debate-model-a" value="${esc(config.model)}"></label></div></div><ul><li>Araştırır ve bilgi toplar</li><li>Çözüm tasarlar, model önerir</li><li>Plan ve mimari oluşturur</li><li>Önerisini gerekçeleriyle savunur</li></ul><div class="agent-role-footer"><span>Rol · Üretici</span><span>Stil · Yapıcı</span></div></section><div class="debate-rounds">${['1. Taslak (A)','2. Eleştiri (B)','3. Revizyon (A)','4. Karşı değerlendirme (B)','5. Son tur (A + B)'].map((step,index)=>`<div class="${index%2?'round-b':'round-a'}">${step}</div>`).join('')}<span>↓</span></div><section class="debate-agent agent-b"><div class="debate-agent-top"><div class="agent-portrait portrait-b"></div><div><h2>AJAN B</h2><b>ELEŞTİRMEN / DENETÇİ</b><label>Model (B)<input id="debate-model-b" value="${esc(config.model)}"></label></div></div><ul><li>Öneriyi sorgular ve test eder</li><li>Eksikleri ve riskleri belirler</li><li>Alternatif çözümler sunar</li><li>Maliyet ve uygulanabilirliği değerlendirir</li></ul><div class="agent-role-footer"><span>Rol · Denetçi</span><span>Stil · Eleştirel</span></div></section></div><section class="reference-panel debate-judge"><div class="agent-portrait portrait-a"></div><b>⚖ HAKEM / FRIDAY</b><span>✓ Kanıtları değerlendirir</span><span>✓ Çelişkileri işaretler</span><span>✓ Nihai karar oluşturur</span><label>Hakem<input id="debate-model-judge" value="${esc(config.model)}"></label></section><section class="reference-panel debate-final"><b>🏆 NİHAİ ÇÖZÜM</b><button class="secondary" id="debate-show-result">Çözümü göster</button><button class="secondary" id="debate-copy-result">Kopyala</button><pre id="debate-result"></pre></section><div class="reference-panel debate-settings"><label>Tur sayısı<select id="debate-round-count"><option>1</option><option selected>2</option><option>3</option><option>4</option></select></label><label>Odak<select id="debate-focus"><option>Çözüm üretimi</option><option>Kod inceleme</option><option>İçerik planlama</option></select></label><button class="secondary" id="debate-scenario">Senaryo şablonları</button></div></div><section class="reference-panel debate-live"><h3>〜 CANLI TARTIŞMA</h3><div id="debate-live-state">${debateJobId?'Görev okunuyor…':'Hazır'}</div><pre id="debate-live-log"></pre><button class="secondary" id="debate-stop">Durdur</button></section></div>`;
 $('#open-code-arena').onclick=()=>navigate('Kod Arenası');
 $('#reference-debate-form').onsubmit=action(async()=>{needLocal();await syncConfig();const result=await api('job',{kind:'debate',payload:{topic:$('#reference-debate-topic').value+'\nOdak: '+$('#debate-focus').value,models:[$('#debate-model-a').value,$('#debate-model-b').value,$('#debate-model-judge').value],rounds:Number($('#debate-round-count').value)}});debateJobId=result.id;await refreshDebate();});
 $('#debate-stop').onclick=action(async()=>{needLocal();if(debateJobId)await api('cancel',{id:debateJobId});await refreshDebate();});
 $('#debate-show-result').onclick=action(refreshDebate);
 $('#debate-copy-result').onclick=action(async()=>{const text=$('#debate-result').textContent;if(!text)throw new Error('Henüz sonuç yok.');await navigator.clipboard.writeText(text);toast('Sonuç kopyalandı.');});
 $('#debate-scenario').onclick=()=>{$('#reference-debate-topic').value='Bir YouTube içerik serisi için konu, üretim planı, kalite kontrol adımları ve haftalık yayın stratejisi oluştur.';};
 if(serviceReady&&debateJobId)refreshDebate();
}
async function refreshDebate(){
 if(!debateJobId||!serviceReady)return;
 const {job,events}=await api('job?id='+debateJobId);
 if(!$('#debate-live-log'))return;
 $('#debate-live-state').textContent=statusText(job.status);
 $('#debate-live-log').textContent=events.map(event=>event.message).join('\n\n');
 $('#debate-result').textContent=job.result?.answer||job.error||'';
}
function filteredProductions(){
 let files=[...localState.artifacts];
 const query=productionQuery.toLocaleLowerCase('tr');
 files=files.filter(item=>item.name.toLocaleLowerCase('tr').includes(query));
 if(productionType!=='Tümü')files=files.filter(item=>fileKind(item.name)===productionType);
 return files.sort((a,b)=>productionSort==='İsim'?a.name.localeCompare(b.name,'tr'):(b.modified||0)-(a.modified||0));
}
function fileKind(name){if(/\.(png|jpe?g|webp|gif)$/i.test(name))return 'Görsel';if(/\.(mp4|webm|mov|mkv)$/i.test(name))return 'Video';if(/\.(wav|mp3|flac|ogg|m4a)$/i.test(name))return 'Ses';return 'Belge';}
function referenceProductions(){
 const artifacts=localState.artifacts;
 const totalSize=artifacts.reduce((sum,item)=>sum+item.size,0);
 $('#content').innerHTML=localRibbon()+referenceHero('▥ Üretimler')+`<div class="productions-reference-layout"><section class="reference-panel production-tree"><button class="tree-item active" id="production-all-tree">▾ Tümü (${artifacts.length})</button>${['Görsel','Video','Ses','Belge'].map(type=>`<button class="tree-item" data-production-tree="${type}">▸ ${type} (${artifacts.filter(item=>fileKind(item.name)===type).length})</button>`).join('')}<h4>Projeler</h4>${localState.projects.map(project=>`<button class="tree-item" data-production-project="${project.id}">▸ ${esc(project.name)}</button>`).join('')}<button class="secondary" id="production-upload">Dosya ekle</button><input id="production-upload-input" type="file" multiple hidden></section><section class="production-gallery"><p class="gallery-count">Tüm üretimler ${artifacts.length} · Görsel ${artifacts.filter(item=>fileKind(item.name)==='Görsel').length} · Video ${artifacts.filter(item=>fileKind(item.name)==='Video').length} · Ses ${artifacts.filter(item=>fileKind(item.name)==='Ses').length} · Kullanılan alan ${(totalSize/1024**3).toFixed(2)} GB</p><div class="production-filter-row">${['Tümü','Görsel','Video','Ses'].map(type=>`<button data-production-type="${type}" class="${productionType===type?'active':''}">${type}</button>`).join('')}<input id="production-search" type="search" value="${esc(productionQuery)}" placeholder="Dosya ara…"></div><div class="production-select-row"><select id="production-project-filter"><option value="">Tüm projeler</option>${localState.projects.map(project=>`<option value="${project.id}">${esc(project.name)}</option>`).join('')}</select><select id="production-sort"><option value="Yeni">Sırala · Yeni</option><option value="İsim">Sırala · İsim</option></select><button class="secondary" id="production-view-toggle">Liste görünümü</button></div><div id="production-files" class="production-file-grid"></div><div class="gallery-pagination"><span id="production-page-label"></span><button class="secondary" id="production-prev">‹</button><button class="secondary" id="production-next">›</button></div></section><section class="production-preview"><div class="reference-panel preview-screen" id="production-preview-content">Bir dosya seç</div><div class="preview-actions">${[['open','Aç'],['folder','Klasörde göster'],['path','Yolu kopyala'],['copy','Dosyayı kopyala'],['rename','Yeniden adlandır'],['trash','Sil']].map(([action,label])=>`<button class="secondary" data-production-action="${action}">${label}</button>`).join('')}</div><a id="production-download" class="secondary" hidden>Dosyayı indir</a></section></div>`;
 $('#production-search').oninput=event=>{productionQuery=event.target.value;productionPage=0;drawProductionFiles();};
 $('#production-sort').value=productionSort;$('#production-sort').onchange=event=>{productionSort=event.target.value;drawProductionFiles();};
 $('#production-project-filter').value=productionProjectFilter;
 $('#production-project-filter').onchange=event=>{productionProjectFilter=event.target.value;productionPage=0;drawProductionFiles();};
 document.querySelectorAll('[data-production-type],[data-production-tree]').forEach(button=>button.onclick=()=>{productionType=button.dataset.productionType||button.dataset.productionTree;productionPage=0;referenceProductions();});
 $('#production-all-tree').onclick=()=>{productionType='Tümü';productionQuery='';productionProjectFilter='';productionPage=0;referenceProductions();};
 document.querySelectorAll('[data-production-project]').forEach(button=>button.onclick=()=>{productionProjectFilter=button.dataset.productionProject;$('#production-project-filter').value=productionProjectFilter;productionPage=0;drawProductionFiles();});
 $('#production-prev').onclick=()=>{productionPage=Math.max(0,productionPage-1);drawProductionFiles();};
 $('#production-next').onclick=()=>{if((productionPage+1)*12<filteredProductions().length)productionPage++;drawProductionFiles();};
 $('#production-view-toggle').onclick=()=>{productionListMode=!productionListMode;$('#production-files').classList.toggle('file-list-view',productionListMode);$('#production-view-toggle').textContent=productionListMode?'Izgara görünümü':'Liste görünümü';};
 $('#production-upload').onclick=()=>{if(!serviceReady){toast('Dosya eklemek için yerel sürümü başlat.');return;}$('#production-upload-input').click();};
 $('#production-upload-input').onchange=action(async event=>{for(const file of event.target.files)await uploadFile(file);await updateState();});
 document.querySelectorAll('[data-production-action]').forEach(button=>button.onclick=action(()=>productionAction(button.dataset.productionAction)));
 $('#production-files').classList.toggle('file-list-view',productionListMode);$('#production-view-toggle').textContent=productionListMode?'Izgara görünümü':'Liste görünümü';
 drawProductionFiles();if(productionSelected)previewProduction(productionSelected);
}
function drawProductionFiles(){
 let files=filteredProductions();const project=$('#production-project-filter')?.value;if(project)files=files.filter(item=>item.project_id===project);
 const total=files.length;productionPage=Math.min(productionPage,Math.max(0,Math.ceil(total/12)-1));
 $('#production-files').innerHTML=files.slice(productionPage*12,productionPage*12+12).map(item=>`<button class="production-file ${productionSelected===item.name?'selected':''}" data-production-file="${esc(item.name)}"><div class="file-thumbnail">${fileKind(item.name)==='Görsel'?`<img src="${artifactURL(item.name)}" alt="${esc(item.name)}" loading="lazy">`:fileKind(item.name)==='Video'?'<span class="video-thumbnail">▶</span>':fileKind(item.name)==='Ses'?'<span>♫</span>':'<span>▤</span>'}</div><b>${esc(item.name)}</b><small>${(item.size/1024**2).toFixed(1)} MB</small></button>`).join('')||emptyNote('Bu görünümde dosya yok.');
 $('#production-page-label').textContent='Gösterilen '+total+' dosya · Sayfa '+(productionPage+1)+' / '+Math.max(1,Math.ceil(total/12));
 document.querySelectorAll('[data-production-file]').forEach(button=>button.onclick=()=>{productionSelected=button.dataset.productionFile;previewProduction(productionSelected);drawProductionFiles();});
}
function previewProduction(name){
 const file=localState.artifacts.find(item=>item.name===name);if(!file)return;
 const host=$('#production-preview-content');if(!host)return;
 const url=artifactURL(name),kind=fileKind(name);
 host.innerHTML=kind==='Görsel'?`<img src="${url}" alt="${esc(name)}">`:kind==='Video'?`<video src="${url}" controls preload="metadata"></video>`:kind==='Ses'?`<audio src="${url}" controls preload="metadata"></audio>`:`<div><b>${esc(name)}</b><p>${(file.size/1024).toFixed(1)} KB</p></div>`;
 $('#production-download').hidden=false;$('#production-download').href=url;$('#production-download').download=name;
}
async function productionAction(actionName){
 needLocal();const file=localState.artifacts.find(item=>item.name===productionSelected);if(!file)throw new Error('Önce bir dosya seç.');
 if(actionName==='open'||actionName==='folder'){await api('open-file',{name:file.name,folder:actionName==='folder'});return;}
 if(actionName==='path'){await navigator.clipboard.writeText(file.path||file.name);toast('Dosya yolu kopyalandı.');return;}
 if(actionName==='trash'){await submit('file_action',{path:file.name,action:'trash'});return;}
 const dialog=makeDialog(actionName==='rename'?'Yeniden adlandır':'Dosyayı kopyala',`<form><label>Yeni dosya adı<input id="production-new-name" value="${esc(file.name)}" required></label><button class="primary">Onaya gönder</button></form>`);
 dialog.querySelector('form').onsubmit=action(async()=>submit('file_action',{path:file.name,action:actionName,new_name:$('#production-new-name').value}));
}
function referenceSettings(){
 $('#content').innerHTML=localRibbon()+referenceHero('⚙ Ayarlar')+`<div class="reference-settings-grid">${[['Motorlar','Video, görsel, müzik ve ses motorları'],['Sağlayıcılar','Bulut API ve yerel model yönlendirmesi'],['Kanallar','YouTube kanal profilleri'],['Termal Kontrol','NVIDIA sıcaklık ve güç ayarı'],['Güvenlik','Onaylar ve oturum yetkileri'],['Sistem','Donanım ve kurulum durumları']].map(([target,description])=>`<button class="reference-panel" data-reference-setting="${target}"><h2>${target}</h2><p>${description}</p></button>`).join('')}</div><button class="primary" id="reference-chat-settings">Sohbet modelini bağla</button>`;
 document.querySelectorAll('[data-reference-setting]').forEach(button=>button.onclick=()=>navigate(button.dataset.referenceSetting));$('#reference-chat-settings').onclick=openSettings;
}
function referenceTools(){
 $('#content').innerHTML=localRibbon()+referenceHero('🔗 Araçlar')+`<div class="reference-settings-grid">${[['Medya Araçları','Video kesme, sıkıştırma, sesi ayırma ve OCR'],['Altyazı','Zaman damgalı deşifre ve çeviri'],['Yayın Planı','Kalıcı ve tekrarlayan görevler'],['Hatırlatmalar','Yerel bildirimler'],['Kanal Video Havuzu','Birikmiş video ve müziklerden yeni üretim'],['Görsel Üret','ComfyUI ile görsel üretimi'],['Kod Arenası','Çok modelle kod üretimi ve karşılaştırma'],['Otonom Asistan','Dosya, komut ve masaüstü araçları']].map(([target,description])=>`<button class="reference-panel" data-reference-tool="${target}"><h2>${target}</h2><p>${description}</p></button>`).join('')}</div>`;
 document.querySelectorAll('[data-reference-tool]').forEach(button=>button.onclick=()=>navigate(button.dataset.referenceTool));
}
function referenceQuality(){
 $('#content').innerHTML=localRibbon()+referenceHero('✓ Kalite Kontrol','Üretilen medya dosyasının süre, akış ve çözümleme kontrolünü yap.')+`<form class="reference-panel" id="reference-quality-form"><label>Dosya<select id="reference-quality-file" required><option value="">Dosya seç</option>${artifactsOptions(item=>/\.(mp4|webm|mov|wav|mp3|flac|png|jpe?g|webp)$/i.test(item.name))}</select></label><label>Beklenen süre (saniye)<input id="reference-quality-duration" type="number" step="any" min="0" placeholder="İsteğe bağlı"></label><button class="primary">Kalite kontrolünü başlat</button></form>`;
 $('#reference-quality-form').onsubmit=action(async()=>{needLocal();await submit('quality_report',{file:$('#reference-quality-file').value,expected_duration:$('#reference-quality-duration').value?Number($('#reference-quality-duration').value):undefined});});
}
updateState=async function(){const wasOpen=$('#task-history')?.open;if(wasOpen!==undefined)referenceTaskOpen=wasOpen;await referenceUpdateBefore();if(page==='Sohbet')updateActiveProduction();if(page==='Tartışma'&&debateJobId)await refreshDebate();refreshReferenceRecording();};
let referenceTaskOpen=false;
function refreshReferenceRecording(){const indicator=$('#reference-record-indicator');if(!indicator)return;indicator.textContent=screenSession?'● KAYIT '+recorderClock():'▣ Ekran kaydı';indicator.classList.toggle('recording-live',!!screenSession);}
function installReferenceHeader(){
 document.querySelector('.brand>span+span').firstChild.textContent='FRIDAY V3';
 const actions=document.querySelector('.desktop-actions');
 const record=document.createElement('button');record.id='reference-record-indicator';record.className='header-record';record.textContent='▣ Ekran kaydı';record.onclick=()=>navigate('Ekran Kaydı');actions.insertBefore(record,$('#global-command'));
 document.querySelector('[data-header-page="Kendini Eğit"]').onclick=()=>openTrainingDialog();
 document.querySelector('[data-header-page="Kendini Geliştir"]').onclick=async()=>{try{await loadReferenceAgents();openImprovementDialog();}catch(error){toast(error.message);}};
 const language=document.createElement('span');language.className='reference-language';language.textContent='🌐 TR';actions.append(language);
 const alerts=document.createElement('button');alerts.className='reference-alerts';alerts.textContent='🔔';alerts.setAttribute('aria-label','Görev ve onay bildirimleri');alerts.onclick=()=>navigate('Görev Merkezi');actions.append(alerts);
 document.querySelector('header').classList.add('reference-header');
}
installReferenceHeader();
render();
function decorateReferenceChat(){
 const center=document.querySelector('.chat-center');if(!center)return;
 center.querySelector('.subheading')?.remove();center.querySelector('.recent-grid')?.remove();center.querySelector('.empty')?.remove();
 const composerElement=center.querySelector('.composer');if(!composerElement)return;
 const activeHost=document.createElement('section');activeHost.id='reference-active-production';center.insertBefore(activeHost,composerElement);
 const outputs=document.createElement('section');outputs.className='reference-panel latest-productions';outputs.innerHTML=`<div class="latest-productions-heading"><b>▣ Son Üretimler</b><button class="panel-link" id="reference-all-productions">Tümünü gör</button></div><div class="latest-production-files">${[...localState.artifacts].sort((a,b)=>(b.modified||0)-(a.modified||0)).slice(0,4).map(item=>`<button data-recent-output="${esc(item.name)}"><div>${fileKind(item.name)==='Görsel'?`<img src="${artifactURL(item.name)}" alt="${esc(item.name)}">`:`<span>${fileKind(item.name)==='Video'?'▶':fileKind(item.name)==='Ses'?'♫':'▤'}</span>`}</div><small>${esc(item.name)}</small></button>`).join('')||emptyNote('Üretimler tamamlandığında burada görünür.')}</div>`;
 center.insertBefore(outputs,composerElement);$('#reference-all-productions').onclick=()=>navigate('Üretimler');document.querySelectorAll('[data-recent-output]').forEach(button=>button.onclick=()=>{productionSelected=button.dataset.recentOutput;navigate('Üretimler');});updateActiveProduction();
}
function updateActiveProduction(){
 const host=$('#reference-active-production');if(!host)return;
 const active=localState.jobs.find(job=>['pipeline','comfy','render'].includes(job.kind)&&['queued','running','waiting'].includes(job.status));
 const welcome=document.querySelector('.chat-center>.welcome');if(welcome)welcome.hidden=!!active;
 if(!active){host.innerHTML='';return;}
 host.innerHTML=`<div class="reference-panel"><div class="active-production-header"><b>${esc(active.label||'Üretim görevi')}</b><span>${statusText(active.status)}</span></div><progress></progress><div class="active-production-steps">${['Araçlar kontrol ediliyor','Klipler üretiliyor','Şarkılar üretiliyor','Müzikler birleştiriliyor','Kurgu','Son kalite kontrolü'].map(label=>`<div>◌ ${label}</div>`).join('')}</div><div class="active-production-footer"><span id="active-production-last-event">Aşama ${esc(active.phase||'sırada')}</span><button class="secondary" id="reference-active-stop">■ Durdur</button></div></div>`;
 $('#reference-active-stop').onclick=action(async()=>{needLocal();await api('cancel',{id:active.id});await updateState();});
}
function referenceUmayMode(){
 renderJarvis();
 const jarvis=document.querySelector('.jarvis');if(!jarvis)return;
 const headingElement=$('#content>.page-top');if(headingElement)headingElement.remove();
 const title=document.createElement('div');title.className='workspace-mode-title';title.innerHTML='<h1>U M A Y　 M O D E</h1><p>Yerel yapay zekâ yol arkadaşın</p>';jarvis.prepend(title);
 const orb=jarvis.querySelector('.orb');if(orb){const universe=document.createElement('div');universe.className='workspace-universe';orb.before(universe);universe.append(orb);for(let index=0;index<7;index++){const orbit=document.createElement('div');orbit.className='planet-orbit';orbit.style.setProperty('--orbit',index);orbit.innerHTML='<span class="orbit-planet"></span>';universe.append(orbit);}const log=document.createElement('pre');log.id='workspace-mode-log';log.className='workspace-mode-log';log.textContent=serviceReady?'FRIDAY hazır.\nYerel görev akışı izleniyor.':'Model bağlantısını ayarlardan ekle.';universe.append(log);}
 $('#content').classList.add('workspace-reference-mode');
 const active=localState.jobs.find(job=>['running','waiting'].includes(job.status));if(serviceReady&&active)api('job?id='+active.id).then(result=>{if($('#workspace-mode-log'))$('#workspace-mode-log').textContent=result.events.slice(-8).map(event=>event.message).join('\n\n');}).catch(error=>toast(error.message));
}
function referenceCode(){
 $('#content').innerHTML=localRibbon()+`<section class="reference-code-window"><div class="reference-code-history"><button class="code-orange" id="reference-code-new">＋ Yeni sohbet</button>${localState.jobs.filter(job=>job.kind==='agent'&&job.role==='kod').slice(0,20).map(job=>`<button data-code-history="${job.id}">${esc(job.label||job.kind)}</button>`).join('')}</div><div class="reference-code-main"><div id="reference-code-answer"></div><form id="reference-code-form" class="reference-code-composer"><textarea id="reference-code-prompt" required placeholder="Mesaj yaz (Enter gönderir, Shift+Enter yeni satır)"></textarea><div class="code-workspace-row"><select id="reference-code-project" aria-label="Çalışma klasörü"><option value="">Çalışma klasörü · otomatik proje</option>${localState.projects.map(project=>`<option value="${project.id}">${esc(project.name)}</option>`).join('')}</select><button type="button" class="secondary" id="reference-code-folder">Klasör seç</button></div><div class="code-provider-row"><select id="reference-code-mode"><option value="code">Kod üret ve test et</option><option value="chat">Her şeyi sor</option></select><select id="reference-code-provider">${providerOptions()}</select><input id="reference-code-model" value="${esc(config.model)}" aria-label="Model adı"><button class="code-orange">Gönder</button></div><div class="code-provider-row"><input id="reference-code-key" type="password" autocomplete="off" placeholder="API anahtarı · yerel modelde boş bırak"><button type="button" class="secondary" id="reference-code-connect">Bağla</button><span> ${serviceReady?'Yerel servis bağlı':'Model bağlantısı gerekli'}</span></div></form></div></section>`;
 $('#content').classList.add('reference-code-content');
 $('#reference-code-folder').onclick=()=>navigate('Projeler');$('#reference-code-new').onclick=()=>{$('#reference-code-answer').textContent='';$('#reference-code-prompt').value='';};
 $('#reference-code-provider').onchange=event=>{const provider=(localState.providers||[]).find(item=>item.id===event.target.value);$('#reference-code-model').value=provider?.model||config.model;};
 $('#reference-code-connect').onclick=()=>navigate('Sağlayıcılar');
 $('#reference-code-prompt').onkeydown=event=>{if(event.key==='Enter'&&!event.shiftKey){event.preventDefault();$('#reference-code-form').requestSubmit();}};
 $('#reference-code-form').onsubmit=action(async()=>{needLocal();await syncConfig();const provider=(localState.providers||[]).find(item=>item.id===$('#reference-code-provider').value);const chosen={endpoint:provider?.endpoint||config.endpoint,provider:provider?.id||config.provider,model:$('#reference-code-model').value};const key=$('#reference-code-key').value;if(key){if(chosen.provider===config.provider)apiKey=key;await api('config',{provider:chosen.provider,key});}let projectId=$('#reference-code-project').value;if($('#reference-code-mode').value==='code'&&!projectId)projectId=(await api('project',{name:$('#reference-code-prompt').value.slice(0,60)})).id;await submit('agent',{role:'kod',prompt:$('#reference-code-prompt').value,project_id:projectId||undefined,config:chosen});});
 document.querySelectorAll('[data-code-history]').forEach(button=>button.onclick=action(async()=>{const {job}=await api('job?id='+button.dataset.codeHistory);$('#reference-code-answer').textContent=job.result?.answer||job.error||statusText(job.status);}));
}
