/* FRIDAY's publishing, specialist, provider and media workspaces. */
const workstationPages = [
  ['⚔', 'Kod Arenası'], ['◈', 'Kanallar'], ['◷', 'Yayın Planı'], ['▤', 'Medya Araçları'],
  ['▥', 'Altyazı'], ['☁', 'Sağlayıcılar'], ['▣', 'Kanal Video Havuzu'],
  ['▧', 'FramePack'], ['▧', 'Görsel Üret'], ['◉', 'Termal Kontrol'], ['▱', 'Depolama'], ['◇', 'Güvenlik'], ['≡', 'İşlem İzleri']
];
extendedPages.push(...workstationPages);
nav.splice(nav.length - 1, 0, ...workstationPages);
let specialistCatalog = [];
const previousRender = render;
const previousTasks = renderTasks;
const previousAgent = renderAgent;
const previousYouTube = renderYouTube;
const previousComposer = composer;
composer = function () {
  const html = previousComposer();
  return html.replace('<option', '<option value="Otomatik">Otomatik · göreve göre seç</option><option');
};
const previousSend = send;
send = async function (event) {
  if (serviceReady && $('#agent')?.value === 'Otomatik') {
    event.preventDefault();
    const prompt = $('#prompt').value.trim();
    if (!prompt) return;
    try {await submit('auto', {prompt, project_id: activeProject || undefined});}
    catch (error) {toast(error.message);}
    return;
  }
  return previousSend(event);
};
render = function () {
  const custom = workstationPages.some(([, name]) => page === name) || (serviceReady && page === 'Ajanlar');
  if (!custom) return previousRender();
  if (!serviceReady) {$('#content').innerHTML = heading(page) + localNotice();return;}
  if (page === 'Kod Arenası') arenaPage();
  else if (page === 'Kanallar') channelsPage();
  else if (page === 'Yayın Planı') schedulePage();
  else if (page === 'Medya Araçları') mediaToolsPage();
  else if (page === 'Altyazı') subtitlesPage();
  else if (page === 'Sağlayıcılar') providersPage();
  else if (page === 'Depolama') storagePage();
  else if (page === 'Güvenlik') securityPage();
  else if (page === 'İşlem İzleri') tracesPage();
  else if (page === 'Kanal Video Havuzu') poolPage();
  else if (page === 'FramePack') framepackPage();
  else if (page === 'Görsel Üret') imagePage();
  else if (page === 'Termal Kontrol') thermalPage();
  else if (page === 'Ajanlar') specialistsPage();
};
function channelOptions() {
  return '<option value="">Otomatik eşleştir</option>' + (localState.channels || []).map(channel => `<option value="${channel.id}">${esc(channel.name)}</option>`).join('');
}
function providerOptions() {
  return '<option value="">Varsayılan model bağlantısı</option>' + (localState.providers || []).filter(provider => provider.enabled !== false).map(provider => `<option value="${provider.id}">${esc(provider.name)} · ${esc(provider.model)}</option>`).join('');
}
async function specialistsPage() {
  $('#content').innerHTML = heading('Uzman ajanlar', 'Ajanlar görev talimatlarını, model yönlendirmesini ve ortak araç altyapısını kullanır.') + '<div id="specialists"><p>Ajanlar okunuyor…</p></div>';
  try {
    if (!specialistCatalog.length) specialistCatalog = (await api('catalog')).agents;
    if (!$('#specialists')) return;
    $('#specialists').innerHTML = `<form class="card" id="specialist-form"><div class="two"><label>Uzmanlık<select id="specialist-role">${specialistCatalog.map(item => `<option value="${item.id}">${esc(item.name)}</option>`).join('')}</select></label><label>Proje<select id="specialist-project">${projectOptions(true)}</select></label></div><label>Görev<textarea id="specialist-prompt" required rows="6"></textarea></label><button class="primary">Ajanı başlat</button><button type="button" class="secondary" id="automatic-agent">Otomatik ajan seç</button></form><div class="grid">${specialistCatalog.map(item => `<article class="card"><h3>${esc(item.name)}</h3><p>${esc(item.instructions)}</p><button class="secondary" data-specialist="${item.id}">Bu ajanı seç</button></article>`).join('')}</div>`;
    $('#specialist-form').onsubmit = action(async () => submit('agent', {prompt: $('#specialist-prompt').value, role: $('#specialist-role').value, project_id: $('#specialist-project').value || undefined}));
    $('#automatic-agent').onclick = action(async () => {if (!$('#specialist-prompt').value.trim()) throw new Error('Önce bir görev yaz.');await submit('auto', {prompt: $('#specialist-prompt').value, project_id: $('#specialist-project').value || undefined});});
    document.querySelectorAll('[data-specialist]').forEach(button => button.onclick = () => {$('#specialist-role').value = button.dataset.specialist;$('#specialist-prompt').focus();$('#specialist-form').scrollIntoView({behavior: 'smooth'});});
  } catch (error) {toast(error.message);}
}
renderAgent = function () {
  previousAgent();
  const form = $('#agent-form');
  if (!form) return;
  const checkbox = document.createElement('label');
  checkbox.innerHTML = '<input type="checkbox" id="agent-auto"> Görevi otomatik yönlendir ve uygun uzmanı seç';
  form.querySelector('button.primary').before(checkbox);
  form.onsubmit = action(async () => {
    const project = $('#work-project').value;
    if (page === 'Kod Asistanı' && !project) throw new Error('Önce proje seç.');
    activeProject = project;localStorage.setItem('friday.project', project);
    await submit($('#agent-auto').checked ? 'auto' : page === 'Kendini Geliştir' ? 'improve' : 'agent', {prompt: $('#agent-prompt').value, project_id: project || undefined, role: page === 'Kod Asistanı' ? 'kod' : undefined});
  });
};
renderTasks = function () {
  previousTasks();
  document.querySelectorAll('[data-approval][data-allowed="true"]').forEach(button => {
    const always = document.createElement('button');
    always.className = 'secondary';always.textContent = 'Bu araca oturum boyunca izin ver';
    always.onclick = action(async () => {await api('approve', {id: button.dataset.approval, allowed: true, always: true});await updateState();});
    button.after(always);
  });
};
function arenaPage() {
  $('#content').innerHTML = heading('Kod arenası', 'Adaylar ayrı projelerde dosya ve test üretir. Hakem sonuçların kanıtlarını karşılaştırır.') + `<form class="card" id="arena-form"><div class="grid">${[0, 1, 2].map(index => `<label>Aday ${index + 1} model adı<input id="arena-${index}" ${index < 2 ? 'required' : ''} value="${index < 2 ? esc(config.model) : ''}"></label>`).join('')}</div><label>Hakem model adı<input id="arena-judge" value="${esc(config.model)}" required></label><label>Yazılım isteği<textarea id="arena-prompt" required rows="7"></textarea></label><p class="hint">Aday modeller kod ajanı yönlendirmesindeki sağlayıcıyı kullanır. Araç çağırma desteği gerekir. Dosya değişikliği ve test komutları Görev Merkezi içinde onaya sunulur.</p><button class="primary">Adayları çalıştır</button></form>`;
  $('#arena-form').onsubmit = action(async () => submit('arena', {prompt: $('#arena-prompt').value, models: [0, 1, 2].map(index => $('#arena-' + index).value.trim()).filter(Boolean), judge: $('#arena-judge').value}));
}
async function providersPage() {
  if (!specialistCatalog.length) specialistCatalog = (await api('catalog')).agents;
  if (page !== 'Sağlayıcılar') return;
  $('#content').innerHTML = heading('Sağlayıcılar ve model yönlendirme', 'Birden fazla yerel veya bulut model bağla. Her uzmanlık için kullanılacak modeli seç.') + `<div class="two"><form id="provider-form" class="card"><label>Bağlantı adı<input id="cloud-name" required placeholder="NVIDIA, Ollama, OpenRouter…"></label><label>OpenAI uyumlu API adresi<input id="cloud-endpoint" required type="url" placeholder="https://…/v1"></label><label>Model adı<input id="cloud-model" required></label><label>API anahtarı<input id="cloud-key" type="password" autocomplete="off"></label><button class="primary">Sağlayıcıyı kaydet</button><p class="hint">Anahtar sunucu oturumunun belleğinde tutulur. API adresi ve model adı kalıcı kaydedilir.</p></form><div class="card">${(localState.providers || []).map(provider => `<article class="task"><div><b>${esc(provider.name)}</b><p>${esc(provider.model)}<br>${esc(provider.endpoint)}</p></div><button class="secondary" data-edit-provider="${provider.id}">Düzenle / anahtar gir</button><button class="secondary" data-delete-provider="${provider.id}">Kaldır</button></article>`).join('') || '<p>Henüz ek sağlayıcı yok.</p>'}</div></div><form class="card" id="routing-form"><h2>Uzmanlığa göre model</h2><div class="grid">${specialistCatalog.map(role => `<label>${esc(role.name)}<select data-route="${role.id}">${providerOptions()}</select></label>`).join('')}</div><button class="primary">Yönlendirmeyi kaydet</button></form>`;
  let editing = '';
  document.querySelectorAll('[data-route]').forEach(select => select.value = localState.routing?.[select.dataset.route] || '');
  $('#provider-form').onsubmit = action(async () => {await api('provider', {id: editing || undefined, name: $('#cloud-name').value, endpoint: $('#cloud-endpoint').value, model: $('#cloud-model').value, key: $('#cloud-key').value, enabled: true});await updateState();providersPage();toast('Sağlayıcı kaydedildi.');});
  document.querySelectorAll('[data-edit-provider]').forEach(button => button.onclick = () => {const provider = localState.providers.find(item => item.id === button.dataset.editProvider);editing = provider.id;$('#cloud-name').value = provider.name;$('#cloud-endpoint').value = provider.endpoint;$('#cloud-model').value = provider.model;$('#cloud-key').value = '';$('#provider-form').scrollIntoView({behavior: 'smooth'});});
  document.querySelectorAll('[data-delete-provider]').forEach(button => button.onclick = action(async () => {await api('provider-delete', {id: button.dataset.deleteProvider});await updateState();providersPage();}));
  $('#routing-form').onsubmit = action(async () => {const routing = {};document.querySelectorAll('[data-route]').forEach(select => {if (select.value) routing[select.dataset.route] = select.value;});await api('config', {routing});await updateState();toast('Uzman model yönlendirmesi kaydedildi.');});
}
function channelsPage() {
  $('#content').innerHTML = heading('Kanal profilleri', 'Kanal alışkanlıklarını tanımla, hesap kimliğini bağla ve rakipleri analiz et.') + `<div class="two"><form id="channel-form" class="card"><label>Kanal adı<input id="channel-name" required></label><label>YouTube kanal kimliği<input id="channel-youtube" required placeholder="UC…"></label><label>Bağlı OAuth hesabının kanal kimliği<input id="channel-account" placeholder="UC…"></label><label>Konular ve anahtar kelimeler<textarea id="channel-topics" required placeholder="relaxation meditation ambient sleep"></textarea></label><div class="two"><label>Tercih edilen süre (saniye)<input type="number" id="channel-duration" value="180" min="1" max="86400" required></label><label>Bölge<input id="channel-region" value="TR" maxlength="2" required></label><label>Dil<input id="channel-language" value="tr" required></label><label>Görünürlük<select id="channel-privacy"><option value="private">Gizli</option><option value="unlisted">Liste dışı</option><option value="public">Herkese açık</option></select></label></div><label>Rakip kanal kimlikleri<textarea id="channel-competitors" placeholder="Her satıra bir UC kanal kimliği"></textarea></label><button class="primary">Kanal profilini kaydet</button></form><div class="card">${(localState.channels || []).map(channel => `<article class="task"><div><h3>${esc(channel.name)}</h3><p>${esc(channel.topics)}</p><span class="hint">${channel.duration} saniye · ${esc(channel.language)} · ${esc(channel.region)}</span></div><button class="secondary" data-edit-channel="${channel.id}">Düzenle</button><button class="secondary" data-analyze-channel="${channel.id}">Analiz et</button><button class="secondary" data-view-channel="${channel.id}">Son analizi göster</button></article>`).join('') || '<p>Kanal profili ekleyerek başla.</p>'}<div id="channel-analysis" class="message"></div></div></div>`;
  let editing = '';
  $('#channel-form').onsubmit = action(async () => {
    const profile = {id: editing || crypto.randomUUID(), name: $('#channel-name').value, youtube_id: $('#channel-youtube').value.trim(), account_channel_id: $('#channel-account').value.trim() || undefined, topics: $('#channel-topics').value, duration: Number($('#channel-duration').value), region: $('#channel-region').value.toUpperCase(), language: $('#channel-language').value, privacy: $('#channel-privacy').value, competitors: $('#channel-competitors').value.split(/\s+/).filter(Boolean)};
    if (!/^UC[A-Za-z0-9_-]+$/.test(profile.youtube_id)) throw new Error('YouTube kanal kimliğini UC ile başlayan biçimde gir.');
    await api('config', {channels: [...(localState.channels || []).filter(channel => channel.id !== profile.id), profile]});await updateState();channelsPage();
  });
  document.querySelectorAll('[data-edit-channel]').forEach(button => button.onclick = () => {const channel = localState.channels.find(item => item.id === button.dataset.editChannel);editing = channel.id;for (const [field, key] of [['name','name'],['youtube','youtube_id'],['account','account_channel_id'],['topics','topics'],['duration','duration'],['region','region'],['language','language'],['privacy','privacy']]) $('#channel-' + field).value = channel[key] || '';$('#channel-competitors').value = (channel.competitors || []).join('\n');$('#channel-form').scrollIntoView({behavior:'smooth'});});
  document.querySelectorAll('[data-analyze-channel]').forEach(button => button.onclick = action(async () => submit('channel_analysis', {channel_id: button.dataset.analyzeChannel})));
  document.querySelectorAll('[data-view-channel]').forEach(button => button.onclick = action(async () => {const result = await api('channel-analysis?id=' + encodeURIComponent(button.dataset.viewChannel));$('#channel-analysis').textContent = result.answer || 'Henüz analiz yok.';}));
}
function pipelinePayload() {
  return {prompt: $('#pipeline-prompt').value, music_prompt: $('#pipeline-music').value, count: Number($('#pipeline-count').value), duration: Number($('#pipeline-duration').value), channel_id: $('#pipeline-channel').value || undefined, clip_count: Number($('#pipeline-clips').value), music_count: Number($('#pipeline-tracks').value), auto_publish: $('#pipeline-publish').checked, publish_shorts: $('#pipeline-shorts').checked, plan_with_model: $('#pipeline-plan').checked};
}
renderYouTube = function () {
  previousYouTube();
  const extension = document.createElement('div');
  extension.innerHTML = `<label>Kanal<select id="pipeline-channel">${channelOptions()}</select></label><div class="two"><label>Her video için klip sayısı<input type="number" id="pipeline-clips" value="1" min="1" max="100" required></label><label>Her video için müzik sayısı<input type="number" id="pipeline-tracks" value="1" min="1" max="100" required></label></div><label><input id="pipeline-plan" type="checkbox"> Kanal analiziyle sahne komutunu modele planlat</label><label><input id="pipeline-publish" type="checkbox"> Üretim sonrası seçilen kanal hesabına yükle</label><label><input id="pipeline-shorts" type="checkbox"> Kısa videoyu da yükle</label><p class="hint">Kanal eşleşmesi belirsizse görev kanal seçimini ister. Yüklemeler Görev Merkezi'nde onaya sunulur. Tam yetki açıkken otomatik onaylanır.</p>`;
  $('#pipeline-form').querySelector('button.primary').before(extension);
  $('#pipeline-form').onsubmit = action(async () => submit('pipeline', pipelinePayload()));
  const schedule = document.createElement('div');
  schedule.innerHTML = '<label>Bu üretimi planla<input type="datetime-local" id="pipeline-due"></label><button type="button" id="pipeline-schedule" class="secondary">Üretimi ileri tarihe kaydet</button>';
  $('#pipeline-form').append(schedule);
  $('#pipeline-schedule').onclick = action(async () => {const due = new Date($('#pipeline-due').value).getTime() / 1000;if (!Number.isFinite(due)) throw new Error('Planlanacak zamanı seç.');await api('schedule', {title: $('#pipeline-prompt').value.slice(0,100), kind: 'pipeline', payload: pipelinePayload(), due});await updateState();navigate('Yayın Planı');});
  const edit = document.createElement('section');
  edit.innerHTML = `<form class="card" id="youtube-edit"><h2>Başlık ve açıklama düzenle</h2><label>Video kimliği<input id="edit-video-id" required></label><label>Yeni başlık<input id="edit-video-title"></label><label>Yeni açıklama<textarea id="edit-video-description"></textarea></label><label>Geri alınacak düzenlemenin görev kimliği<input id="edit-revert-job" placeholder="Geri almak istiyorsan doldur"></label><p class="hint">Düzenlemeden önce içerik onaya sunulur. Eski başlık ve açıklama geri alma için saklanır. Güncel OAuth izinleri için hesabı yeniden bağlaman gerekebilir.</p><button class="primary">Düzenlemeyi başlat</button></form>`;
  $('#content').append(edit);
  $('#youtube-edit').onsubmit = action(async () => submit('youtube_metadata', {video_id: $('#edit-video-id').value, title: $('#edit-video-title').value, description: $('#edit-video-description').value, revert_job: $('#edit-revert-job').value || undefined}));
};
function schedulePage() {
  $('#content').innerHTML = heading('Yayın ve görev planı', 'Planlar yerel diskte saklanır. Zamanı gelen işler uygulama sunucusu açıkken sıraya alınır.') + `<form class="card" id="schedule-form"><label>Görev başlığı<input id="schedule-title" required></label><label>İstek<textarea id="schedule-prompt" required></textarea></label><label>Başlangıç<input id="schedule-due" type="datetime-local" required></label><label>Tekrar<select id="schedule-interval"><option value="0">Bir kez</option><option value="3600">Saatlik</option><option value="86400">Günlük</option><option value="604800">Haftalık</option></select></label><button class="primary">Otomatik görevi planla</button><p class="hint">Video üretimini YouTube ekranından tüm parametreleriyle planlayabilirsin.</p></form><div class="card">${(localState.schedules || []).map(schedule => `<div class="task"><div><h3>${esc(schedule.title)}</h3><p>${new Date(schedule.due * 1000).toLocaleString('tr-TR')} · ${esc(schedule.kind)} · ${schedule.enabled ? 'Etkin' : 'Kapalı'}</p></div><button class="secondary" data-schedule="${schedule.id}" data-enabled="${schedule.enabled ? 'false' : 'true'}">${schedule.enabled ? 'Durdur' : 'Etkinleştir'}</button></div>`).join('') || '<p>Henüz planlanmış görev yok.</p>'}</div>`;
  $('#schedule-form').onsubmit = action(async () => {await syncConfig();await api('schedule', {title: $('#schedule-title').value, kind: 'auto', payload: {prompt: $('#schedule-prompt').value, project_id: activeProject || undefined}, due: new Date($('#schedule-due').value).getTime()/1000, interval_seconds: Number($('#schedule-interval').value)});await updateState();schedulePage();});
  document.querySelectorAll('[data-schedule]').forEach(button => button.onclick = action(async () => {await api('schedule-toggle', {id: button.dataset.schedule, enabled: button.dataset.enabled === 'true'});await updateState();schedulePage();}));
}
function mediaToolsPage() {
  $('#content').innerHTML = heading('Medya araçları', 'Dosyayı kes, sıkıştır, sesini ayır, görsel boyutunu değiştir veya yazısını oku.') + `<form id="media-tool-form" class="card"><label>Kaynak dosya<select id="tool-file" required><option value="">Dosya seç</option>${artifactsOptions()}</select></label><label>İşlem<select id="tool-operation"><option value="cut">Video kes</option><option value="compress">Video sıkıştır</option><option value="audio">Sesi ayır</option><option value="resize">Görseli boyutlandır</option><option value="pitch">Ses perdesini değiştir</option><option value="ocr">Görseldeki yazıyı oku</option></select></label><div class="grid"><label>Başlangıç (saniye)<input id="tool-start" type="number" value="0" min="0" step="any"></label><label>Kesilecek süre (saniye)<input id="tool-duration" type="number" value="10" min="0.01" step="any"></label><label>Genişlik<input id="tool-width" type="number" value="1280" min="16" max="8192"></label><label>Yükseklik<input id="tool-height" type="number" value="720" min="16" max="8192"></label><label>Perde (yarım ton)<input id="tool-pitch" type="number" value="0" min="-12" max="12"></label><label>OCR dilleri<input id="tool-language" value="tur+eng"></label></div><p class="hint">Medya işlemleri FFmpeg, yazı okuma Tesseract kullanır. Videoları birleştirmek için Kendi Dosyamdan ekranını aç.</p><button class="primary">İşlemi başlat</button></form>`;
  $('#media-tool-form').onsubmit = action(async () => submit('media_tool', {file: $('#tool-file').value, operation: $('#tool-operation').value, start: Number($('#tool-start').value), duration: Number($('#tool-duration').value), width: Number($('#tool-width').value), height: Number($('#tool-height').value), semitones: Number($('#tool-pitch').value), language: $('#tool-language').value}));
}
function subtitlesPage() {
  $('#content').innerHTML = heading('Altyazı ve çeviri', 'Konuşmayı zaman damgalarıyla çözümle, isteğe bağlı çevir ve SRT indir.') + `<form class="card" id="subtitle-form"><label>Ses veya video<select id="subtitle-file" required><option value="">Dosya seç</option>${artifactsOptions(item => /\.(wav|mp3|mp4|webm|mov|flac|m4a)$/i.test(item.name))}</select></label><label>Kaynak dil<input id="subtitle-language" value="tr" required></label><label>Çeviri hedef dili<input id="subtitle-target" placeholder="Boş bırakırsan kaynak dil korunur"></label><p class="hint">Deşifre faster-whisper ile yerelde çalışır. Çeviri, çeviri ajanına atadığın model sağlayıcısını kullanır.</p><button class="primary">Altyazıyı oluştur</button></form>`;
  $('#subtitle-form').onsubmit = action(async () => submit('subtitle', {file: $('#subtitle-file').value, language: $('#subtitle-language').value, target_language: $('#subtitle-target').value.trim() || undefined}));
}
function storagePage() {
  const size = localState.artifacts.reduce((sum, item) => sum + item.size, 0);
  $('#content').innerHTML = heading('Depolama ve yedekleme', 'Projelerini, üretimlerini ve uygulama veritabanını yedekleyebilirsin.') + `<div class="stat-grid"><div class="card"><span class="hint">Üretimler</span><h2>${localState.artifacts.length}</h2></div><div class="card"><span class="hint">Dosya alanı</span><h2>${(size / 1024**3).toFixed(2)} GB</h2></div><div class="card"><span class="hint">Projeler</span><h2>${localState.projects.length}</h2></div><div class="card"><span class="hint">Bilgi belgeleri</span><h2>${localState.documents.length}</h2></div></div><div class="card"><h2>Çalışma alanını yedekle</h2><p>Yedek dosyası veritabanı, proje dosyaları, üretimler ve dosya değişikliği yedeklerini içerir. ZIP'i Üretimler ekranından indirebilirsin.</p><button class="primary" id="backup-workspace">Yedek oluştur</button><p class="hint">Geri yüklemek için uygulamayı kapatıp yedekteki data klasörünü uygulamanın data klasörüne kopyala.</p></div><form class="card" id="storage-action"><h2>Dosya işlemi</h2><label>Üretim dosyası<select id="storage-file" required><option value="">Dosya seç</option>${artifactsOptions()}</select></label><label>İşlem<select id="storage-operation"><option value="copy">Kopyala</option><option value="rename">Yeniden adlandır</option><option value="trash">Çöp klasörüne taşı</option></select></label><label>Yeni dosya adı<input id="storage-new-name" placeholder="Örneğin yeni-video.mp4"></label><button class="secondary">İşlemi onaya gönder</button></form>`;
  $('#backup-workspace').onclick = action(async () => submit('backup', {}));
  $('#storage-action').onsubmit = action(async () => submit('file_action', {path: $('#storage-file').value, action: $('#storage-operation').value, new_name: $('#storage-new-name').value}));
}
function securityPage() {
  $('#content').innerHTML = heading('Yetkiler ve güvenlik', 'Araçlara verdiğin oturum izinlerini burada görebilir ve sıfırlayabilirsin.') + `<div class="card"><h2>Etkin oturum izinleri</h2><p>Tam yetki ${fullAccessEnabled() ? 'bu oturumda açık' : 'kapalı'}.</p><p>Oturum boyunca izin verilen araçlar ${(localState.approved_tools || []).map(esc).join(', ') || 'henüz yok'}.</p><button class="primary" id="reset-permissions">İzinleri sıfırla</button></div><div class="card"><h2>Proje güvenlik incelemesi</h2><label>Proje<select id="security-project">${projectOptions()}</select></label><button class="secondary" id="audit-project">Güvenlik ajanını başlat</button><p class="hint">Kod ve komutlar işletim sistemi kullanıcısının yetkileriyle çalışır. Her araç talebi Görev Merkezi içinde izlenebilir.</p></div>`;
  $('#reset-permissions').onclick = action(async () => {await api('permissions-reset', {});await updateState();securityPage();});
  $('#audit-project').onclick = action(async () => {if (!$('#security-project').value) throw new Error('Proje seç.');await submit('agent', {role: 'guvenlik', project_id: $('#security-project').value, prompt: 'Bu projede güvenlik incelemesi yap. Bulguları kanıtları ve dosya yollarıyla yaz. Düzeltmeleri onaya sun ve testlerini çalıştır.'});});
}
async function tracesPage() {
  $('#content').innerHTML = heading('İşlem izleri', 'Model, araç ve görev olayları yerel veritabanında tutulur.') + '<div class="card"><pre class="job-log" id="trace-output">Olaylar okunuyor…</pre></div>';
  try {const result = await api('logs');if ($('#trace-output')) $('#trace-output').textContent = result.events.map(event => new Date(event.created*1000).toLocaleString('tr-TR') + ' · ' + (event.job_id || '') + '\n' + event.message).join('\n\n');}
  catch (error) {toast(error.message);}
}
function poolPage() {
  $('#content').innerHTML = heading('Kanal video havuzu', 'Üretimler ekranındaki video ve müzikleri yeniden kullanarak yeni kurgu oluştur.') + `<div class="grid">${localState.artifacts.filter(item => /\.(mp4|webm|wav|mp3|flac)$/i.test(item.name)).map(item => `<article class="card"><span class="tag">${esc(item.name.split('.').pop())}</span><h3 class="filename">${esc(item.name)}</h3><p>${(item.size/1024**2).toFixed(1)} MB</p><a class="secondary" href="${artifactURL(item.name)}">İndir</a></article>`).join('') || '<p>Havuz henüz boş.</p>'}</div><button class="primary" id="reuse-pool">Havuzdan kurgu oluştur</button>`;
  $('#reuse-pool').onclick = () => navigate('Kendi Dosyamdan');
}
function framepackPage() {
  const engines = localState.engines;
  $('#content').innerHTML = heading('FramePack', 'ComfyUI üzerinde kurulu FramePack düğümlerini API workflow ile çalıştır.') + `<form class="card" id="framepack-form"><label>ComfyUI adresi<input id="framepack-endpoint" value="${esc(engines.framepack || engines.comfy || 'http://127.0.0.1:8188')}" required></label><label>FramePack API workflow JSON<textarea id="framepack-workflow" rows="9" required>${esc(engines.framepack_workflow ? JSON.stringify(engines.framepack_workflow, null, 2) : '')}</textarea><input type="file" id="framepack-file" accept=".json"></label><label>Üretim komutu<textarea id="framepack-prompt" required></textarea></label><p class="hint">Prompt alanında {{prompt}}, isteğe bağlı seed alanında "{{seed}}" kullan. İlgili FramePack modelleri ve ComfyUI düğümleri önceden kurulmuş olmalı.</p><button class="primary">Kaydet ve üret</button></form>`;
  $('#framepack-file').onchange = action(async event => {$('#framepack-workflow').value = await event.target.files[0].text();});
  $('#framepack-form').onsubmit = action(async () => {const workflow = JSON.parse($('#framepack-workflow').value);await api('config', {engines: {...engines, framepack: $('#framepack-endpoint').value, framepack_workflow: workflow}});await submit('comfy', {workflow, engine: 'framepack', prompt: $('#framepack-prompt').value});});
}
navigate(page);

function thermalPage() {
  const thermal = localState.thermal || {};
  $('#content').innerHTML = heading('Termal güç kontrolü', 'NVIDIA sıcaklığına göre GPU güç sınırını 10 W adımlarla ayarlar. Ölçüm aralığı 5 saniyedir.') + `<form id="thermal-form" class="card"><label>GPU numarası<input id="thermal-gpu" type="number" value="${thermal.gpu || 0}" min="0" required></label><label>Hedef sıcaklık (°C)<input id="thermal-temperature" type="number" value="${thermal.temperature || 65}" min="40" max="90" required></label><label>Üst güç sınırı (W)<input id="thermal-watts" type="number" value="${thermal.watts || 130}" min="1" required></label><label><input id="thermal-enabled" type="checkbox" ${thermal.enabled ? 'checked' : ''}> Otomatik güç kontrolünü etkinleştir</label><p class="hint">Destekleyen NVIDIA GPU, nvidia-smi ve yönetici yetkisi gerekir. Hedef sıcaklık aşılırsa güç sınırı düşürülür. 5 °C altına inildiğinde seçilen üst sınıra doğru yükselir. Isı donanım ve soğutmaya bağlıdır. Kontrolü kapattıktan sonra son uygulanan güç sınırı sürücüde kalabilir.</p><button class="primary">Ayarı uygula</button><pre>${esc(JSON.stringify(localState.thermal_status || {}, null, 2))}</pre></form>`;
  $('#thermal-form').onsubmit = action(async () => {await api('config', {thermal: {gpu: Number($('#thermal-gpu').value), temperature: Number($('#thermal-temperature').value), watts: Number($('#thermal-watts').value), enabled: $('#thermal-enabled').checked}});await updateState();thermalPage();toast('Termal kontrol ayarı kaydedildi.');});
}

const previousEngines = renderEngines;
renderEngines = function () {
  previousEngines();
  const image = document.createElement('section');
  image.innerHTML = `<form class="card" id="image-workflow-form"><h2>Görsel üretim workflow’u</h2><label>ComfyUI API workflow JSON<textarea id="image-workflow" rows="8">${esc(localState.engines.image_workflow ? JSON.stringify(localState.engines.image_workflow,null,2) : '')}</textarea><input type="file" id="image-workflow-file" accept=".json"></label><p class="hint">Görsel üretim prompt alanında {{prompt}} kullan. ComfyUI üzerindeki modeller ve düğümler kurulu olmalı.</p><button class="primary">Görsel workflow’unu kaydet</button></form>`;
  $('#content').append(image);
  $('#image-workflow-file').onchange = action(async event => {$('#image-workflow').value = await event.target.files[0].text();});
  $('#image-workflow-form').onsubmit = action(async () => {await api('config',{engines:{...localState.engines,image_workflow:JSON.parse($('#image-workflow').value)}});await updateState();toast('Görsel workflow kaydedildi.');});
};
function imagePage() {
  $('#content').innerHTML = heading('Görsel üret', 'ComfyUI görsel workflow’unu kullanarak üretim yap.') + `<form id="image-form" class="card"><label>Görsel tarifi<textarea id="image-prompt" required rows="7"></textarea></label><p class="hint">Motorlar ekranına görsel API workflow’unu ekle.</p><button class="primary">Görsel üretimini başlat</button></form>`;
  $('#image-form').onsubmit = action(async () => {if (!localState.engines.image_workflow) throw new Error('Önce Motorlar ekranına görsel workflow ekle.');await submit('comfy',{workflow:localState.engines.image_workflow,prompt:$('#image-prompt').value,engine:'comfy'});});
}
const previousProjects = renderProjects;
renderProjects = function () {
  previousProjects();
  const form = document.createElement('form');
  form.className = 'card';form.id = 'existing-project';
  form.innerHTML = '<h2>Mevcut klasörle çalış</h2><label>Proje adı<input id="existing-project-name" required></label><label>Bilgisayarındaki klasörün tam yolu<input id="existing-project-path" required placeholder="C:\\Users\\…\\projem"></label><p class="hint">Kod ajanı seçtiğin klasörün dosyalarını okur ve değişiklikleri onaya sunar.</p><button class="primary">Klasörü proje olarak bağla</button>';
  $('#content').append(form);
  form.onsubmit = action(async () => {const result = await api('project',{name:$('#existing-project-name').value,root_path:$('#existing-project-path').value});activeProject=result.id;localStorage.setItem('friday.project',activeProject);await updateState();renderProjects();});
};
const previousPool = poolPage;
poolPage = function () {
  previousPool();
  const form = document.createElement('form');form.className='card';
  form.innerHTML='<h2>Kaynak klasöründen al</h2><label>Klasörün tam yolu<input id="source-media-folder" required placeholder="D:\\Videolar"></label><p class="hint">Video, ses ve görseller çalışma alanına kopyalanır. Aynı dosya tekrar alındığında var olan kopya kullanılır.</p><button class="primary">Klasördeki kaynakları al</button>';
  $('#content').append(form);
  form.onsubmit=action(async()=>submit('import_media',{folder:$('#source-media-folder').value}));
};
const previousFinance = renderFinance;
renderFinance = function () {
  previousFinance();
  const form=document.createElement('form');form.className='card';
  form.innerHTML='<h2>Bütçeli otomatik spot alım</h2><label>Strateji adı<input id="budget-title" required></label><label>Sembol<input id="budget-symbol" value="BTC/USDT" required></label><div class="grid"><label>Toplam kotasyon bütçesi<input id="budget-total" type="number" step="any" min="0.01" required></label><label>Emir başına kotasyon tutarı<input id="budget-step" type="number" step="any" min="0.01" required></label><label>Üst alış fiyatı<input id="budget-price" type="number" step="any" min="0.00000001" required></label></div><label>Başlangıç<input id="budget-due" type="datetime-local" required></label><label>Aralık (dakika)<input id="budget-interval" type="number" min="1" value="60" required></label><p class="hint">Seçili borsa ve test/gerçek hesap ayarını kullanır. Limit alım emri oluşturur. Bütçe, emir tutarları için ayrılır. İşlem ücretleri ayrıca hesaplanır. Ağ yanıtı belirsizse otomatik devamı durdurur. Açık veya iptal edilmiş emirlerin ayrılan bütçesi otomatik geri eklenmez. Emirler Görev Merkezi içinde onaya sunulur. Tam yetki açıkken otomatik onaylanır.</p><button class="primary">Bütçeli alımı planla</button>';
  $('#content').append(form);
  form.onsubmit=action(async()=>{await api('schedule',{title:$('#budget-title').value,kind:'budget_order',due:new Date($('#budget-due').value).getTime()/1000,interval_seconds:Number($('#budget-interval').value)*60,payload:{strategy_id:crypto.randomUUID(),symbol:$('#budget-symbol').value,budget:$('#budget-total').value,per_order:$('#budget-step').value,max_price:$('#budget-price').value}});await updateState();navigate('Yayın Planı');});
};
