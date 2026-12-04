/* Task restart, connection verification and stable log inspection. */
let connectionTestsRunning = new Set();
const reliabilityProviders = providersPage;
const reliabilitySettings = referenceSettings;
function connectionLabel(result){
 if(!result)return 'Henüz test edilmedi';
 return (result.status==='success'?'Son test başarılı':'Son test hata verdi')+' · '+new Date(result.checked_at*1000).toLocaleString('tr-TR');
}
function connectionResult(id){return (localState.connection_checks||[]).find(item=>item.provider_id===id);}
async function testConnection(id,button,output){
 if(connectionTestsRunning.has(id))return;
 needLocal();connectionTestsRunning.add(id);
 if(button){button.disabled=true;button.textContent='Model yanıtı bekleniyor…';}
 try{
   const result=await api('provider-test',{id});await updateState();
   if(output?.isConnected){output.className='connection-test-result '+(result.status==='success'?'success':'error');output.textContent=connectionLabel(result)+'\n'+(result.status==='success'?result.model+' · '+result.latency_ms+' ms\n'+result.response:result.error);}
   toast(result.status==='success'?'Model bağlantısı doğrulandı.':'Bağlantı testi hata verdi. Ayrıntıyı kontrol et.');
 }finally{connectionTestsRunning.delete(id);if(button?.isConnected){button.disabled=false;button.textContent='Bağlantıyı test et';}}
}
providersPage=async function(){
 await reliabilityProviders();
 if(page!=='Sağlayıcılar'||!serviceReady)return;
 document.querySelectorAll('[data-edit-provider]').forEach(edit=>{
   const id=edit.dataset.editProvider;
   const container=edit.closest('article');if(!container)return;
   const button=document.createElement('button');button.className='secondary';button.textContent='Bağlantıyı test et';
   const result=document.createElement('pre');result.className='connection-test-result';result.textContent=connectionLabel(connectionResult(id));
   button.onclick=action(()=>testConnection(id,button,result));const clear=document.createElement('button');clear.className='secondary';clear.textContent='Oturum anahtarını kaldır';clear.onclick=action(async()=>{const provider=localState.providers.find(item=>item.id===id);await api('provider',{...provider,clear_key:true,key:''});await updateState();providersPage();});container.append(button,clear,result);
 });
};
referenceSettings=function(){
 reliabilitySettings();
 const section=document.createElement('section');section.className='reference-panel connection-default';
 section.innerHTML='<h2>Sohbet modeli bağlantısı</h2><p>Seçili modelden kısa bir yanıt isteyerek API adresini ve oturum anahtarını doğrula.</p><button class="primary" id="verify-default-model">Bağlantıyı test et</button> <button class="secondary" id="clear-default-key">Oturum anahtarını kaldır</button><pre id="verify-default-result" class="connection-test-result"></pre>';
 $('#content').append(section);
 $('#verify-default-result').textContent=connectionLabel(connectionResult('default'));
 $('#clear-default-key').onclick=action(async()=>{needLocal();const provider=config.provider;apiKey='';await syncConfig();await api('config',{provider,key:'',clear_key:true});await updateState();referenceSettings();$('#connection').textContent='Oturum anahtarı kaldırıldı';toast('Oturum anahtarı kaldırıldı.');});
 $('#verify-default-model').onclick=action(async()=>{needLocal();await syncConfig();await testConnection('default',$('#verify-default-model'),$('#verify-default-result'));});
};
loadJob=async function(){
 const identifier=activeJob;if(!identifier)return;
 try{
   const result=await api('job?id='+encodeURIComponent(identifier));
   const target=$('#job-detail');if(!target||activeJob!==identifier)return;
   const snapshot=JSON.stringify([identifier,result.job.updated,result.job.status,result.events.at(-1)?.seq]);
   if(target.dataset.snapshot===snapshot)return;
   const logBefore=target.querySelector('.job-log');const scroll=logBefore?.scrollTop||0;const atBottom=!logBefore||logBefore.scrollHeight-logBefore.clientHeight-logBefore.scrollTop<35;
   const job=result.job;
   target.innerHTML=`<div class="job-detail-toolbar"><span class="tag">${statusText(job.status)}</span><button class="secondary" id="export-job-log">Günlüğü indir</button>${['failed','cancelled','interrupted'].includes(job.status)?'<button class="primary" id="restart-job">Yeniden başlat</button>':''}</div><h3>Canlı işlem günlüğü</h3>${job.payload?.retry_of?`<p class="hint">Önceki deneme · ${esc(job.payload.retry_of)}</p>`:''}${job.error?`<p class="error">${esc(job.error)}</p>`:''}<pre class="job-log">${esc(result.events.map(event=>new Date(event.created*1000).toLocaleTimeString('tr-TR')+'  '+event.message).join('\n\n'))}</pre>${(job.result?.artifacts||[]).map(name=>`<p><a class="artifact-link" href="${artifactURL(name)}">${esc(name)}</a></p>`).join('')}${job.result?.url?`<a class="artifact-link" href="${esc(job.result.url)}" target="_blank" rel="noopener">Yüklenen videoyu aç</a>`:''}`;
   target.dataset.snapshot=snapshot;
   const log=target.querySelector('.job-log');log.scrollTop=atBottom?log.scrollHeight:scroll;
   $('#export-job-log').onclick=()=>download(JSON.stringify({id:job.id,kind:job.kind,status:job.status,error:job.error,result:job.result,events:result.events},null,2),'workspace-gorev-'+job.id+'.json');
   if($('#restart-job'))$('#restart-job').onclick=action(()=>restartJobFromDetails(job));
 }catch(error){toast(error.message);}
};
async function restartJobFromDetails(job){
 const external=['youtube_upload','youtube_metadata','exchange_order','budget_order'].includes(job.kind)||(job.kind==='pipeline'&&job.payload?.auto_publish);
 if(!external){await createJobRestart(job.id,false);return;}
 const dialog=makeDialog('İşlem sonucunu kontrol et',`<p>Bu görev yayın veya borsa hesabında işlem yapabilir. Bağlantı kesilmeden önce işlem tamamlanmış olabilir.</p><p>Hesabındaki son sonucu kontrol ettikten sonra yeniden başlat. Kaydedilmiş başarılı işlem sonucu varsa uygulama bu sonucu kullanır.</p><pre>${esc(JSON.stringify({kind:job.kind,file:job.payload?.file,title:job.payload?.title,symbol:job.payload?.symbol,amount:job.payload?.amount},null,2))}</pre><button class="primary" id="confirm-job-restart">Kontrol ettim, yeniden başlat</button>`);
 dialog.querySelector('#confirm-job-restart').onclick=action(async()=>{await createJobRestart(job.id,true);});
}
async function createJobRestart(id,acknowledged){
 const button=$('#restart-job');if(button)button.disabled=true;
 try{const result=await api('job-restart',{id,acknowledged});activeJob=result.id;await updateState();navigate('Görev Merkezi');referenceTaskOpen=true;referenceTasks();toast('Yeni deneme sıraya alındı.');}
 finally{if(button?.isConnected)button.disabled=false;}
}
