/* Push-to-talk using the local Whisper, model and Piper services. */
let microphoneRecorder = null;
let microphoneStream = null;
let microphoneBusy = false;
let voicePlayer = null;
const renderJarvisBeforeLocal = renderJarvis;
renderJarvis = function () {
  renderJarvisBeforeLocal();
  if (!serviceReady) return;
  const local = document.createElement('section');
  local.className='card local-voice';
  local.innerHTML='<h2>Yerel sesli konuşma</h2><p>Mikrofon kaydını yerel Whisper çözer. Yanıtı seçtiğin model üretir ve Piper seslendirir.</p><div class="dialog-actions"><button id="local-mic" class="primary">Mikrofonla konuş</button><button id="local-voice-stop" class="secondary">Durdur</button></div><p id="local-voice-status" role="status">Hazır</p><div id="local-voice-result" class="message"></div><p class="hint">Whisper ve Piper kurulumu gerekir. Model bağlantısı yerel seçilirse konuşma bu bilgisayarda işlenir.</p>';
  $('#content').append(local);
  $('#local-mic').onclick=action(toggleLocalMicrophone);
  $('#local-voice-stop').onclick=action(async()=>{
    stopMicrophone();
    if(voicePlayer){voicePlayer.pause();voicePlayer=null;}
    if(local.dataset.job)await api('cancel',{id:local.dataset.job});
    local.dataset.cancelled='true';
    $('#local-voice-status').textContent='Durduruldu';
  });
};
function stopMicrophone(){
  if(microphoneRecorder?.state==='recording')microphoneRecorder.stop();
  microphoneStream?.getTracks().forEach(track=>track.stop());
  microphoneStream=null;
}
async function toggleLocalMicrophone(){
  if(microphoneRecorder?.state==='recording'){microphoneRecorder.stop();return;}
  if(microphoneBusy)return;
  if(typeof MediaRecorder==='undefined')throw new Error('Tarayıcı ses kaydını desteklemiyor.');
  if(!navigator.mediaDevices?.getUserMedia)throw new Error('Tarayıcı mikrofon kaydını desteklemiyor.');
  const section=document.querySelector('.local-voice');
  section.dataset.cancelled='false';
  microphoneStream=await navigator.mediaDevices.getUserMedia({audio:true});
  const chunks=[];
  const mimeType=['audio/webm;codecs=opus','audio/webm','audio/mp4'].find(type=>MediaRecorder.isTypeSupported(type));
  microphoneRecorder=new MediaRecorder(microphoneStream,mimeType?{mimeType}:{});
  const recorder=microphoneRecorder;
  recorder.ondataavailable=event=>{if(event.data.size)chunks.push(event.data);};
  recorder.onstop=()=>{
    microphoneStream?.getTracks().forEach(track=>track.stop());microphoneStream=null;
    microphoneRecorder=null;
    if(section.dataset.cancelled!=='true')handleLocalRecording(chunks,recorder.mimeType,section).catch(error=>{toast(error.message);if($('#local-voice-status'))$('#local-voice-status').textContent='Hata · '+error.message;});
    if($('#local-mic'))$('#local-mic').textContent='Mikrofonla konuş';
  };
  recorder.start();
  $('#local-mic').textContent='Kaydı bitir ve gönder';
  $('#local-voice-status').textContent='Dinliyorum…';
}
async function handleLocalRecording(chunks,mimeType,section){
  if(!chunks.length)return;
  microphoneBusy=true;
  const button=$('#local-mic');if(button)button.disabled=true;
  try{
    const extension=mimeType.includes('mp4')?'m4a':'webm';
    const file=new File(chunks,['mikrofon-',Date.now(),'.',extension].join(''),{type:mimeType});
    const uploaded=await uploadFile(file);
    await syncConfig();
    const queued=await api('job',{kind:'voice_conversation',payload:{file:uploaded.name,language:'tr'}});
    section.dataset.job=queued.id;
    while(section.isConnected&&section.dataset.cancelled!=='true'){
      const {job}=await api('job?id='+queued.id);
      if(!section.isConnected||section.dataset.cancelled==='true')break;
      if($('#local-voice-status'))$('#local-voice-status').textContent=statusText(job.status);
      if(job.status==='completed'){
        const result=job.result;
        $('#local-voice-result').textContent='Sen\n'+result.transcript+'\n\nFRIDAY\n'+result.answer;
        if(result.speech){voicePlayer=new Audio(artifactURL(result.speech));await voicePlayer.play().catch(()=>toast('Tarayıcı sesi otomatik başlatmadı. Üretimler ekranından ses dosyasını açabilirsin.'));}
        else if(result.speech_error)toast(result.speech_error);
        chats.unshift({id:Date.now(),title:result.transcript.slice(0,55),messages:[{role:'user',content:result.transcript},{role:'assistant',content:result.answer}],project_id:activeProject||null});save();
        break;
      }
      if(['failed','cancelled','interrupted'].includes(job.status))throw new Error(job.error||'Sesli konuşma durduruldu.');
      await new Promise(resolve=>setTimeout(resolve,1000));
    }
  }finally{microphoneBusy=false;if(button?.isConnected)button.disabled=false;}
}
const voiceNavigate=navigate;
navigate=function(target){if(target!=='FRIDAY Mod'){const section=document.querySelector('.local-voice');if(section)section.dataset.cancelled='true';stopMicrophone();voicePlayer?.pause();}return voiceNavigate(target);};
window.addEventListener('beforeunload',stopMicrophone);
