/* Live desktop layout and global navigation, backed by the local services. */
let historyQuery = '';
let projectFilter = '';
let lastMetrics = null;
let metricsRequestedAt = 0;
let dashboardBusy = false;
let selectedRole = '';
const dashboardRender = render;
const dashboardState = updateState;
const dashboardSave = save;
const dashboardSend = send;
const sidebarOrder = ['Sohbet','Görev Merkezi','YouTube','Müzik Üret','Görsel Üret','Kendi Dosyamdan','Video Üret','Ekran Kaydı','Ses Üretim','FramePack','Kod Asistanı','Kod Arenası','Projeler','Ajanlar','Tartışma','Finans','Modeller','Motorlar','İşlem İzleri','Üretimler','Kanal Video Havuzu','Hafıza','Depolama','Güvenlik','Kendini Eğit','Kendini Geliştir','FRIDAY Mod','Kanallar','Yayın Planı','Altyazı','Medya Araçları','Sistem','Termal Kontrol','Sağlayıcılar','Hatırlatmalar','Otonom Asistan'];
nav.sort((left, right) => sidebarOrder.indexOf(left[1]) - sidebarOrder.indexOf(right[1]));
function installDesktopHeader() {
  document.body.classList.add('desktop-theme');
  document.querySelector('.brand small').textContent = 'YAPAY ZEKÂ MERKEZİ';
  const actions = document.createElement('div');
  actions.className = 'desktop-actions';
  actions.innerHTML = `<button data-header-page="Kendini Geliştir" class="header-improve">✧ Kendini Geliştir</button><button data-header-page="FRIDAY Mod" class="header-workspace">◎ FRIDAY MODE</button><button data-header-page="Kendini Eğit" class="header-train">◈ Kendini Eğit</button><button id="global-command" class="header-command" aria-label="Komut ara">⌕ <span>Komut ara</span><kbd>Ctrl K</kbd></button><button id="global-authority" class="header-authority">Tam yetki · Kapalı</button>`;
  document.querySelector('header').prepend(actions);
  document.querySelectorAll('[data-header-page]').forEach(button => button.onclick = () => navigate(button.dataset.headerPage));
  $('#global-command').onclick = openCommandPalette;
  $('#global-authority').onclick = action(async () => {
    if (!serviceReady) {navigate('Güvenlik');return;}
    if (fullAccessEnabled()) {
      await api('permissions-reset', {});await updateState();return;
    }
    const modal = document.createElement('dialog');
    modal.className = 'authority-dialog';
    modal.innerHTML = '<h2>Tam yetki modu</h2><p>Bu oturum boyunca dosya değişiklikleri, komutlar, masaüstü işlemleri, yayınlama ve borsa emirleri otomatik onaylanır.</p><div class="dialog-actions"><button class="secondary" id="authority-no">Vazgeç</button><button class="primary" id="authority-yes">Tam yetkiyi aç</button></div>';
    document.body.append(modal);modal.showModal();
    modal.onclose = () => modal.remove();
    modal.querySelector('#authority-no').onclick = () => modal.close();
    modal.querySelector('#authority-yes').onclick = action(async () => {await api('authority', {enabled:true});modal.close();await updateState();});
  });
  const palette = document.createElement('dialog');
  palette.id = 'command-palette';
  palette.innerHTML = '<label class="command-search">⌕<input id="command-query" autocomplete="off" placeholder="Ne yapmak istiyorsun? Ajan, komut, sayfa…" aria-label="Komut ara"></label><div id="command-results"></div><p class="hint">↑ ↓ seç · Enter aç · Esc kapat</p>';
  document.body.append(palette);
  $('#command-query').oninput = drawCommands;
  $('#command-query').onkeydown = event => {
    const buttons = [...document.querySelectorAll('#command-results button')];
    let index = buttons.findIndex(button => button.classList.contains('command-selected'));
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();index = (index + (event.key === 'ArrowDown' ? 1 : -1) + buttons.length) % buttons.length;
      buttons.forEach((button, position) => button.classList.toggle('command-selected', position === index));
      buttons[index]?.scrollIntoView({block:'nearest'});
    }
    if (event.key === 'Enter') {event.preventDefault();buttons[Math.max(index,0)]?.click();}
  };
  document.addEventListener('keydown', event => {if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {event.preventDefault();openCommandPalette();}});
}
async function openCommandPalette() {
  $('#command-query').value='';drawCommands();if(!$('#command-palette').open)$('#command-palette').showModal();$('#command-query').focus();
  if(serviceReady&&!specialistCatalog.length){try{specialistCatalog=(await api('catalog')).agents;if($('#command-palette').open)drawCommands();}catch(error){toast(error.message);}}
}
function drawCommands() {
  const query = $('#command-query').value.toLocaleLowerCase('tr');
  const pages = nav.filter(([, name]) => name.toLocaleLowerCase('tr').includes(query)).map(([icon,name]) => ({label:name,icon,type:'Sayfa',page:name}));
  const specialists = specialistCatalog.filter(role => role.name.toLocaleLowerCase('tr').includes(query)).map(role => ({label:role.name,icon:'✧',type:'Ajan',role:role.id}));
  const entries = [...pages,...specialists].slice(0,40);
  $('#command-results').innerHTML = entries.length ? entries.map((entry,index) => `<button class="${index===0?'command-selected':''}" data-command="${index}"><span>${entry.icon}</span><b>${esc(entry.label)}</b><small>${entry.type}</small></button>`).join('') : '<p class="hint">Eşleşen komut bulunamadı.</p>';
  document.querySelectorAll('[data-command]').forEach(button => button.onclick = () => {
    const entry = entries[Number(button.dataset.command)];$('#command-palette').close();
    if (entry.page) navigate(entry.page);
    else {selectedRole=entry.role;navigate('Ajanlar');setTimeout(() => {if ($('#specialist-role')) $('#specialist-role').value=selectedRole;},0);}
  });
}
save = function () {
  const chat = chats.find(item => item.id === current);
  if (chat && !Object.hasOwn(chat,'project_id')) chat.project_id = activeProject || null;
  dashboardSave();
};
render = function () {
  dashboardRender();
  document.body.classList.toggle('chat-layout-active', page === 'Sohbet');
  if (page === 'Sohbet') buildChatWorkspace();
  refreshAuthority();
};
function buildChatWorkspace() {
  const content = $('#content');
  const center = document.createElement('section');
  center.className='chat-center';
  while (content.firstChild) center.append(content.firstChild);
  const layout = document.createElement('div');layout.className='chat-workspace';
  const history=document.createElement('section');history.className='conversation-panel';
  history.innerHTML=`<button class="new" id="panel-new-chat">＋ Yeni sohbet</button><label class="history-search"><input id="history-search" type="search" value="${esc(historyQuery)}" placeholder="Sohbetlerde ara" aria-label="Sohbetlerde ara"></label><div class="panel-label">Projeler</div><select id="history-project" aria-label="Proje filtresi"><option value="">Tüm sohbetler</option><option value="general">Genel · projesiz</option>${localState.projects.map(project=>`<option value="${project.id}">${esc(project.name)}</option>`).join('')}</select><button class="panel-link" id="panel-projects">＋ Proje oluştur</button><div class="panel-label">Sohbetler <span>${chats.length}</span></div><div id="history-list"></div><button class="panel-link panel-memory" id="panel-memory">◇ Hafızayı yönet</button>`;
  const right=document.createElement('section');right.className='system-panel';right.id='system-panel';
  layout.append(history,center,right);content.append(layout);
  $('#history-project').value=projectFilter;
  $('#panel-new-chat').onclick=()=>{current=null;navigate('Sohbet');};
  $('#panel-projects').onclick=()=>navigate('Projeler');
  $('#panel-memory').onclick=()=>navigate('Hafıza');
  $('#history-search').oninput=event=>{historyQuery=event.target.value;drawHistory();};
  $('#history-project').onchange=event=>{projectFilter=event.target.value;if(projectFilter && projectFilter!=='general'){activeProject=projectFilter;localStorage.setItem('friday.project',activeProject);}drawHistory();};
  drawHistory();drawSystemPanel();
  refreshDashboard().catch(()=>{});
}
function drawHistory() {
  if (!$('#history-list')) return;
  const filtered=chats.filter(chat => (!historyQuery || chat.title.toLocaleLowerCase('tr').includes(historyQuery.toLocaleLowerCase('tr'))) && (!projectFilter || (projectFilter==='general' ? !chat.project_id : chat.project_id===projectFilter)));
  $('#history-list').innerHTML=filtered.length ? filtered.map(chat=>`<button class="history-entry ${chat.id===current?'selected':''}" data-history="${chat.id}"><span>◌</span><span>${esc(chat.title)}</span></button>`).join('') : '<p class="hint">Eşleşen sohbet yok.</p>';
  document.querySelectorAll('[data-history]').forEach(button=>button.onclick=()=>{current=Number(button.dataset.history);navigate('Sohbet');});
}
function meter(label,value,detail='',tone='violet',unit='%') {
  const measured=Number.isFinite(Number(value)) && value!==null && value!==undefined;
  const percent=measured?Math.min(100,Math.max(0,Number(value))):0;
  return `<div class="meter"><div class="meter-ring ${tone}" style="--meter:${percent}%"><div><small>${esc(label)}</small><b>${measured?Math.round(Number(value))+unit:'—'}</b><span>${esc(detail)}</span></div></div></div>`;
}
function drawSystemPanel() {
  const panel=$('#system-panel');if(!panel)return;
  if(!serviceReady){panel.innerHTML='<div class="panel-label">Yerel çalışma alanı</div><p>Donanım ölçümleri, model bağlantıları ve görev akışı yerel uygulamada görünür.</p><a class="primary" href="workspace-local.zip" download>Yerel sürümü indir</a>';return;}
  const metrics=lastMetrics||{};
  const gpu1=metrics.gpus?.[0],gpu2=metrics.gpus?.[1];
  const ram=metrics.ram?.percent;
  const vram=gpu1 && Number(gpu1.memory_total)>0 ? Number(gpu1.memory_used)/Number(gpu1.memory_total)*100 : null;
  const active=localState.jobs.find(job=>['running','waiting'].includes(job.status));
  panel.innerHTML=`<div class="system-health"><span>${localState.approvals.length?'Onay bekleniyor':'Yerel servis bağlı'}</span><small>${metrics.disk?'Disk '+metrics.disk.percent+'%':'Disk ölçümü bekleniyor'}</small></div><div class="meter-grid">${meter('CPU',metrics.cpu)}${meter('GPU 1',gpu1?.load,gpu1?gpu1.temperature+' °C':'')}${meter('GPU 2',gpu2?.load,gpu2?gpu2.temperature+' °C':'')}${meter('RAM',ram,metrics.ram?metrics.ram.used_gb+'/'+metrics.ram.total_gb+' GB':'','teal')}${meter('VRAM',vram,gpu1?Math.round(Number(gpu1.memory_used))+' MB':'')}${meter('TERMAL',gpu1?.temperature,'','coral','°C')}</div><div class="device-details">${gpu1?`<b>${esc(gpu1.name)}</b><span>${esc(gpu1.power)} W · ${esc(gpu1.temperature)} °C</span>`:'<span class="hint">NVIDIA ölçümü alınamadı</span>'}</div><div class="panel-label">Bağlı modeller<button class="panel-link" id="panel-models">Yönet</button></div><div class="provider-summary"><div><span>◈ ${esc(config.model)}</span><small>${esc(config.provider)}</small></div>${(localState.providers||[]).map(provider=>`<div><span>☁ ${esc(provider.name)}</span><small>${provider.enabled===false?'Kapalı':'Tanımlı'}</small></div>`).join('')}</div><div class="panel-label">Otonom mimari<span>${active?statusText(active.status):'Hazır'}</span></div><div class="architecture"><span class="${active?.phase==='plan'?'stage-on':''}">Planlayıcı</span><span class="${localState.approvals.length?'stage-on':''}">Yetki</span><span class="${active?.phase==='execute'?'stage-on':''}">Yürütücü</span><span class="${active?.phase==='verify'?'stage-on':''}">Doğrulayıcı</span></div><div class="job-summary">Kuyruk ${localState.jobs.filter(job=>job.status==='queued').length} · Çalışan ${localState.jobs.filter(job=>job.status==='running').length} · Tamamlanan ${localState.jobs.filter(job=>job.status==='completed').length}</div><button id="panel-tasks" class="secondary">Görevleri ve onayları aç</button><pre id="panel-events" class="activity-mini">${active?'İşlem günlüğü okunuyor…':'Etkin görev yok.'}</pre>`;
  $('#panel-models').onclick=()=>navigate('Sağlayıcılar');$('#panel-tasks').onclick=()=>navigate('Görev Merkezi');
}
async function refreshDashboard() {
  if(!serviceReady||dashboardBusy)return;
  dashboardBusy=true;
  try {
    if(Date.now()-metricsRequestedAt>5000){metricsRequestedAt=Date.now();try{lastMetrics=await api('diagnostics');}catch{lastMetrics=null;}}
    if(page!=='Sohbet')return;
    drawSystemPanel();
    const active=localState.jobs.find(job=>['running','waiting'].includes(job.status));
    if(active){const detail=await api('job?id='+active.id);if($('#panel-events'))$('#panel-events').textContent=detail.events.slice(-4).map(event=>event.message).join('\n\n');}
  }finally{dashboardBusy=false;}
}
function refreshAuthority() {
  const button=$('#global-authority');if(!button)return;
  const enabled=fullAccessEnabled();
  button.textContent='Tam yetki · '+(enabled?'Açık':'Kapalı');button.classList.toggle('authority-on',enabled);
}
updateState=async function(){await dashboardState();refreshAuthority();if(page==='Sohbet')await refreshDashboard();};
installDesktopHeader();
navigate(page);
const desktopTraining = renderTraining;
renderTraining = function () {
  desktopTraining();
  const section = document.createElement('section');section.className='card';
  section.innerHTML='<h2>Uzmanlık öğrenmesi</h2><p>Seçilen ajanlar için kaynaklardan örnek hazırla, belge hafızasına ekle ve isteğe bağlı LoRA eğitimi başlat.</p><div id="learning-form-host">Ajanlar okunuyor…</div>';
  $('#content').prepend(section);
  buildLearningForm().catch(error=>toast(error.message));
};
async function buildLearningForm(){
  if(!specialistCatalog.length)specialistCatalog=(await api('catalog')).agents;
  if(!$('#learning-form-host'))return;
  $('#learning-form-host').innerHTML=`<form id="learning-form"><div class="training-actions"><input id="learning-filter" type="search" placeholder="Ajan ara"><button type="button" class="secondary" id="learning-all">Tümünü seç</button><button type="button" class="secondary" id="learning-none">Hiçbiri</button></div><div class="role-picker">${specialistCatalog.map(role=>`<label data-role-label="${esc(role.name.toLocaleLowerCase('tr'))}"><input type="checkbox" name="learning-role" value="${role.id}">${esc(role.name)}</label>`).join('')}</div><p class="hint" id="learning-count">Seçilen ajan · 0 / ${specialistCatalog.length}</p><label>Öğrenilecek alan<textarea id="learning-topic" required placeholder="Örneğin cyber gothic sahnelerde ışık, kurgu ve ses tasarımı"></textarea></label><label>Web kaynakları<textarea id="learning-sources" placeholder="Her satıra bir HTTP veya HTTPS kaynak adresi"></textarea></label><div class="grid"><label>Uzman başına örnek<input id="learning-examples" type="number" min="1" max="50" value="3" required></label><label>Eğitim turu<input id="learning-epochs" type="number" min="1" max="10" value="1" required></label></div><label><input id="learning-train" type="checkbox"> Hazırlanan örneklerle LoRA adaptörü de eğit</label><label>LoRA taban model kimliği veya yerel yolu<input id="learning-base" placeholder="LoRA seçildiğinde doldur"></label><p class="hint">Kaynaklar web aracı onayıyla okunur. Kaynak verilmezse örnekler model bilgisinden hazırlanır. Belge hafızası yeni isteklerde bağlama eklenir. LoRA seçeneği model ağırlıklarına adaptör eğitimi yapar ve eğitim bağımlılıkları gerektirir.</p><button class="primary">Öğrenmeyi başlat</button></form>`;
  const showCount=()=>{$('#learning-count').textContent='Seçilen ajan · '+document.querySelectorAll('[name="learning-role"]:checked').length+' / '+specialistCatalog.length;};
  document.querySelectorAll('[name="learning-role"]').forEach(input=>input.onchange=showCount);
  $('#learning-all').onclick=()=>{document.querySelectorAll('[name="learning-role"]').forEach(input=>input.checked=true);showCount();};
  $('#learning-none').onclick=()=>{document.querySelectorAll('[name="learning-role"]').forEach(input=>input.checked=false);showCount();};
  $('#learning-filter').oninput=event=>{const query=event.target.value.toLocaleLowerCase('tr');document.querySelectorAll('[data-role-label]').forEach(label=>label.hidden=!label.dataset.roleLabel.includes(query));};
  $('#learning-form').onsubmit=action(async()=>{const roles=[...document.querySelectorAll('[name="learning-role"]:checked')].map(input=>input.value);if(!roles.length)throw new Error('En az bir ajan seç.');if($('#learning-train').checked&&!$('#learning-base').value.trim())throw new Error('LoRA için taban model kimliği veya yolu gerekli.');await submit('learn',{roles,topic:$('#learning-topic').value,sources:$('#learning-sources').value.split(/\s+/).filter(Boolean),examples_per_role:Number($('#learning-examples').value),train_adapter:$('#learning-train').checked,base_model:$('#learning-base').value,epochs:Number($('#learning-epochs').value)});});
}
