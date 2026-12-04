/* Screen recording controls, with microphone mixing and local persistence. */
let screenSession = null;
let screenTimer = null;
const recorderRender = render;
render = function () {
  if (page === 'Ekran Kaydı') {
    document.body.classList.remove('chat-layout-active');
    renderScreenRecorder();
    refreshAuthority();
    return;
  }
  return recorderRender();
};
function recorderClock() {
  if (!screenSession) return '00:00';
  const duration = screenSession.elapsed + (screenSession.running ? performance.now()-screenSession.resumed : 0);
  const seconds = Math.floor(duration/1000);
  return Math.floor(seconds/60).toString().padStart(2,'0') + ':' + (seconds%60).toString().padStart(2,'0');
}
function renderScreenRecorder() {
  const active=!!screenSession;
  const paused=active&&screenSession.recorder.state==='paused';
  $('#content').innerHTML=heading('Ekran Kaydı','Pencere, tarayıcı sekmesi veya ekranı seçerek kaydet.')+`<div class="card recorder-toolbar"><div class="recorder-buttons"><button id="screen-toggle" class="${active?'record-end':'primary'}">${active?'Kaydı bitir':'Kaydı başlat'}</button><button id="screen-pause" class="secondary" ${active?'':'disabled'}>${paused?'Devam et':'Duraklat'}</button><button id="screen-snapshot" class="secondary" ${active?'':'disabled'}>Ekran görüntüsü</button></div><b id="recorder-clock">${recorderClock()}</b></div><div class="card"><div class="two"><label>Çözünürlük<select id="screen-resolution" ${active?'disabled':''}><option value="1280,720">1280 × 720</option><option value="1920,1080">1920 × 1080</option><option value="2560,1440">2560 × 1440</option></select></label><label>Kare hızı<select id="screen-fps" ${active?'disabled':''}><option>30</option><option>24</option><option>60</option></select></label></div><label><input id="screen-audio" type="checkbox" checked ${active?'disabled':''}> Seçilen kaynağın sesini kaydet</label><label><input id="screen-microphone" type="checkbox" ${active?'disabled':''}> Mikrofonu da kaydet</label><p class="hint">Kaynak sesinin paylaşımı tarayıcı ve seçilen pencereye bağlıdır. Kayıt WebM veya tarayıcının desteklediği MP4 biçiminde oluşur. Bu pencere odaktayken Ctrl + Shift + F9 başlat/bitir, F10 duraklat/devam et.</p><p id="screen-info" class="hint">${active?esc(screenSession.info):'Kayıt başlatıldığında tarayıcı kaynak seçimini açar.'}</p></div><h2>Kayıtlar</h2><div id="recordings"></div>`;
  $('#screen-toggle').onclick=action(async()=>{if(screenSession)stopScreenRecording();else await startScreenRecording();});
  $('#screen-pause').onclick=()=>{
    const recorder=screenSession?.recorder;
    if(recorder?.state==='recording')recorder.pause();else if(recorder?.state==='paused')recorder.resume();
  };
  $('#screen-snapshot').onclick=action(takeScreenSnapshot);
  showRecordings();
}
async function startScreenRecording() {
  if (!navigator.mediaDevices?.getDisplayMedia || typeof MediaRecorder==='undefined') throw new Error('Tarayıcı ekran kaydını desteklemiyor.');
  const [width,height]=$('#screen-resolution').value.split(',').map(Number);
  const fps=Number($('#screen-fps').value);
  const includeAudio=$('#screen-audio').checked;
  const includeMicrophone=$('#screen-microphone').checked;
  let display,microphone,audioContext;
  try{
    display=await navigator.mediaDevices.getDisplayMedia({video:{frameRate:fps},audio:includeAudio});
    const track=display.getVideoTracks()[0];
    await track.applyConstraints({width:{max:width},height:{max:height},frameRate:{max:fps}}).catch(()=>{});
    let sound=display.getAudioTracks();
    if(includeMicrophone){
      microphone=await navigator.mediaDevices.getUserMedia({audio:true});
      audioContext=new AudioContext();
      const mix=audioContext.createMediaStreamDestination();
      if(sound.length)audioContext.createMediaStreamSource(new MediaStream(sound)).connect(mix);
      audioContext.createMediaStreamSource(microphone).connect(mix);
      sound=mix.stream.getAudioTracks();
    }
    const stream=new MediaStream([...display.getVideoTracks(),...sound]);
    const supported=['video/webm;codecs=vp9,opus','video/webm;codecs=vp8,opus','video/webm','video/mp4'].find(type=>MediaRecorder.isTypeSupported(type));
    const recorder=new MediaRecorder(stream,supported?{mimeType:supported}:{});
    const preview=document.createElement('video');preview.muted=true;preview.playsInline=true;preview.hidden=true;preview.srcObject=display;document.body.append(preview);await preview.play();
    const settings=track.getSettings();
    const session={recorder,display,microphone,audioContext,preview,chunks:[],elapsed:0,resumed:performance.now(),running:true,info:(settings.width||'?')+' × '+(settings.height||'?')+' · '+Math.round(settings.frameRate||fps)+' FPS'};
    screenSession=session;
    if(serviceReady){session.disk=await api('recording-start',{mime_type:recorder.mimeType});session.sequence=0;session.uploadChain=Promise.resolve();}
    recorder.ondataavailable=event=>{
      if(!event.data.size)return;
      session.chunks.push(event.data);
      if(session.disk){const sequence=session.sequence++;session.uploadChain=session.uploadChain.then(async()=>{
        const response=await fetch('/api/recording-chunk?id='+session.disk.id+'&sequence='+sequence,{method:'POST',headers:{'X-FRIDAY-Token':window.FRIDAY_TOKEN},body:event.data});
        if(!response.ok)throw new Error((await response.json()).error||'Kayıt parçası kaydedilemedi.');
      }).catch(error=>{session.diskError=error;});}
    };
    recorder.onpause=()=>{session.elapsed+=performance.now()-session.resumed;session.running=false;if(page==='Ekran Kaydı')renderScreenRecorder();};
    recorder.onresume=()=>{session.resumed=performance.now();session.running=true;if(page==='Ekran Kaydı')renderScreenRecorder();};
    recorder.onstop=()=>finishScreenRecording(session).catch(error=>toast(error.message));
    track.onended=()=>{if(recorder.state!=='inactive')recorder.stop();};
    recorder.start(1000);
    screenTimer=setInterval(()=>{if($('#recorder-clock'))$('#recorder-clock').textContent=recorderClock();},250);
    renderScreenRecorder();
  }catch(error){if(screenSession?.display===display){screenSession.preview.remove();screenSession=null;}display?.getTracks().forEach(track=>track.stop());microphone?.getTracks().forEach(track=>track.stop());audioContext?.close();throw error;}
}
function stopScreenRecording(){if(screenSession?.recorder.state!=='inactive')screenSession?.recorder.stop();}
async function finishScreenRecording(session){
  clearInterval(screenTimer);screenTimer=null;
  session.display.getTracks().forEach(track=>track.stop());session.microphone?.getTracks().forEach(track=>track.stop());await session.audioContext?.close();session.preview.remove();
  if(screenSession===session)screenSession=null;
  const type=session.recorder.mimeType||'video/webm';
  const name='workspace-ekran-'+Date.now()+(type.includes('mp4')?'.mp4':'.webm');
  const blob=new Blob(session.chunks,{type});
  recordings.push({name,url:URL.createObjectURL(blob)});
  if(page==='Ekran Kaydı')renderScreenRecorder();
  if(session.disk){
    await session.uploadChain;
    if(!session.diskError){await api('recording-finish',{id:session.disk.id,chunks:session.sequence});await updateState();toast('Kayıt diske kaydedildi. Üretimler ekranından açabilirsin.');return;}
    toast('Kayıt hazır. Disk bağlantısı kesildiği için Kayıtlar bölümünden indir.');return;
  }
  if(serviceReady&&blob.size<=64*1024*1024){try{await uploadFile(new File([blob],name,{type}));await updateState();toast('Kayıt Üretimler ekranına kaydedildi.');}catch(error){toast('Kayıt hazır. Yerel kayıt işlemi başarısız oldu. '+error.message);}}
  else toast('Kayıt hazır. Kayıtlar bölümünden indir.');
}
async function takeScreenSnapshot(){
  if(!screenSession)throw new Error('Önce ekran paylaşımını başlat.');
  const video=screenSession.preview;
  const canvas=document.createElement('canvas');canvas.width=video.videoWidth;canvas.height=video.videoHeight;
  if(!canvas.width||!canvas.height)throw new Error('Ekran görüntüsü henüz hazır değil.');
  canvas.getContext('2d').drawImage(video,0,0);
  const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
  if(!blob)throw new Error('Görüntü oluşturulamadı.');
  const name='workspace-ekran-goruntusu-'+Date.now()+'.png';
  if(serviceReady){await uploadFile(new File([blob],name,{type:'image/png'}));await updateState();toast('Ekran görüntüsü Üretimler alanına kaydedildi.');}
  else{const url=URL.createObjectURL(blob);const link=document.createElement('a');link.href=url;link.download=name;link.click();setTimeout(()=>URL.revokeObjectURL(url),2000);}
}
document.addEventListener('keydown',event=>{
  if(page!=='Ekran Kaydı')return;
  if(event.ctrlKey&&event.shiftKey&&event.code==='F9'){event.preventDefault();$('#screen-toggle')?.click();}
  if(event.code==='F10'&&screenSession){event.preventDefault();$('#screen-pause')?.click();}
});
window.addEventListener('beforeunload',event=>{if(screenSession){event.preventDefault();event.returnValue='';}});
