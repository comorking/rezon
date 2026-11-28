import {download} from './beta-export.mjs';

const fixtures = {
  confluence: {operation:'article.draft', subject:'Порядок согласования закупки', workspace:'SYNTHETIC-KB'},
  '1c-docflow': {operation:'approval.draft', subject:'Согласование исключения по закупке', workflow:'SYNTHETIC-APPROVAL'},
  erp: {operation:'work-item.draft', subject:'Проверить отклонение бюджета перевозки', queue:'SYNTHETIC-OPS'},
  aviation: {operation:'handover.draft', subject:'Передать открытый вопрос следующей смене', team:'SYNTHETIC-MAINTENANCE'},
};

export function demoPackage(connector){
  if(!Object.hasOwn(fixtures,connector))throw new Error('Неизвестный коннектор.');
  return {synthetic:true, schema_version:1, connector, status:'draft', external_delivery:false, ...fixtures[connector]};
}

export function attachmentText(name, content, current, maxLength){
  const block = 'Фрагмент файла «'+name.replace(/[\r\n]/g,' ')+'»:\n'+content.trim();
  const prefix = current.trimEnd()?current.trimEnd()+'\n\n':'';
  if(prefix.length+block.length>maxLength)throw new Error('Фрагмент и вопрос вместе должны помещаться в поле ввода.');
  return prefix+block;
}

export function enableTools({input,notice}){
  const get=id=>document.getElementById(id);
  const area=get('beta-capture');
  const voice=get('beta-voice');
  const file=get('beta-file');
  let recorder, recordingTimer, audioUrl, permissionPending=false;

  function show(...nodes){
    area.replaceChildren(...nodes);
    area.hidden=false;
  }
  function clearAudio(){
    if(audioUrl){URL.revokeObjectURL(audioUrl);audioUrl=null}
  }
  get('beta-input-tools').hidden=false;
  get('beta-attach').onclick=()=>file.click();
  file.onchange=async ()=>{
    const selected=file.files[0];
    file.value='';
    if(!selected)return;
    if(!/\.(txt|md|csv|json)$/i.test(selected.name)||selected.size>32768){notice('Выберите TXT, MD, CSV или JSON размером до 32 КБ.',true);return}
    try{
      const content=new TextDecoder('utf-8',{fatal:true}).decode(await selected.arrayBuffer()).trim();
      if(!content)throw new Error('Файл пуст.');
      const draft=document.createElement('textarea');
      draft.value=content.slice(0,1500);
      draft.setAttribute('aria-label','Фрагмент файла для вопроса');
      const hint=document.createElement('p');
      hint.textContent=selected.name+(content.length>1500?' · первые 1500 символов.':'')+' Проверьте фрагмент перед вставкой.';
      const add=document.createElement('button');
      add.type='button';add.className='inline';add.textContent='Вставить фрагмент';
      add.onclick=()=>{
        try{
          const fragment=draft.value.trim();
          if(!fragment)throw new Error('Введите текст фрагмента.');
          input.value=attachmentText(selected.name,fragment,input.value,input.maxLength);
          input.dispatchEvent(new Event('input',{bubbles:true}));
          area.hidden=true;
          area.replaceChildren();
          input.focus();
        }catch(error){notice(error.message,true)}
      };
      show(hint,draft,add);
    }catch(error){notice(error instanceof TypeError?'Сохраните файл в кодировке UTF-8.':error.message,true)}
  };

  voice.onclick=async ()=>{
    if(recorder?.state==='recording'){recorder.stop();return}
    if(permissionPending)return;
    if(!navigator.mediaDevices?.getUserMedia||typeof MediaRecorder==='undefined'){
      notice('Этот браузер не поддерживает запись с микрофона.',true);return;
    }
    permissionPending=true;
    let stream;
    try{
      stream=await navigator.mediaDevices.getUserMedia({audio:true});
      clearAudio();
      const activeRecorder=new MediaRecorder(stream);
      recorder=activeRecorder;
      const chunks=[];
      recorder.ondataavailable=event=>{if(event.data.size)chunks.push(event.data)};
      recorder.onstop=()=>{
        clearTimeout(recordingTimer);
        stream.getTracks().forEach(track=>track.stop());
        voice.lastChild.textContent='Микрофон';
        const audio=document.createElement('audio');
        audio.controls=true;
        const recording=new Blob(chunks,{type:activeRecorder.mimeType});
        audioUrl=URL.createObjectURL(recording);
        audio.src=audioUrl;
        const save=document.createElement('a');
        const ext=recording.type.includes('mp4')?'m4a':recording.type.includes('ogg')?'ogg':'webm';
        save.href=audioUrl;
        save.download='rezon-voice.'+ext;
        save.textContent='Скачать запись';
        const hint=document.createElement('p');
        hint.textContent='Заметка остаётся в этой вкладке. Её можно прослушать или скачать. Чтобы задать вопрос агенту, введите текст.';
        show(hint,audio,save);
        recorder=null;
      };
      recorder.start();
      voice.lastChild.textContent='Остановить запись';
      show(document.createTextNode('Запись голосовой заметки · до 60 секунд'));
      recordingTimer=setTimeout(()=>{if(recorder.state==='recording')recorder.stop()},60000);
    }catch{
      stream?.getTracks().forEach(track=>track.stop());
      notice('Микрофон недоступен. Проверьте разрешение браузера.',true);
    }finally{permissionPending=false}
  };
  window.addEventListener('pagehide',()=>{
    if(recorder?.state==='recording')recorder.stop();
    clearAudio();
  },{once:true});
  get('plugin-export').onclick=()=>{
    const connector=get('plugin-type').value;
    download('rezon-'+connector+'-synthetic.json',JSON.stringify(demoPackage(connector),null,2)+'\n','application/json;charset=utf-8');
    notice('Синтетический пример скачан.');
  };
}
