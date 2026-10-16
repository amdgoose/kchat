(()=>{
  const button=document.getElementById('voice-record'),prompt=document.getElementById('prompt');let recorder=null,stream=null,chunks=[],timer=null;
  const message=text=>{const area=document.getElementById('chat-error');area.textContent=text;area.hidden=!text;};
  button.onclick=async()=>{
    if(recorder?.state==='recording'){recorder.stop();return;}
    if(prompt.disabled)return;
    try{
      if(!navigator.mediaDevices?.getUserMedia||typeof MediaRecorder==='undefined')throw new Error('La dictée nécessite un navigateur compatible et une connexion HTTPS.');
      stream=await navigator.mediaDevices.getUserMedia({audio:true});chunks=[];
      const mime=['audio/webm;codecs=opus','audio/mp4','audio/ogg;codecs=opus'].find(value=>MediaRecorder.isTypeSupported(value));recorder=new MediaRecorder(stream,mime?{mimeType:mime}:{});
      recorder.ondataavailable=event=>{if(event.data.size)chunks.push(event.data);};
      recorder.onstop=async()=>{
        clearTimeout(timer);stream.getTracks().forEach(track=>track.stop());button.disabled=true;button.textContent='Transcription…';button.setAttribute('aria-pressed','false');
        try{const blob=new Blob(chunks,{type:recorder.mimeType});const response=await fetch('/api/audio/transcribe',{method:'POST',credentials:'same-origin',headers:{'Content-Type':blob.type,'X-KChat-Request':'1'},body:blob});const data=await response.json();if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:'La transcription a échoué.');prompt.value+=(prompt.value?'\n':'')+data.text;prompt.dispatchEvent(new Event('input'));prompt.focus();message('');}
        catch(error){message(error.message);}finally{button.disabled=false;button.textContent='🎙 Dicter';recorder=null;}
      };
      recorder.start();button.textContent='■ Terminer la dictée';button.setAttribute('aria-pressed','true');message('');timer=setTimeout(()=>recorder?.state==='recording'&&recorder.stop(),120000);
    }catch(error){stream?.getTracks().forEach(track=>track.stop());message(error.message);}
  };
})();
