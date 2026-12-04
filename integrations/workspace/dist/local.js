/* Local workstation features. Hosted pages provide the downloadable application. */
const localMode = ['localhost', '127.0.0.1'].includes(location.hostname);
let localState = {jobs: [], approvals: [], projects: [], artifacts: [], reminders: [], documents: [], engines: {}};
let activeProject = localStorage.getItem('friday.project') || '';
let activeJob = '';
let serviceReady = false;
let refreshTimer;
let metricsLoading = false;
let apiMutationRevision = 0;
let taskRenderSnapshot = '';
let artifactRenderSnapshot = '';
const extendedPages = [
  ['✧', 'Otonom Asistan'], ['▱', 'Projeler'], ['▷', 'YouTube'],
  ['♫', 'Müzik Üret'], ['▧', 'Video Üret'], ['◫', 'Kendi Dosyamdan'],
  ['♬', 'Ses Üretim'], ['◎', 'FRIDAY Mod'], ['◈', 'Kendini Eğit'],
  ['✧', 'Kendini Geliştir'], ['⚙', 'Motorlar'], ['▥', 'Sistem'], ['◷', 'Hatırlatmalar'], ['◈', 'Finans']
];
nav.splice(2, 0, ...extendedPages);
const originalRender = render;
const originalSave = save;
const originalRequest = request;
let stateRequest = null;
let lastSyncedKey;
let keySyncRevision=0;
let lastSyncedRevision=-1;
let configSyncQueue=Promise.resolve();
const api = async (path, data) => {
  if(path!=='state'||data!==undefined)return fetchApi(path,data);
  if(stateRequest)return stateRequest;
  stateRequest=fetchApi(path,data);
  try{return await stateRequest;}finally{stateRequest=null;}
};
async function fetchApi(path,data){
  if (!serviceReady) throw new Error('Bu özellik yerel uygulama başlatıcısıyla çalışır.');
  const response = await fetch('/api/' + path, {
    method: data === undefined ? 'GET' : 'POST',
    headers: {'Content-Type': 'application/json', 'X-FRIDAY-Token': window.FRIDAY_TOKEN},
    body: data === undefined ? undefined : JSON.stringify(data)
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || 'İstek başarısız');
  if(data!==undefined)apiMutationRevision++;
  return result;
}

function action(handler) {
  return async event => {
    event?.preventDefault();
    try { await handler(event); }
    catch (error) { toast(error.message); }
  };
}
function localNotice() {
  return `<div class="card local-notice"><span class="tag">YEREL UYGULAMA</span><h2>Bilgisayarındaki çalışma alanına geç</h2><p>Dosya işlemleri, üretim motorları ve masaüstü kontrolü için yerel sürümü indir. ZIP'i çıkartıp Baslat.bat dosyasını aç.</p><a class="primary" href="workspace-local.zip" download>FRIDAY yerel sürümü indir</a><p class="hint">Python 3.10+ gerekir. Kurulum.bat isteğe bağlı ek bağımlılıkları kurar. Kurulum ayrıntıları paketteki README dosyasında.</p></div>`;
}
function heading(title, description = '') {
  return `<div class="page-top"><div><span class="eyebrow">FRIDAY ÇALIŞMA İSTASYONU</span><h1>${esc(title)}</h1>${description ? `<p>${esc(description)}</p>` : ''}</div><span class="tag">${serviceReady ? 'Yerel servis bağlı' : 'Web sürümü'}</span></div>`;
}
function projectOptions(optional = false) {
  return `${optional ? '<option value="">Proje kullanma</option>' : '<option value="">Proje seç</option>'}` + localState.projects.map(project => `<option value="${project.id}" ${project.id === activeProject ? 'selected' : ''}>${esc(project.name)}</option>`).join('');
}
function artifactsOptions(filter) {
  return localState.artifacts.filter(filter || (() => true)).map(item => `<option value="${esc(item.name)}">${esc(item.name)}</option>`).join('');
}
function artifactURL(name) {
  return '/api/artifact?name=' + encodeURIComponent(name) + '&token=' + encodeURIComponent(window.FRIDAY_TOKEN);
}
async function syncConfig() {
  const desiredKey=apiKey;
  const revision=keySyncRevision;
  const settings={model:{...config},provider:config.provider};
  const pending=configSyncQueue.catch(()=>{}).then(async()=>{
    const keyChanged=lastSyncedKey!==desiredKey||lastSyncedRevision!==revision;
    if(keyChanged)settings.key=desiredKey;
    await api('config',settings);
    if(keyChanged){lastSyncedKey=desiredKey;lastSyncedRevision=revision;}
  });
  configSyncQueue=pending;
  return pending;
}
function resetKeySync(){keySyncRevision++;}

async function submit(kind, payload) {
  await syncConfig();
  const result = await api('job', {kind, payload});
  activeJob = result.id;
  await updateState();
  navigate('Görev Merkezi');
  toast('Görev sıraya alındı.');
}
save = function () {
  originalSave();
  if (serviceReady) api('config', {chat_backup: chats}).catch(error => toast(error.message));
};
request = async function (messages, signal) {
  if (serviceReady) await syncConfig();
  return originalRequest(messages, signal);
};
function statusText(status) {
  return {queued: 'Sırada', running: 'Çalışıyor', waiting: 'Onay bekliyor', completed: 'Tamamlandı', failed: 'Hata', cancelled: 'Durduruldu', interrupted: 'Kesildi'}[status] || status;
}
function approvalsHTML() {
  return localState.approvals.map(item => `<article class="card approval"><span class="tag">ONAY BEKLİYOR</span><h3>${esc(item.action.tool)}</h3><pre>${esc(JSON.stringify(item.action.arguments, null, 2))}</pre><button class="primary" data-approval="${item.id}" data-allowed="true">Onayla</button> <button class="secondary" data-approval="${item.id}" data-allowed="false">Reddet</button></article>`).join('');
}
async function updateState() {
  if (!serviceReady) return;
  const revision=apiMutationRevision;
  let received=await api('state');
  if(revision!==apiMutationRevision)received=await api('state');
  localState = received;
  if (localState.memory_initialized) {
    memory = localState.memory;
    localStorage.setItem('friday.memory', JSON.stringify(memory));
  }
  const pending = localState.approvals.length;
  $('#foot-status').textContent = pending ? pending + ' işlem onay bekliyor' : localState.jobs.some(job => job.status === 'running') ? 'Yerel görev çalışıyor' : 'Hazır';
  const taskSnapshot=JSON.stringify([localState.jobs.map(job=>[job.id,job.status,job.updated,job.phase]),localState.approvals.map(item=>item.id)]);
  const artifactSnapshot=JSON.stringify(localState.artifacts.map(item=>[item.name,item.size,item.modified,item.project_id]));
  const editing=document.querySelector('#content input:focus, #content textarea:focus');
  const playing=[...document.querySelectorAll('#production-preview-content video,#production-preview-content audio')].some(element=>!element.paused);
  if(page==='Görev Merkezi'&&!editing&&taskRenderSnapshot!==taskSnapshot){render();taskRenderSnapshot=taskSnapshot;}
  else if(page==='Görev Merkezi'&&activeJob)loadJob();
  if(page==='Üretimler'&&!editing&&!playing&&artifactRenderSnapshot!==artifactSnapshot){render();artifactRenderSnapshot=artifactSnapshot;}
  if (page === 'Sistem' && !metricsLoading) renderSystem();
  for (const reminder of localState.reminders) {
    if (!reminder.done && reminder.due * 1000 <= Date.now() && !sessionStorage.getItem('reminder.' + reminder.id)) {
      sessionStorage.setItem('reminder.' + reminder.id, 'seen');
      toast('Hatırlatma · ' + reminder.text);
      if (window.Notification?.permission === 'granted') new Notification('FRIDAY hatırlatma', {body: reminder.text});
    }
  }
}
render = function () {
  const content = $('#content');
  const extended = extendedPages.some(([, name]) => page === name) || ['Kod Asistanı', 'Görev Merkezi', 'Üretimler', 'Modeller', 'Tartışma'].includes(page);
  if (!serviceReady && extended) {
    content.innerHTML = heading(page) + localNotice();
    return;
  }
  if (!extended) {
    originalRender();
    if (page === 'Hafıza' && serviceReady) enhanceMemory();
    if (page === 'Sohbet') {
      const speak = document.createElement('button');
      speak.className = 'secondary';
      speak.textContent = 'Son yanıtı seslendir';
      speak.onclick = () => speakLast();
      const chat = chats.find(item => item.id === current);
      if (chat?.messages.some(message => message.role === 'assistant')) content.append(speak);
    }
    return;
  }
  if (page === 'Görev Merkezi') renderTasks();
  else if (['Kod Asistanı', 'Otonom Asistan', 'Kendini Geliştir'].includes(page)) renderAgent();
  else if (page === 'Projeler') renderProjects();
  else if (page === 'Tartışma') renderDebate();
  else if (page === 'Motorlar') renderEngines();
  else if (page === 'Modeller') renderModels();
  else if (page === 'Sistem') renderSystem();
  else if (page === 'Üretimler') renderArtifacts();
  else if (page === 'Video Üret' || page === 'Müzik Üret') renderGenerate();
  else if (page === 'Kendi Dosyamdan') renderEdit();
  else if (page === 'YouTube') renderYouTube();
  else if (page === 'Ses Üretim') renderVoice();
  else if (page === 'FRIDAY Mod') renderJarvis();
  else if (page === 'Kendini Eğit') renderTraining();
  else if (page === 'Hatırlatmalar') renderReminders();
  else if (page === 'Finans') renderFinance();
};
function renderTasks() {
  const counts = ['queued', 'running', 'waiting', 'completed'].map(status => `<div class="card"><span class="hint">${statusText(status)}</span><h2>${localState.jobs.filter(job => job.status === status).length}</h2></div>`).join('');
  $('#content').innerHTML = heading('Görev Merkezi', 'Görevler diskte saklanır. Onay bekleyen işlemleri inceleyip devam ettirebilirsin.') + `<div class="stat-grid">${counts}</div><div class="approvals">${approvalsHTML()}</div><div class="two task-layout"><div class="card">${localState.jobs.length ? localState.jobs.map(job => `<div class="task"><button class="job-link" data-job="${job.id}"><b>${esc(job.kind)}</b><small>${new Date(job.created * 1000).toLocaleString('tr-TR')}</small></button><span class="tag status-${job.status}">${statusText(job.status)}</span>${['queued', 'running', 'waiting'].includes(job.status) ? `<button class="secondary" data-cancel="${job.id}">Durdur</button>` : ''}</div>`).join('') : '<p>Henüz bir görev yok.</p>'}</div><div class="card" id="job-detail"><p class="hint">Günlüğünü görmek için bir görev seç.</p></div></div>`;
  document.querySelectorAll('[data-approval]').forEach(button => button.onclick = action(async () => {
    await api('approve', {id: button.dataset.approval, allowed: button.dataset.allowed === 'true'});
    await updateState();
  }));
  document.querySelectorAll('[data-cancel]').forEach(button => button.onclick = action(async () => {await api('cancel', {id: button.dataset.cancel}); await updateState();}));
  document.querySelectorAll('[data-job]').forEach(button => button.onclick = () => {activeJob = button.dataset.job; loadJob();});
  if (activeJob) loadJob();
}
async function loadJob() {
  try {
    const result = await api('job?id=' + encodeURIComponent(activeJob));
    const target = $('#job-detail');
    if (!target) return;
    target.innerHTML = `<span class="tag">${statusText(result.job.status)}</span><h3>Canlı işlem günlüğü</h3>${result.job.error ? `<p class="error">${esc(result.job.error)}</p>` : ''}<pre class="job-log">${esc(result.events.map(event => new Date(event.created * 1000).toLocaleTimeString('tr-TR') + '  ' + event.message).join('\n\n'))}</pre>${(result.job.result?.artifacts || []).map(name => `<p><a class="artifact-link" href="${artifactURL(name)}">${esc(name)}</a></p>`).join('')}${result.job.result?.url ? `<a class="artifact-link" href="${esc(result.job.result.url)}" target="_blank" rel="noopener">Yüklenen videoyu aç</a>` : ''}`;
  } catch (error) { toast(error.message); }
}
function renderAgent() {
  const isCode = page === 'Kod Asistanı';
  $('#content').innerHTML = heading(page, isCode ? 'Projeyi incele, dosyaları düzenle, komut ve testleri çalıştır.' : 'Araç kullanan asistanınla bilgisayarındaki işleri yürüt.') + `<form id="agent-form" class="card"><div class="two"><label>Çalışılacak proje<select id="work-project">${projectOptions(!isCode)}</select></label><div><p class="hint">Model araç çağırmayı desteklemeli. Dosya değişikliği ve komutlar onaya sunulur. Komutlar bilgisayarındaki kullanıcı yetkileriyle çalışır.</p><button class="secondary" type="button" id="go-projects">Proje oluştur</button></div></div><label>İsteğin<textarea id="agent-prompt" required rows="6" placeholder="Örneğin bu proje içinde çalışan bir hatırlatıcı uygulaması oluştur, testlerini çalıştır ve sonucu bildir."></textarea></label><button class="primary">Görevi başlat</button></form><div class="card authority"><h3>Oturum yetkisi</h3><p>Bu oturum boyunca araç işlemlerini otomatik onaylar. Dosya değişiklikleri, komutlar, masaüstü işlemleri ve yüklemeler bu yetkiye dahildir.</p><label><input type="checkbox" id="full-access" ${fullAccessEnabled() ? 'checked' : ''}> Bu oturumda tam yetki ver</label><p class="hint">Tam yetkiyi kapattığında veya sunucu yeniden başlatıldığında onay istemeye döner.</p></div>`;
  $('#go-projects').onclick = () => navigate('Projeler');
  $('#full-access').onchange = action(async event => {await api('authority', {enabled: event.target.checked}); await updateState();});
  $('#agent-form').onsubmit = action(async () => {
    const project = $('#work-project').value;
    if (isCode && !project) throw new Error('Önce bir proje seç.');
    activeProject = project; localStorage.setItem('friday.project', project);
    await submit(page === 'Kendini Geliştir' ? 'improve' : 'agent', {prompt: $('#agent-prompt').value, project_id: project || undefined});
  });
}
function renderProjects() {
  $('#content').innerHTML = heading('Projeler', 'Her proje kendi klasöründe çalışır. Dosyaları yükleyebilir ve projeyi ZIP olarak indirebilirsin.') + `<form id="project-form" class="inline-form"><input id="project-name" required placeholder="Yeni proje adı"><button class="primary">Proje oluştur</button></form><div class="two"><div class="card">${localState.projects.map(project => `<button class="secondary project-button" data-project="${project.id}">${esc(project.name)}${project.id === activeProject ? ' · seçili' : ''}</button>`).join('') || '<p>Bir proje oluşturarak başla.</p>'}</div><div class="card" id="project-files"><p class="hint">Dosyalarını görmek için proje seç.</p></div></div>`;
  $('#project-form').onsubmit = action(async () => {const result = await api('project', {name: $('#project-name').value}); activeProject = result.id;localStorage.setItem('friday.project', activeProject);await updateState(); renderProjects();});
  document.querySelectorAll('[data-project]').forEach(button => button.onclick = () => {activeProject = button.dataset.project;localStorage.setItem('friday.project', activeProject);renderProjects();});
  if (activeProject && localState.projects.some(project => project.id === activeProject)) loadFiles();
}
async function loadFiles() {
  try {
    const result = await api('files?project=' + activeProject);
    $('#project-files').innerHTML = `<h3>Proje dosyaları</h3><input type="file" id="project-upload" multiple><p><a class="artifact-link" href="/api/project-zip?id=${activeProject}&token=${window.FRIDAY_TOKEN}">Projeyi ZIP indir</a></p><div>${result.files.map(name => `<button class="file-button" data-file="${esc(name)}">${esc(name)}</button>`).join('') || '<p class="hint">Henüz dosya yok.</p>'}</div><pre id="file-content"></pre>`;
    $('#project-upload').onchange = action(async event => {for (const file of event.target.files) await uploadFile(file, activeProject);await loadFiles();});
    document.querySelectorAll('[data-file]').forEach(button => button.onclick = action(async () => {const file = await api('file?project=' + activeProject + '&path=' + encodeURIComponent(button.dataset.file));$('#file-content').textContent = file.content;}));
  } catch (error) {toast(error.message);}
}
async function uploadFile(file, project = '') {
  if (file.size > 64 * 1024 * 1024) throw new Error('Bir dosya en fazla 64 MB olabilir.');
  const response = await fetch('/api/upload?name=' + encodeURIComponent(file.name) + (project ? '&project=' + project : ''), {method: 'POST', headers: {'X-FRIDAY-Token': window.FRIDAY_TOKEN}, body: file});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}
function renderEngines() {
  const engines = localState.engines;
  $('#content').innerHTML = heading('Üretim motorları', 'Bilgisayarında çalışan motorları bağla. Model dosyaları pakete dahil değildir.') + `<form id="engines" class="card"><div class="two"><label>Ollama adresi<input id="engine-ollama" value="${esc(engines.ollama || 'http://127.0.0.1:11434')}"></label><label>ComfyUI adresi<input id="engine-comfy" value="${esc(engines.comfy || 'http://127.0.0.1:8188')}"></label><label>Müzik ComfyUI adresi<input id="engine-music" value="${esc(engines.music || 'http://127.0.0.1:8188')}"></label><label>Piper .onnx ses modeli yolu<input id="engine-piper_model" value="${esc(engines.piper_model || '')}" placeholder="C:\\modeller\\tr_TR.onnx"></label><label>Whisper model adı veya klasörü<input id="engine-whisper_model" value="${esc(engines.whisper_model || 'base')}"></label></div><label>Video workflow JSON<textarea id="video-workflow" rows="8" placeholder="ComfyUI API formatındaki workflow JSON">${esc(engines.video_workflow ? JSON.stringify(engines.video_workflow, null, 2) : '')}</textarea><input type="file" id="video-workflow-file" accept=".json"></label><label>Müzik workflow JSON<textarea id="music-workflow" rows="8">${esc(engines.music_workflow ? JSON.stringify(engines.music_workflow, null, 2) : '')}</textarea><input type="file" id="music-workflow-file" accept=".json"></label><p class="hint">ComfyUI içindeki Save (API Format) / Export (API) çıktısını kullan. Prompt düğümünde metin yerine {{prompt}}, seed alanında "{{seed}}" yaz. Workflow uygun video, resim veya ses kayıt düğümüne sahip olmalı.</p><button class="primary">Motor ayarlarını kaydet</button> <button type="button" class="secondary" id="test-comfy">ComfyUI bağlantısını dene</button><p id="engine-result" role="status"></p></form>`;
  for (const kind of ['video', 'music']) $('#' + kind + '-workflow-file').onchange = action(async event => {$('#' + kind + '-workflow').value = await event.target.files[0].text();});
  $('#engines').onsubmit = action(async () => {
    const values = {...localState.engines};
    for (const key of ['ollama', 'comfy', 'music', 'piper_model', 'whisper_model']) values[key] = $('#engine-' + key).value.trim();
    for (const kind of ['video', 'music']) {
      const text = $('#' + kind + '-workflow').value.trim();
      values[kind + '_workflow'] = text ? JSON.parse(text) : null;
      if (values[kind + '_workflow']?.nodes) throw new Error('API formatı gerekli. ComfyUI arayüz formatındaki nodes dizisi kullanılamaz.');
    }
    await api('config', {engines: values});await updateState();toast('Motor ayarları kaydedildi.');
  });
  $('#test-comfy').onclick = action(async () => {await api('engine-test', {engine: 'comfy'});$('#engine-result').textContent = 'ComfyUI bağlantısı başarılı.';});
}
async function renderModels() {
  $('#content').innerHTML = heading('Model merkezi', 'Kurulu Ollama modellerini gör, yeni model indir ve belleği yönet.') + `<div class="two"><div class="card"><span class="tag">${esc(config.provider)}</span><h2>${esc(config.model)}</h2><p>${esc(config.endpoint)}</p><button class="primary" id="configure">Sohbet modelini değiştir</button></div><form class="card" id="pull-form"><label>İndirilecek Ollama modeli<input id="pull-model" required placeholder="qwen2.5-coder:7b"></label><button class="secondary">Modeli indir</button><p class="hint">İndirme internet bağlantısı ve yeterli disk alanı gerektirir.</p></form></div><div class="card" id="model-list"><p>Modeller okunuyor…</p></div>`;
  $('#configure').onclick = openSettings;
  $('#pull-form').onsubmit = action(async () => submit('model_pull', {model: $('#pull-model').value}));
  try {
    const result = await api('models');
    if (page !== 'Modeller') return;
    $('#model-list').innerHTML = `<table><thead><tr><th>Model</th><th>Boyut</th><th>Durum</th><th>İşlem</th></tr></thead><tbody>${result.installed.map(model => `<tr><td>${esc(model.name)}</td><td>${(model.size / 1024 ** 3).toFixed(1)} GB</td><td>${result.running.some(item => item.name === model.name) ? 'Bellekte' : 'Kurulu'}</td><td><button class="secondary" data-load="${esc(model.name)}">Yükle</button> <button class="secondary" data-unload="${esc(model.name)}">Boşalt</button></td></tr>`).join('')}</tbody></table>`;
    document.querySelectorAll('[data-load], [data-unload]').forEach(button => button.onclick = action(async () => {await api('model-load', {model: button.dataset.load || button.dataset.unload, load: !!button.dataset.load});renderModels();}));
  } catch (error) {if ($('#model-list')) $('#model-list').textContent = error.message;}
}
async function renderSystem() {
  if (metricsLoading) return;
  metricsLoading = true;
  $('#content').innerHTML = heading('Sistem durumu', 'CPU ve RAM için psutil, NVIDIA GPU ölçümleri için nvidia-smi kullanılır.') + '<div id="metrics" class="grid"><p>Ölçümler alınıyor…</p></div><button id="refresh-metrics" class="secondary">Ölçümleri yenile</button>';
  $('#refresh-metrics').onclick = renderSystem;
  try {
    const data = await api('diagnostics');
    if (!$('#metrics')) return;
    $('#metrics').innerHTML = `<div class="card"><h3>CPU</h3><h1>${data.cpu == null ? 'Ölçüm yok' : '%' + data.cpu}</h1><p>${esc(data.platform)}</p></div><div class="card"><h3>RAM</h3><h1>${data.ram ? '%' + data.ram.percent : 'Ölçüm yok'}</h1><p>${data.ram ? data.ram.used_gb + ' / ' + data.ram.total_gb + ' GB' : 'psutil gerekli'}</p></div><div class="card"><h3>Disk</h3><h1>${data.disk ? '%' + data.disk.percent : 'Ölçüm yok'}</h1><p>${data.disk ? data.disk.free_gb + ' GB boş' : ''}</p></div>${data.gpus.map(gpu => `<div class="card"><h3>${esc(gpu.name)}</h3><h1>%${esc(gpu.load)}</h1><p>${esc(gpu.temperature)} °C · ${esc(gpu.power)} W<br>${esc(gpu.memory_used)} / ${esc(gpu.memory_total)} MB VRAM</p></div>`).join('')}<div class="card"><h3>Medya araçları</h3><p>FFmpeg ${data.ffmpeg ? 'kurulu' : 'eksik'}<br>FFprobe ${data.ffprobe ? 'kurulu' : 'eksik'}<br>Piper ${data.piper ? 'kurulu' : 'eksik'}</p></div><div class="card"><h3>Ek modüller</h3>${Object.entries(data.dependencies).map(([name, installed]) => `<p>${name} · ${installed ? 'kurulu' : 'eksik'}</p>`).join('')}</div>`;
  } catch (error) {if ($('#metrics')) $('#metrics').textContent = error.message;}
  finally {metricsLoading = false;}
}
function renderArtifacts() {
  $('#content').innerHTML = heading('Üretimler', 'Motorlardan alınan ve yüklediğin dosyalar bilgisayarında saklanır.') + `<label>Medya dosyası ekle<input type="file" id="media-upload" multiple></label><div class="grid">${localState.artifacts.map(item => `<article class="card"><span class="tag">${esc(item.name.split('.').pop().toUpperCase())}</span><h3 class="filename">${esc(item.name)}</h3><p>${(item.size / 1024 / 1024).toFixed(2)} MB</p><a class="secondary" href="${artifactURL(item.name)}">Dosyayı indir</a></article>`).join('') || '<div class="empty">Henüz üretim yok.</div>'}</div>`;
  $('#media-upload').onchange = action(async event => {for (const file of event.target.files) await uploadFile(file);await updateState();});
}
function renderGenerate() {
  const music = page === 'Müzik Üret';
  const workflow = localState.engines[music ? 'music_workflow' : 'video_workflow'];
  $('#content').innerHTML = heading(page, 'Kaydedilmiş ComfyUI workflow’unu çalıştır ve çıktıyı Üretimler ekranından al.') + `<form class="card" id="generate"><span class="tag">${workflow ? 'Workflow kayıtlı' : 'Workflow eklenmeli'}</span><label>Üretim komutu<textarea id="generation-prompt" required placeholder="${music ? 'Dark techno, 120 BPM, atmospheric synths' : 'Cinematic cyber gothic city, rainy night, slow camera movement'}"></textarea></label><button class="primary" ${workflow ? '' : 'disabled'}>Üretimi başlat</button> <button type="button" id="setup-engines" class="secondary">Motorları ayarla</button></form>`;
  $('#setup-engines').onclick = () => navigate('Motorlar');
  $('#generate').onsubmit = action(async () => submit('comfy', {workflow, prompt: $('#generation-prompt').value, engine: music ? 'music' : 'comfy'}));
}
function renderEdit() {
  $('#content').innerHTML = heading('Kendi dosyalarından üret', 'Videoları birleştir, görsellerden klip oluştur, müzik ekle ve süreyi uzat.') + `<form id="edit-form" class="card"><div class="two"><label>Görsel ve videolar<select id="edit-videos" multiple required size="8">${artifactsOptions(item => /\.(mp4|webm|mov|mkv|png|jpg|jpeg|webp)$/i.test(item.name))}</select></label><label>Müzikler<select id="edit-audios" multiple size="8">${artifactsOptions(item => /\.(wav|mp3|flac|ogg|m4a)$/i.test(item.name))}</select></label></div><label>Hedef süre (saniye)<input id="edit-duration" type="number" min="1" max="86400" value="180" required></label><label><input id="edit-extras" type="checkbox" checked> Dikey kısa video ve kapak da oluştur</label><p class="hint">Birden fazla dosya seçmek için Ctrl / Command tuşunu kullan. Kaynakları Üretimler ekranından ekle. FFmpeg ve FFprobe gerekir.</p><button class="primary">Kurguyu başlat</button></form>`;
  $('#edit-form').onsubmit = action(async () => submit('render', {videos: [...$('#edit-videos').selectedOptions].map(item => item.value), audios: [...$('#edit-audios').selectedOptions].map(item => item.value), duration: Number($('#edit-duration').value), extras: $('#edit-extras').checked}));
}
function renderYouTube() {
  $('#content').innerHTML = heading('YouTube üretim merkezi', 'Video ve müzik üretimini sırala, uzun video, kısa video ve kapağı hazırla.') + `<div class="two"><form id="pipeline-form" class="card"><h2>İçerik üretim hattı</h2><label>Video konusu<textarea id="pipeline-prompt" required></textarea></label><label>Müzik tarifi<input id="pipeline-music" required placeholder="Ambient relaxation, soft piano"></label><div class="two"><label>Video adedi<input type="number" id="pipeline-count" value="1" min="1" max="100" required></label><label>Her videonun süresi (saniye)<input type="number" id="pipeline-duration" value="180" min="1" max="86400" required></label></div><p class="hint">Motorlar ekranındaki video ve müzik workflow’ları ile FFmpeg kullanılır. Üretilen dosyaları kontrol edip yüklemeyi ayrıca başlat.</p><button class="primary">Üretim hattını başlat</button></form><div class="card"><h2>YouTube hesabı</h2><span class="tag">${localState.youtube_connected ? 'Hesap bağlı' : 'Hesap bağlanmalı'}</span><p>Google Cloud’da YouTube Data API açık olan masaüstü OAuth istemci JSON dosyasını seç. Ardından tarayıcıdaki Google girişini tamamla.</p><label>OAuth istemci JSON<input type="file" id="youtube-client" accept=".json"></label><button class="secondary" id="youtube-connect">YouTube hesabını bağla</button> <button class="secondary" id="youtube-channel">Kanal bilgilerini getir</button><div id="youtube-info"></div></div></div><form id="upload-video" class="card"><h2>Videoyu yayınla</h2><label>Dosya<select id="youtube-file" required><option value="">Video seç</option>${artifactsOptions(item => /\.(mp4|webm|mov)$/i.test(item.name))}</select></label><label>Başlık<input id="youtube-title" maxlength="100" required></label><label>Açıklama<textarea id="youtube-description"></textarea></label><label>Görünürlük<select id="youtube-privacy"><option value="private">Gizli</option><option value="unlisted">Liste dışı</option><option value="public">Herkese açık</option></select></label><label><input id="youtube-kids" type="checkbox"> Çocuklara özel içerik</label><button class="primary">Yükleme görevi oluştur</button></form>`;
  $('#pipeline-form').onsubmit = action(async () => submit('pipeline', {prompt: $('#pipeline-prompt').value, music_prompt: $('#pipeline-music').value, count: Number($('#pipeline-count').value), duration: Number($('#pipeline-duration').value)}));
  $('#youtube-client').onchange = action(async event => {await api('config', {youtube_client: JSON.parse(await event.target.files[0].text())});toast('OAuth istemcisi kaydedildi.');});
  $('#youtube-connect').onclick = action(async () => submit('youtube_auth', {}));
  $('#youtube-channel').onclick = action(async () => {const result = await api('youtube');$('#youtube-info').innerHTML = result.items.map(item => `<h3>${esc(item.snippet.title)}</h3><p>${esc(item.statistics.subscriberCount)} abone · ${esc(item.statistics.viewCount)} görüntülenme</p>`).join('');});
  $('#upload-video').onsubmit = action(async () => submit('youtube_upload', {file: $('#youtube-file').value, title: $('#youtube-title').value, description: $('#youtube-description').value, privacy: $('#youtube-privacy').value, made_for_kids: $('#youtube-kids').checked}));
}
function renderVoice() {
  $('#content').innerHTML = heading('Ses üretim ve deşifre', 'Piper ile yerel seslendirme, faster-whisper ile yerel ses çözümleme.') + `<div class="two"><form id="tts-form" class="card"><h2>Metni seslendir</h2><label>Metin<textarea id="tts-text" required rows="8"></textarea></label><button class="primary">Ses dosyası üret</button><p class="hint">Piper ve Motorlar ekranında .onnx ses modeli gerekir.</p></form><form id="stt-form" class="card"><h2>Sesi yazıya çevir</h2><label>Ses dosyası<select id="stt-file" required><option value="">Dosya seç</option>${artifactsOptions(item => /\.(wav|mp3|webm|mp4|m4a|ogg|flac)$/i.test(item.name))}</select></label><label>Dil<input id="stt-language" value="tr" required></label><button class="primary">Deşifre et</button><p class="hint">Ses dosyasını Üretimler ekranından yükle. Whisper ilk kullanımda model indirebilir.</p></form></div>`;
  const clone = document.createElement('section');
  clone.innerHTML = `<form id="clone-form" class="card"><h2>Kendi sesinle seslendirme</h2><label>Referans ses<select id="clone-reference" required><option value="">Ses kaydı seç</option>${artifactsOptions(item => /\.(wav|mp3|flac)$/i.test(item.name))}</select></label><label>Metin<textarea id="clone-text" required></textarea></label><label>Dil<input id="clone-language" value="tr" required></label><p class="hint">XTTS ve requirements-voice-clone.txt modülleri gerekir. İlk kullanımda model indirilir ve model lisansı kabulü istenebilir.</p><button class="primary">Referans sesle üret</button></form>`;
  $('#content').append(clone);
  $('#clone-form').onsubmit = action(async () => submit('voice_clone', {reference: $('#clone-reference').value, text: $('#clone-text').value, language: $('#clone-language').value}));
  $('#tts-form').onsubmit = action(async () => submit('tts', {text: $('#tts-text').value}));
  $('#stt-form').onsubmit = action(async () => submit('transcribe', {file: $('#stt-file').value, language: $('#stt-language').value}));
}
function speakLast() {
  const chat = chats.find(item => item.id === current);
  const last = chat?.messages.filter(item => item.role === 'assistant').at(-1);
  if (!last) return toast('Önce bir yanıt oluştur.');
  speak(last.content);
}
function speak(text) {
  if (!window.speechSynthesis) return toast('Bu tarayıcı seslendirmeyi desteklemiyor.');
  speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = 'tr-TR';
  speechSynthesis.speak(utterance);
}
function renderJarvis() {
  $('#content').innerHTML = heading('FRIDAY Mod', 'Yaz veya mikrofonla konuş. Araç işlemlerini görev merkezinden izle.') + `<div class="jarvis"><div class="orb pulse"><span>✧</span></div><h1>Seni dinliyorum.</h1><p id="jarvis-state">Hazır</p><form id="jarvis-form" class="composer"><textarea id="jarvis-prompt" required placeholder="Bir görev söyle ya da yaz…"></textarea><div class="composer-bottom"><button type="button" class="secondary" id="jarvis-listen">Mikrofonu aç</button><button type="button" class="secondary" id="jarvis-silence">Sesi durdur</button><button class="primary">Gönder</button></div></form><label><input id="jarvis-tools" type="checkbox"> Araçlarla görev yürüt</label><p class="hint">Mikrofon tarayıcının konuşma hizmetini kullanır. Yerel deşifre için Ses Üretim ekranını kullan.</p><div id="jarvis-answer" class="message"></div></div>`;
  $('#jarvis-silence').onclick = () => window.speechSynthesis?.cancel();
  $('#jarvis-listen').onclick = () => {
    const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Speech) return toast('Bu tarayıcı konuşma tanımayı desteklemiyor.');
    const recognition = new Speech();
    recognition.lang = 'tr-TR';
    recognition.onresult = event => {$('#jarvis-prompt').value = event.results[0][0].transcript;};
    recognition.onerror = event => toast('Mikrofon · ' + event.error);
    recognition.start();
  };
  $('#jarvis-form').onsubmit = action(async () => {
    const prompt = $('#jarvis-prompt').value;
    if ($('#jarvis-tools').checked) return submit('agent', {prompt, project_id: activeProject || undefined});
    $('#jarvis-state').textContent = 'Düşünüyorum…';
    try {
      const answer = await request([{role: 'system', content: 'Türkçe konuşan kişisel asistansın. Kısa, açık yanıt ver. Kullanıcı tercihleri ' + memory}, {role: 'user', content: prompt}]);
      if ($('#jarvis-answer')) {$('#jarvis-answer').textContent = answer;$('#jarvis-state').textContent = 'Hazır';}
      speak(answer);
    } catch (error) {if ($('#jarvis-state')) $('#jarvis-state').textContent = 'Bağlantı hatası';throw error;}
  });
}
function enhanceMemory() {
  $('#save-memory').onclick = action(async () => {memory = $('#memory').value;localStorage.setItem('friday.memory', JSON.stringify(memory));await api('config', {memory});toast('Hafıza diske kaydedildi.');});
  const section = document.createElement('section');
  section.innerHTML = `<h2>Bilgi belgeleri</h2><p>Metin belgeleri, ajan isteklerinde kelime eşleşmesiyle aranır ve ilgili bölümler bağlama eklenir.</p><form id="knowledge-form" class="card"><label>Başlık<input id="knowledge-title" required></label><label>İçerik<textarea id="knowledge-content" required rows="7"></textarea></label><label>Metin dosyasından yükle<input type="file" id="knowledge-file" accept=".txt,.md,.csv,.json"></label><button class="primary">Bilgi belgesini ekle</button></form><div class="card">${localState.documents.map(document => `<div class="task"><span>${esc(document.title)} · ${document.size} karakter</span><button class="secondary" data-delete-document="${document.id}">Kaldır</button></div>`).join('') || '<p class="hint">Henüz bilgi belgesi yok.</p>'}</div>`;
  $('#content').append(section);
  $('#knowledge-file').onchange = action(async event => {const file = event.target.files[0];$('#knowledge-content').value = await file.text();$('#knowledge-title').value = file.name;});
  $('#knowledge-form').onsubmit = action(async () => {await api('document', {title: $('#knowledge-title').value, content: $('#knowledge-content').value});await updateState();render();});
  document.querySelectorAll('[data-delete-document]').forEach(button => button.onclick = action(async () => {await api('document-delete', {id: button.dataset.deleteDocument});await updateState();render();}));
}
function renderTraining() {
  $('#content').innerHTML = heading('Kendini eğit', 'Uzman talimatlı bir Ollama profili oluştur veya örneklerinle LoRA adaptörü eğit.') + `<div class="two"><form id="profile-form" class="card"><h2>Uzman model profili</h2><label>Taban Ollama modeli<input id="profile-base" value="${esc(config.model)}" required></label><label>Yeni model adı<input id="profile-name" placeholder="workspace-uzman" required></label><label>Uzmanlık talimatı<textarea id="profile-instructions" required rows="7" placeholder="Sen cyber gothic video senaryolarında uzman bir asistansın…"></textarea></label><button class="primary">Ollama profilini oluştur</button><p class="hint">Bu işlem seçilen modelin sistem talimatını özelleştirir.</p></form><form id="train-form" class="card"><h2>LoRA ince ayar</h2><label>Hugging Face taban model kimliği veya yerel yolu<input id="train-base" required placeholder="Yerel HF model klasörü"></label><label>Eğitim örnekleri (JSONL)<input id="train-data" type="file" accept=".jsonl,.txt" required></label><label>Tur sayısı<input id="train-epochs" type="number" min="1" max="10" value="1" required></label><p class="hint">Her satır {"messages":[{"role":"user","content":"Soru"},{"role":"assistant","content":"Yanıt"}]} biçiminde olmalı. requirements-training.txt bağımlılıkları ve modele yeterli RAM/VRAM gerekir. Sonuç PEFT LoRA adaptör dosyalarıdır. Model merkezinde otomatik etkinleşmez.</p><button class="primary">Yerel eğitimi başlat</button></form></div>`;
  $('#profile-form').onsubmit = action(async () => submit('model_profile', {base: $('#profile-base').value, name: $('#profile-name').value, instructions: $('#profile-instructions').value}));
  $('#train-form').onsubmit = action(async () => {const examples = (await $('#train-data').files[0].text()).split(/\r?\n/).filter(line => line.trim()).map(line => JSON.parse(line));await submit('train', {base_model: $('#train-base').value, examples, epochs: Number($('#train-epochs').value)});});
}
function renderReminders() {
  $('#content').innerHTML = heading('Hatırlatmalar', 'Hatırlatmalar diskte saklanır. Bildirim için uygulamanın açık olması gerekir.') + `<form id="reminder-form" class="card"><label>Hatırlatılacak iş<input id="reminder-text" required></label><label>Zaman<input id="reminder-time" type="datetime-local" required></label><button class="primary">Hatırlatma ekle</button> <button class="secondary" type="button" id="notifications">Bildirim izni ver</button></form><div class="card">${localState.reminders.map(reminder => `<div class="task"><div>${esc(reminder.text)}<p class="hint">${new Date(reminder.due * 1000).toLocaleString('tr-TR')}</p></div>${reminder.done ? '<span class="tag">Tamamlandı</span>' : `<button class="secondary" data-done="${reminder.id}">Tamamla</button>`}</div>`).join('')}</div>`;
  $('#reminder-form').onsubmit = action(async () => {await api('reminder', {text: $('#reminder-text').value, due: new Date($('#reminder-time').value).getTime() / 1000});await updateState();renderReminders();});
  $('#notifications').onclick = action(async () => {if (!window.Notification) throw new Error('Tarayıcı bildirimleri desteklenmiyor.');await Notification.requestPermission();});
  document.querySelectorAll('[data-done]').forEach(button => button.onclick = action(async () => {await api('reminder-done', {id: button.dataset.done});await updateState();renderReminders();}));
}
async function initializeLocal() {
  if (!localMode) {
    const link = document.createElement('a');
    link.href = 'workspace-local.zip';
    link.download = 'workspace-local.zip';
    link.className = 'secondary download-app';
    link.textContent = 'Yerel sürümü indir';
    document.querySelector('.header-right').prepend(link);
    navigate(page);
    return;
  }
  try {
    const response = await fetch('/api/bootstrap');
    if (!response.ok) throw new Error('Yerel sunucu bağlantısı kurulamadı.');
    const result = await response.json();
    window.FRIDAY_TOKEN = result.token;
    serviceReady = true;
    await updateState();
    if (localState.model) {
      config = localState.model;
      localStorage.setItem('friday.config', JSON.stringify(config));
    }
    if (!localState.memory_initialized) await api('config', {memory});
    if (!chats.length) {const backup = await api('backup', {});chats = backup.chats || [];originalSave();}
    navigate(page);
    refreshTimer = setInterval(() => updateState().catch(() => {$('#foot-status').textContent = 'Yerel servis bağlantısı kesildi';}), 2000);
  } catch (error) {toast(error.message);navigate(page);}
}
initializeLocal();

function renderDebate() {
  $('#content').innerHTML = heading('Çok ajanlı tartışma', 'Üretici, eleştirmen ve hakem için aynı sağlayıcıdan farklı modeller seçebilirsin.') + `<form id="multi-debate" class="card"><div class="grid">${['Üretici', 'Eleştirmen', 'Hakem'].map((role, index) => `<label>${role} model adı<input id="debate-model-${index}" required value="${esc(config.model)}"></label>`).join('')}</div><label>Konu<textarea id="debate-topic" required rows="6"></textarea></label><button class="primary">Tartışmayı başlat</button></form>`;
  $('#multi-debate').onsubmit = action(async () => submit('debate', {topic: $('#debate-topic').value, models: [0, 1, 2].map(index => $('#debate-model-' + index).value)}));
}

function renderFinance() {
  const exchange = localState.exchange || {id: 'binance', sandbox: true};
  $('#content').innerHTML = heading('Borsa bağlantısı', 'Spot piyasa verilerini getir, bakiyeni gör ve miktarını belirlediğin emirleri gönder.') + `<div class="two"><form id="exchange-config" class="card"><label>Borsa<select id="exchange-id">${['binance', 'kraken', 'coinbase'].map(name => `<option ${exchange.id === name ? 'selected' : ''}>${name}</option>`).join('')}</select></label><label><input id="exchange-sandbox" type="checkbox" ${exchange.sandbox ? 'checked' : ''}> Test ortamı kullan</label><label>API anahtarı<input id="exchange-key" type="password" autocomplete="off"></label><label>API sırrı<input id="exchange-secret" type="password" autocomplete="off"></label><p class="hint">Anahtarlar sunucu oturumunun belleğinde tutulur. Test ortamı desteği borsaya bağlıdır. Test işaretini kaldırmak gerçek hesap bağlantısını seçer.</p><button class="primary">Bağlantıyı kaydet</button></form><div class="card"><h2>Piyasa ve bakiye</h2><label>Sembol<input id="exchange-symbol" value="BTC/USDT"></label><button id="exchange-price" class="secondary">Fiyatı getir</button> <button id="exchange-balance" class="secondary">Bakiyeyi getir</button><pre id="exchange-result"></pre></div></div><form id="exchange-order" class="card"><h2>Spot piyasa emri</h2><p>Seçili ortam ${exchange.sandbox ? 'test' : 'gerçek hesap'}. Tam yetki açıksa emir otomatik onaylanır.</p><label>İşlem yönü<select id="order-side"><option value="buy">Al</option><option value="sell">Sat</option></select></label><label>Varlık miktarı<input id="order-amount" type="number" step="any" min="0.00000001" required></label><button class="primary">Emri görev merkezine gönder</button></form>`;
  $('#exchange-config').onsubmit = action(async () => {await api('config', {exchange: {id: $('#exchange-id').value, sandbox: $('#exchange-sandbox').checked}, exchange_key: $('#exchange-key').value, exchange_secret: $('#exchange-secret').value});await updateState();renderFinance();toast('Borsa ayarları kaydedildi.');});
  $('#exchange-price').onclick = action(async () => {$('#exchange-result').textContent = JSON.stringify(await api('exchange?symbol=' + encodeURIComponent($('#exchange-symbol').value)), null, 2);});
  $('#exchange-balance').onclick = action(async () => {$('#exchange-result').textContent = JSON.stringify(await api('exchange?balance=1'), null, 2);});
  $('#exchange-order').onsubmit = action(async () => submit('exchange_order', {symbol: $('#exchange-symbol').value, side: $('#order-side').value, amount: $('#order-amount').value}));
}

function fullAccessEnabled(){return localState.full_access_enabled===true||localState.full_access_until*1000>Date.now();}
