'use strict';
const $ = id => document.getElementById(id);
let mode = 'login', me = null, current = null, files = [], busy = false, uploading = 0, started = 0, timer = null, linkToken = '';
let selectedDocuments = [], phoneChallenge = '', accountPreferences = null;
let defaultContext={},lastContext={},contextTimer=null,contextRequest=false;
let pendingDelete=null,deletingConversation=false;
let activityPinned=false;
const phrases = ['Le conseil des anciens délibère…', 'Je mets mon génie en ordre…', 'Une seconde, je consulte mon immense sagesse…', 'Ça mijote. Le talent prend son temps…', 'Je vérifie deux fois. Même moi, ça m’arrive.'];
const escapeHTML = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const messageMarkdown=markdownit({html:false,breaks:true,linkify:false,typographer:false});
// Attachments have their own authenticated media renderer. No remote inline images.
messageMarkdown.disable('image');
messageMarkdown.validateLink=url=>/^https?:\/\//i.test(url);
messageMarkdown.renderer.rules.link_open=(tokens,index,options,env,self)=>{
  tokens[index].attrSet('target','_blank');tokens[index].attrSet('rel','noopener noreferrer');
  return self.renderToken(tokens,index,options);
};
messageMarkdown.renderer.rules.table_open=()=>'<div class="message-table-scroll" tabindex="0"><table>\n';
messageMarkdown.renderer.rules.table_close=()=>'</table></div>\n';
messageMarkdown.renderer.rules.th_open=(tokens,index,options,env,self)=>{
  tokens[index].attrSet('scope','col');return self.renderToken(tokens,index,options);
};
function markdown(text) {
  // Media is displayed by addFiles, including in saved conversations. Internal
  // transport links must never appear as literal Markdown or copied chat text.
  const visible=String(text).split(/\r?\n/).filter(line=>!/kchat:/i.test(line)).join('\n');
  return messageMarkdown.render(visible);
}
async function api(path, body, options = {}) {
  const init = {credentials:'same-origin', ...options};
  if (body !== undefined) { init.method = 'POST'; init.body = JSON.stringify(body); init.headers = {'Content-Type':'application/json','X-KChat-Request':'1'}; }
  const response = await fetch('/api' + path, init);
  if (!response.ok) {
    let message = 'Connexion interrompue. Réessaie dans un instant.';
    try { const e = await response.json(); message = typeof e.detail === 'string' ? e.detail : 'Vérifie les informations saisies.'; } catch (_) {}
    if (response.status === 401 && me) { me = null; showAuth('login'); }
    throw new Error(message);
  }
  return options.stream ? response : response.json();
}
function notice(id, text, error = false) { $(id).hidden = !text; $(id).textContent = text; $(id).classList.toggle('error', error); }
function showAuth(next) {
  if(typeof profilerLogout==='function')profilerLogout();
  if(typeof stopAccountUsage==='function')stopAccountUsage();
  mode = next; $('workspace').hidden = true; $('auth').hidden = false;
  const reg = mode === 'register', login = mode === 'login', reset = mode === 'reset' || mode === 'phonecode', activate = mode === 'activate';
  $('name-fields').hidden = !reg; $('whatsapp-fields').hidden = !reg;
  $('password-field').hidden = !(login || reg || reset); $('email-field').hidden = reset || activate || mode === 'phone';
  $('recovery-options').hidden = !['forgot','phone','phonecode'].includes(mode);
  $('recovery-email').setAttribute('aria-pressed',String(mode==='forgot'));
  $('recovery-phone').setAttribute('aria-pressed',String(mode!=='forgot'));
  $('recovery-phone-field').hidden = mode !== 'phone';
  $('recovery-code-field').hidden = mode !== 'phonecode';
  const f = $('auth-form');
  f.elements.first.required = reg; f.elements.last.required = reg;
  f.elements.phone.required = reg && f.elements.whatsapp.checked;
  f.elements.email.required = !reset && !activate && mode !== 'phone'; f.elements.password.required = login || reg || reset;
  f.elements.recovery_phone.required = mode==='phone'; f.elements.recovery_code.required = mode==='phonecode';
  f.elements.password.minLength = login ? 1 : 10;
  f.elements.password.autocomplete = login ? 'current-password' : 'new-password';
  $('password-help').hidden = !(reg || reset);
  $('login-tab').setAttribute('aria-selected', String(login)); $('register-tab').setAttribute('aria-selected', String(reg));
  $('forgot').hidden = !login; $('resend').hidden = !(login || reg); $('back-login').hidden = login || reg;
  const copy = {
    login:['Content de te retrouver.','Ton espace et tes conversations t’attendent.','Se connecter'],
    register:['Fais comme chez toi.','Crée ton compte gratuit en quelques instants.','Créer mon compte'],
    forgot:['On te remet les clés.','Tu recevras un lien pour choisir un nouveau mot de passe.','Envoyer le lien'],
    resend:['Un nouveau départ.','Demande un nouveau lien d’activation valable 10 minutes.','Renvoyer le lien'],
    activate:['Bienvenue chez Khassoum.','Confirme l’activation de ton compte pour commencer.','Activer mon compte'],
    reset:['Un nouveau mot de passe.','Choisis au moins 10 caractères.','Enregistrer le mot de passe'],
    phone:['On te remet les clés.','Téléphone vérifié requis. Le code est envoyé sur WhatsApp.','Envoyer le code'],
    phonecode:['Un nouveau mot de passe.','Choisis au moins 10 caractères.','Enregistrer le mot de passe']
  }[mode];
  $('auth-title').textContent = copy[0]; $('auth-subtitle').textContent = copy[1]; $('auth-submit').textContent = copy[2];
  notice('auth-message', '');
}
$('login-tab').onclick = () => showAuth('login'); $('register-tab').onclick = () => showAuth('register');
$('forgot').onclick = () => showAuth('forgot'); $('resend').onclick = () => showAuth('resend'); $('back-login').onclick = () => showAuth('login');
$('recovery-email').onclick=()=>showAuth('forgot'); $('recovery-phone').onclick=()=>showAuth('phone');
$('auth-form').elements.whatsapp.onchange = e => { $('phone-field').hidden = !e.target.checked; $('auth-form').elements.phone.required = e.target.checked; };
$('auth-form').onsubmit = async e => {
  e.preventDefault(); const f = e.target.elements; const button = $('auth-submit'); button.disabled = true; notice('auth-message', '');
  try {
    let data;
    if (mode === 'register') data = {first:f.first.value.trim(),last:f.last.value.trim(),email:f.email.value,password:f.password.value,whatsapp:f.whatsapp.checked,phone:f.phone.value};
    else if (mode === 'login') data = {email:f.email.value,password:f.password.value};
    else if (mode === 'activate') data = {token:linkToken};
    else if (mode === 'reset') data = {token:linkToken,password:f.password.value};
    else if (mode === 'phone') data = {phone:f.recovery_phone.value};
    else if (mode === 'phonecode') data = {challenge:phoneChallenge,code:f.recovery_code.value,password:f.password.value};
    else data = {email:f.email.value};
    const result = await api(mode==='phone'?'/auth/phone/request':mode==='phonecode'?'/auth/phone/reset':'/auth/' + mode, data);
    if (mode === 'login') { f.password.value = ''; await boot(); }
    else if (mode === 'activate' || mode === 'reset' || mode === 'phonecode') { history.replaceState(null,'','/'); linkToken = ''; f.password.value=''; showAuth('login'); notice('auth-message', result.message); }
    else if (mode === 'phone') { phoneChallenge=result.challenge;showAuth('phonecode');notice('auth-message',result.message); }
    else notice('auth-message', result.message);
  } catch (error) { notice('auth-message', error.message, true); }
  finally { button.disabled = false; }
};
async function boot() {
  try {
    const response = await api('/me'); me = response.user;
    accountPreferences=response.preferences;
    defaultContext=response.context||{};
    if(typeof applyPreferences==='function') applyPreferences(response.preferences);
    $('auth').hidden = true; $('workspace').hidden = false;
    $('account-name').textContent = me.first; $('account-avatar').textContent = (me.first[0] + me.last[0]).toUpperCase();
    $('model-name').textContent = response.model;
    if(typeof startAccountUsage==='function')startAccountUsage();
    await refreshSessions(); newChat();
    if (typeof productBoot === 'function') await productBoot();
    if (typeof profilerBoot === 'function') await profilerBoot();
  } catch (_) { showAuth('login'); }
}
$('logout').onclick = async () => { try { await api('/auth/logout', {}); me = null; current = null; files = []; showAuth('login'); } catch(e) { notice('chat-error', e.message, true); } };
function stats(value = {}) {
  updateContext({...defaultContext,...value});
  if (value.model) $('model-name').textContent = value.model;
  if(value.total_seconds!=null)$('duration').title=(value.queue_seconds||0)+' s en file · '+(value.first_text_seconds==null?'—':value.first_text_seconds)+' s avant le premier texte · '+value.total_seconds+' s au total';
  $('token-count').textContent = value.total_tokens != null ? Number(value.total_tokens).toLocaleString('fr-FR') + ' tokens' : '— tokens';
  $('token-count').title = value.input_tokens != null ? `${value.input_tokens} en entrée · ${value.output_tokens ?? '—'} en sortie` : 'Aucune consommation disponible';
  $('duration').textContent = value.seconds != null ? value.seconds + ' s' : '— s';
  $('speed').textContent = value.output_tokens != null && value.seconds > 0 ? (value.output_tokens / value.seconds).toFixed(1) + ' tok/s' : '— tok/s';
  $('speed').title = 'Débit moyen sur la durée totale de la réponse, outils compris';
  if(typeof refreshAccountUsage==='function')refreshAccountUsage();
}
function updateContext(value={}) {
  lastContext=value;
  const lang=typeof I18N!=='undefined'?I18N.locale:'fr-FR';
  const translate=s=>typeof I18N!=='undefined'?I18N.t(s):s;
  const used=Number.isFinite(value.context_used)&&value.context_used>=0?value.context_used:null;
  const limit=Number.isFinite(value.context_limit)&&value.context_limit>0?value.context_limit:null;
  const compact=n=>n==null?'—':new Intl.NumberFormat(lang,{notation:'compact',maximumFractionDigits:1}).format(n);
  const percent=used!==null&&limit!==null?Math.round(used/limit*100):null;
  $('context-label').textContent=translate('Contexte')+' : '+(value.context_estimated?'≈ ':'')+compact(used)+' / '+compact(limit)+(percent!==null?' · '+percent+' %':'');
  $('context-status').title=used!==null?used.toLocaleString(lang)+' / '+(limit===null?'—':limit.toLocaleString(lang))+' tokens · '+translate(value.context_estimated?'Estimation du contexte actif':'Dernière mesure du contexte actif'):translate('Mesure disponible après la première réponse');
  $('context-meter').hidden=percent===null;$('context-meter').max=limit||100;$('context-meter').value=used===null?0:Math.min(used,limit||used);
  $('context-status').dataset.pressure=percent>=95?'high':percent>=80?'medium':'normal';
}
async function refreshContext(){
  if(!current||contextRequest)return;const sid=current;contextRequest=true;
  try{const value=await api('/sessions/'+sid+'/context');if(current===sid)updateContext(value);}catch(_){}finally{contextRequest=false;}
}
function newChat() {
  if(typeof videoBanner!=='undefined'){videoBanner.hidden=true;activeVideo=null;}
  if (busy) return;
  nativeCursor=0;nativeBanner.hidden=true;
  current = null; files = []; selectedDocuments=[]; if(typeof updateSelectionBadge==='function')updateSelectionBadge(); $('prompt').value = ''; $('messages').replaceChildren(); $('welcome').hidden = false; $('current-title').textContent = 'Nouvelle conversation';
  renderAttachments(); stats(); notice('chat-error', ''); closeHistory(); document.querySelectorAll('.session-item').forEach(e => e.classList.remove('active')); $('prompt').focus();
}
$('new-chat').onclick = newChat; $('new-chat-wide').onclick = newChat;
function closeHistory() { $('history').classList.remove('open'); $('history-toggle').setAttribute('aria-expanded','false'); }
$('history-toggle').onclick = () => { const open = $('history').classList.toggle('open'); $('history-toggle').setAttribute('aria-expanded',String(open)); };
async function refreshSessions() {
  const sessions = await api('/sessions'); const list = $('session-list'); list.replaceChildren();
  if (!sessions.length) { const p = document.createElement('p'); p.className = 'session-empty'; p.textContent = 'Tes conversations apparaîtront ici. La première n’attend que toi.'; list.append(p); return; }
  let group = '';
  for (const session of sessions) {
    const day = new Date(session.updated*1000); const today = new Date();
    const label = day.toDateString() === today.toDateString() ? 'AUJOURD’HUI' : 'PRÉCÉDEMMENT';
    if (label !== group) { const p = document.createElement('div'); p.className = 'session-group'; p.textContent = label; list.append(p); group = label; }
    const b = document.createElement('button'); b.className = 'session-item' + (session.id === current ? ' active' : ''); b.disabled = busy;
    const strong = document.createElement('strong'); strong.textContent = session.title;
    const small = document.createElement('small'); small.textContent = day.toLocaleDateString(typeof I18N!=='undefined'?I18N.locale:'fr-FR',{day:'numeric',month:'short'}) + ' · ' + day.toLocaleTimeString(typeof I18N!=='undefined'?I18N.locale:'fr-FR',{hour:'2-digit',minute:'2-digit'});
    b.append(strong,small); b.onclick = () => openSession(session.id);
    const row=document.createElement('div');row.className='session-row';
    const remove=document.createElement('button');remove.type='button';remove.className='session-delete';remove.disabled=busy;
    const deleteLabel=typeof I18N!=='undefined'?I18N.t('Supprimer la conversation'):'Supprimer la conversation';
    remove.title=deleteLabel;remove.setAttribute('aria-label',deleteLabel+' : '+session.title);
    remove.innerHTML='<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18M9 6V4h6v2M5 6l1 14h12l1-14M10 10v6M14 10v6"/></svg>';
    remove.onclick=()=>{if(busy)return;pendingDelete=session;$('delete-session-name').textContent=session.title;notice('delete-session-error','');$('delete-session-dialog').showModal();$('delete-session-cancel').focus();};
    row.append(b,remove);list.append(row);
  }
}
$('delete-session-cancel').onclick=()=>{if(!deletingConversation){pendingDelete=null;$('delete-session-dialog').close();}};
$('delete-session-dialog').addEventListener('cancel',e=>{if(deletingConversation)e.preventDefault();else pendingDelete=null;});
$('delete-session-confirm').onclick=async()=>{
  if(!pendingDelete||deletingConversation||busy)return;
  const sid=pendingDelete.id;deletingConversation=true;$('delete-session-confirm').disabled=true;$('delete-session-cancel').disabled=true;
  try{await api('/sessions/'+sid+'/delete',{});pendingDelete=null;$('delete-session-dialog').close();if(current===sid)newChat();await refreshSessions();}
  catch(e){notice($('delete-session-dialog').open?'delete-session-error':'chat-error',e.message,true);}
  finally{deletingConversation=false;$('delete-session-confirm').disabled=false;$('delete-session-cancel').disabled=false;}
};
async function openSession(id) {
  if (busy) return;
  try {
    const s = await api('/sessions/' + id); current = id; files = []; renderAttachments();
    nativeCursor=s.messages.reduce((v,m)=>Math.max(v,m.id||0),0);nativeBanner.hidden=true;renderVideoProgress(s.video_sequence);
    $('welcome').hidden = !!s.messages.length; $('current-title').textContent = s.title;
    selectedDocuments=s.documents||[];if(typeof updateSelectionBadge==='function')updateSelectionBadge();
    renderSavedMessages(s.messages);
    if (typeof productSessionOpened === 'function') await productSessionOpened(id); stats(s.stats); closeHistory(); await refreshSessions(); scrollBottom();
    if (s.busy&&!s.video_sequence?.active) { notice('chat-error', 'Une réponse est encore en cours. Elle sera enregistrée ici ; rouvre cette conversation dans un instant.'); }
    else notice('chat-error','');
  } catch(e) { notice('chat-error',e.message,true); }
}
function addFiles(container, entries, reveal = false) {
  container.replaceChildren();
  const conversation=$('conversation'), previousTop=conversation.scrollTop;
  const follow=reveal && conversation.scrollHeight-previousTop-conversation.clientHeight<220;
  const show=()=>{if(follow && container.isConnected && conversation.scrollTop>=previousTop-2)scrollBottom();};
  for (const f of entries || []) {
    const a = document.createElement('a'); a.href = '/api/files/' + encodeURIComponent(f.id); a.target = '_blank'; a.rel = 'noopener'; a.title = f.name;
    if (f.mime.startsWith('image/')) { const im = document.createElement('img'); im.loading=follow?'eager':'lazy'; im.addEventListener('load',show,{once:true}); im.addEventListener('error',()=>{a.textContent='↧ Afficher ou télécharger '+f.name;show();},{once:true}); im.src = a.href; im.alt = f.name; a.append(im); }
    else if (f.mime.startsWith('audio/') || f.mime.startsWith('video/')) { const media = document.createElement(f.mime.startsWith('audio/')?'audio':'video'); media.src = a.href; media.controls = true; container.append(media); continue; }
    else a.textContent = '↧ ' + f.name;
    container.append(a);
  }
  if(follow)requestAnimationFrame(show);
}
function addMessage(role, content, attached = [], sources = []) {
  $('welcome').hidden = true;
  const article = document.createElement('article'); article.className = 'message ' + role;
  const label = document.createElement('div'); label.className = 'message-label'; label.textContent = role === 'user' ? (me?.first || 'TOI').toUpperCase() : 'K.  KHASSOUM';
  const text = document.createElement('div'); text.className = 'message-content';
  if (role === 'user') text.textContent = content; else text.innerHTML = markdown(content);
  const media = document.createElement('div'); media.className = 'message-files'; addFiles(media,attached);
  article.append(label,text,media);
  const sourceBox=document.createElement('div');sourceBox.className='sources';article.append(sourceBox);
  if(typeof renderSources==='function')renderSources(sourceBox,sources);
  if (role === 'assistant') { const copy = document.createElement('button'); copy.className = 'copy-button'; copy.textContent = 'Copier'; copy.onclick = async () => { try { await navigator.clipboard.writeText(text.innerText); copy.textContent = 'Copié'; setTimeout(()=>copy.textContent='Copier',1500); } catch(_) {copy.textContent='Sélectionne le texte pour le copier';} }; article.append(copy); }
  $('messages').append(article); return {text,media,article,sourceBox};
}
function renderSavedMessages(messages) {
  $('messages').replaceChildren();
  for (const message of messages) {
    const rendered = addMessage(message.role, message.content, message.files, message.sources);
    if (message.role === 'assistant' && typeof productAnswerControls === 'function') {
      productAnswerControls(rendered, message);
    }
  }
}
function scrollBottom(force = true) { const c = $('conversation'); if (force || c.scrollHeight-c.scrollTop-c.clientHeight<220) c.scrollTop=c.scrollHeight; }
function renderAttachments() {
  const target = $('attachments'); target.replaceChildren();
  files.forEach((f,index) => { const chip = document.createElement('div'); chip.className='attachment-chip';
    if(f.mime.startsWith('image/')) { const im=document.createElement('img'); im.src='/api/files/'+encodeURIComponent(f.id); im.alt=''; chip.append(im); }
    const span=document.createElement('span'); span.textContent=f.name; const remove=document.createElement('button'); remove.textContent='×'; remove.setAttribute('aria-label','Retirer '+f.name); remove.disabled=busy; remove.onclick=()=>{files.splice(index,1);renderAttachments();}; chip.append(span,remove);target.append(chip);
  });
  $('send').disabled=busy||uploading>0;
}
async function uploadFiles(selected) {
  if (busy) { notice('chat-error','Attends la fin de la réponse avant de joindre un fichier.',true); return; }
  notice('chat-error',''); uploading++; renderAttachments(); $('state-label').textContent='Import…';
  try {
    for (const f of selected) {
      if(files.length>=8) throw new Error('Tu peux joindre jusqu’à 8 fichiers par message.');
      if(f.size>20*1024*1024) throw new Error(f.name+' dépasse la limite de 20 Mo.');
      const response=await fetch('/api/files?name='+encodeURIComponent(f.name),{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/octet-stream','X-KChat-Request':'1'},body:f});
      const result=await response.json(); if(!response.ok) throw new Error(typeof result.detail==='string'?result.detail:'Impossible d’importer ce fichier.');
      files.push(result);renderAttachments();
    }
  } catch(e) { notice('chat-error',e.message,true); }
  finally { uploading--; $('state-label').textContent=uploading?'Import…':'Prêt';renderAttachments();$('file-picker').value=''; }
}
$('attach').onclick=()=> $('file-picker').click(); $('welcome-upload').onclick=()=> $('file-picker').click();
$('file-picker').onchange=e=>uploadFiles([...e.target.files]);
let dragDepth=0;
document.addEventListener('dragover',e=>{e.preventDefault();});
document.addEventListener('drop',e=>{e.preventDefault();});
$('dropzone').addEventListener('dragenter',e=>{e.preventDefault();if(!busy&&++dragDepth===1)$('drop-overlay').hidden=false;});
$('dropzone').addEventListener('dragleave',e=>{if(--dragDepth<=0){dragDepth=0;$('drop-overlay').hidden=true;}});
$('dropzone').addEventListener('drop',e=>{e.preventDefault();dragDepth=0;$('drop-overlay').hidden=true;if(e.dataTransfer.files.length)uploadFiles([...e.dataTransfer.files]);else {const text=e.dataTransfer.getData('text/plain');if(text){$('prompt').value+=text;$('prompt').focus();}}});
$('prompt').addEventListener('paste',e=>{if(e.clipboardData.files.length){e.preventDefault();uploadFiles([...e.clipboardData.files]);}});
$('prompt').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();send();}};
$('send').onclick=send;
$('stop').onclick=async()=>{try{await api('/sessions/'+current+'/stop',{});}catch(e){notice('chat-error',e.message,true);}};
document.querySelectorAll('[data-prompt]').forEach(b=>b.onclick=()=>{$('prompt').value=typeof I18N!=='undefined'?I18N.t(b.dataset.prompt):b.dataset.prompt;$('prompt').focus();});
function setBusy(value) {
  activityPinned=false;
  clearInterval(contextTimer);if(value)contextTimer=setInterval(refreshContext,5000);
  busy=value;$('send').hidden=value;$('stop').hidden=!value;$('activity').hidden=!value;$('prompt').disabled=value;$('attach').disabled=value;$('new-chat').disabled=value;$('new-chat-wide').disabled=value;
  document.querySelectorAll('.session-item,.session-delete').forEach(b=>b.disabled=value);$('state-label').textContent=value?'En cours':'Prêt';
  if(value){started=Date.now();$('activity-text').textContent=phrases[0];$('live-time').textContent='0 s';timer=setInterval(()=>{const sec=Math.floor((Date.now()-started)/1000);$('live-time').textContent=sec+' s';if(!activityPinned&&sec%8===0)$('activity-text').textContent=phrases[Math.floor(sec/8)%phrases.length];},1000);}else{clearInterval(timer);$('prompt').focus();}
}
async function send() {
  if(busy||uploading)return;const text=$('prompt').value.trim();if(!text&&!files.length)return;
  const sentFiles=[...files];notice('chat-error','');setBusy(true);let assistant=null, answer='', done=false;
  try{
    if(!current){const s=await api('/sessions',{});current=s.id;if(typeof productAssignNewSession==='function')await productAssignNewSession(current);}
    addMessage('user',text,sentFiles);$('prompt').value='';files=[];renderAttachments();scrollBottom();
    const response=await api('/sessions/'+current+'/chat',{text,files:sentFiles.map(f=>f.id),documents:selectedDocuments,document_mode:$('document-mode')?.value||'search'},{stream:true});
    assistant=addMessage('assistant','');const reader=response.body.getReader(),decoder=new TextDecoder();let buffer='';
    while(true){const part=await reader.read();if(part.done)break;buffer+=decoder.decode(part.value,{stream:true});let split;
      while((split=buffer.indexOf('\n\n'))!==-1){const frame=buffer.slice(0,split);buffer=buffer.slice(split+2);const data=frame.split('\n').find(l=>l.startsWith('data: '));if(!data)continue;const event=JSON.parse(data.slice(6));
        if(event.type==='delta'){answer+=event.text;assistant.text.textContent=answer;scrollBottom(false);}
        else if(event.type==='status'){activityPinned=!!event.persistent;$('activity-text').textContent=event.text;}
        else if(event.type==='complete') {
          answer = event.text;
          assistant.text.innerHTML = markdown(answer);
          addFiles(assistant.media, event.files, true);
          if (typeof renderSources === 'function') renderSources(assistant.sourceBox, event.sources || []);
          stats(event.stats);
          if (typeof productAnswerControls === 'function') {
            productAnswerControls(assistant, {id: event.message_id, content: event.text, files: event.files, metrics: event.stats});
          }
          nativeCursor = Math.max(nativeCursor, event.message_id || 0);
          done = true;
        }
        else if(event.type==='error'){notice('chat-error',event.text,true);if(!answer)assistant.article.remove();done=true;}
      }
    }
    if(!done)throw new Error('Connexion interrompue. La réponse peut continuer : rouvre cette conversation pour la retrouver.');
    $('current-title').textContent=(text||sentFiles[0]?.name||'Conversation').slice(0,65);
  }catch(e){notice('chat-error',e.message,true);if(!assistant){$('prompt').value=text;files=sentFiles;renderAttachments();}}
  finally{setBusy(false);renderAttachments();await refreshSessions().catch(()=>{});}
}
let nativeCursor=0,nativePollBusy=false,nativeProject=null;
let activeVideo=null;
const videoBanner=document.createElement('div');videoBanner.className='notice';videoBanner.hidden=true;videoBanner.setAttribute('role','status');
const videoLabel=document.createElement('span'),videoCancel=document.createElement('button'),videoResume=document.createElement('button');
videoCancel.className=videoResume.className='text-button';videoCancel.textContent='Annuler';videoResume.textContent='Reprendre';videoBanner.append(videoLabel,videoCancel,videoResume);$('chat-error').after(videoBanner);
function renderVideoProgress(value){
  activeVideo=value;videoBanner.hidden=!value||(!value.active&&!value.resumable);
  if(!value)return;
  videoLabel.textContent=`${value.phase} · ${value.completed}/${value.segments} tronçons terminés `;
  videoCancel.hidden=!value.active;videoResume.hidden=!value.resumable;
}
async function manageVideo(action){
  if(!activeVideo||!current)return;
  const sid=current;videoCancel.disabled=videoResume.disabled=true;
  try{const value=await api(`/sessions/${sid}/video/${activeVideo.id}/${action}`,{});if(current===sid)renderVideoProgress(value);}catch(error){notice('chat-error',error.message,true);}finally{videoCancel.disabled=videoResume.disabled=false;}
}
videoCancel.onclick=()=>manageVideo('cancel');videoResume.onclick=()=>manageVideo('resume');
const nativeBanner=document.createElement('div');nativeBanner.className='notice';nativeBanner.hidden=true;nativeBanner.setAttribute('role','status');
const nativeLabel=document.createElement('span'),nativeCancel=document.createElement('button');nativeCancel.className='text-button';nativeCancel.textContent='Annuler';nativeBanner.append(nativeLabel,nativeCancel);$('chat-error').after(nativeBanner);
nativeCancel.onclick=async()=>{if(!nativeProject)return;nativeCancel.disabled=true;try{await api('/native-projects/'+nativeProject+'/cancel',{});nativeBanner.hidden=true;}catch(error){notice('chat-error',error.message,true);}finally{nativeCancel.disabled=false;}};
setInterval(async()=>{
  if(!me||!current||busy||nativePollBusy||document.hidden)return;
  const sid=current;nativePollBusy=true;
  try{
    const [progress,videoProgress]=await Promise.all([api('/sessions/'+sid+'/native-progress'),api('/sessions/'+sid+'/video-progress')]);if(current!==sid||busy)return;
    renderVideoProgress(videoProgress.video);
    nativeProject=progress.project;if(nativeLabel.textContent!==progress.phase+' ')nativeLabel.textContent=progress.phase+' ';nativeBanner.hidden=!progress.active;
    if(progress.latest_message_id>nativeCursor){
      const value=await api('/sessions/'+sid);if(current!==sid||busy)return;
      const c=$('conversation'),follow=c.scrollHeight-c.scrollTop-c.clientHeight<220;
      renderSavedMessages(value.messages);
      nativeCursor=value.messages.reduce((v,m)=>Math.max(v,m.id||0),0);if(follow)scrollBottom();
      if($('library-dialog')?.open&&typeof refreshLibrary==='function')await refreshLibrary();
    }
  }catch(_){}finally{nativePollBusy=false;}
},5000);
const hash=new URLSearchParams(location.hash.slice(1));
if(hash.has('activate')||hash.has('reset')){const type=hash.has('activate')?'activate':'reset';linkToken=hash.get(type);history.replaceState(null,'','/');showAuth(type);}else boot();
