'use strict';
let preferences={language:I18N.lang,theme:'khassoum',color:'lime'},libraryNodes=[],expandedFolders=new Set(),verifyChallenge='',actionNode=null,actionKind='';
const T=s=>I18N.t(s);
const labelButton=(text,handler,cls='secondary')=>{const b=document.createElement('button');b.type='button';b.textContent=T(text);b.className=cls;b.onclick=handler;return b;};
function applyPreferences(value){
  preferences={...preferences,...value};
  document.documentElement.dataset.theme=preferences.theme;document.documentElement.dataset.color=preferences.color;
  I18N.set(preferences.language);$('accent-choice').value=preferences.color;
  document.querySelectorAll('#theme-choices [data-theme]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.theme===preferences.theme)));
  updateSelectionBadge();
  updateContext(lastContext);
}
async function savePreferences(next){
  const before={...preferences};applyPreferences({...preferences,...next});
  if(!me)return;
  try{await api('/profile/preferences',preferences);}catch(e){applyPreferences(before);notice('settings-message',e.message,true);}
}
document.querySelectorAll('.language-select').forEach(e=>e.onchange=()=>savePreferences({language:e.value}));
document.querySelectorAll('#theme-choices [data-theme]').forEach(b=>b.onclick=()=>savePreferences({theme:b.dataset.theme}));
$('accent-choice').onchange=e=>savePreferences({color:e.target.value});
document.querySelectorAll('[data-close]').forEach(b=>b.onclick=()=>$(b.dataset.close).close());
function settingsTab(which){
  $('profile-panel').hidden=which!=='profile';$('appearance-panel').hidden=which!=='appearance';
  $('profile-tab').setAttribute('aria-pressed',String(which==='profile'));$('appearance-tab').setAttribute('aria-pressed',String(which==='appearance'));notice('settings-message','');
}
$('profile-tab').onclick=()=>settingsTab('profile');$('appearance-tab').onclick=()=>settingsTab('appearance');
async function loadProfile(){
  const p=await api('/profile');const f=$('profile-form').elements;
  for(const key of ['first','last','email','phone'])f[key].value=p[key]||'';
  f.whatsapp.checked=!!p.whatsapp;$('phone-status').textContent=p.phone_verified?'Vérifié':'Non vérifié';applyPreferences(p.preferences);return p;
}
async function openSettings(which){
  settingsTab(which);$('settings-dialog').showModal();
  try{await loadProfile();}catch(e){notice('settings-message',e.message,true);}
}
$('profile-open').onclick=()=>openSettings('profile');$('appearance-open').onclick=()=>openSettings('appearance');
$('profile-form').onsubmit=async e=>{
  e.preventDefault();const f=e.target.elements;const b=e.submitter;b.disabled=true;
  try{const p=await api('/profile',{first:f.first.value,last:f.last.value,phone:f.phone.value,whatsapp:f.whatsapp.checked});me={...me,...p};$('account-name').textContent=me.first;$('account-avatar').textContent=(me.first[0]+me.last[0]).toUpperCase();$('phone-status').textContent=p.phone_verified?'Vérifié':'Non vérifié';notice('settings-message','Enregistré.');}
  catch(err){notice('settings-message',err.message,true);}finally{b.disabled=false;}
};
$('password-form').onsubmit=async e=>{
  e.preventDefault();const f=e.target.elements;
  if(f.password.value!==f.confirmation.value){notice('settings-message','Les mots de passe ne correspondent pas.',true);return;}
  e.submitter.disabled=true;
  try{const r=await api('/profile/password',{current_password:f.current_password.value,password:f.password.value});e.target.reset();notice('settings-message',r.message);}
  catch(err){notice('settings-message',err.message,true);}finally{e.submitter.disabled=false;}
};
$('verify-phone-form').onsubmit=async e=>{
  e.preventDefault();e.submitter.disabled=true;
  try{const r=await api('/profile/phone/request',{current_password:e.target.elements.current_password.value});verifyChallenge=r.challenge;e.target.reset();$('verify-code-form').hidden=false;notice('settings-message',r.message);}
  catch(err){notice('settings-message',err.message,true);}finally{e.submitter.disabled=false;}
};
$('verify-code-form').onsubmit=async e=>{
  e.preventDefault();e.submitter.disabled=true;
  try{const r=await api('/profile/phone/confirm',{challenge:verifyChallenge,code:e.target.elements.code.value});e.target.reset();e.target.hidden=true;await loadProfile();notice('settings-message',r.message);}
  catch(err){notice('settings-message',err.message,true);}finally{e.submitter.disabled=false;}
};
// The library is available next to one-off attachments, keeping the central chat uncluttered.
const libraryButton=labelButton('Bibliothèque',openLibrary,'attach-button library-chip');libraryButton.id='library-open';libraryButton.setAttribute('aria-label','Bibliothèque');$('attach').after(libraryButton);
const selectionBadge=document.createElement('div');selectionBadge.id='document-selection';selectionBadge.className='document-selection';selectionBadge.hidden=true;$('activity').before(selectionBadge);
function updateSelectionBadge(){
  const n=selectedDocuments.length;selectionBadge.hidden=!n;selectionBadge.replaceChildren();
  libraryButton.textContent=T('Bibliothèque')+(n?' · '+n:'');
  if(n){const span=document.createElement('span');span.textContent=T('Sélection')+' · '+n+' '+T(n===1?'élément sélectionné':'éléments sélectionnés');const clear=labelButton('Tout désélectionner',()=>{selectedDocuments=[];updateSelectionBadge();if(current)api('/sessions/'+current+'/documents',{ids:[]}).catch(e=>notice('chat-error',e.message,true));},'text-button');selectionBadge.append(span,clear);}
  $('library-selection-count').textContent=n?n+' '+T(n===1?'élément sélectionné':'éléments sélectionnés'):T('Aucun document sélectionné');
}
function nodeById(id){return libraryNodes.find(n=>n.id===id);}
function under(id,parent){let n=nodeById(id),seen=new Set();while(n&&!seen.has(n.id)){if(n.id===parent)return true;seen.add(n.id);n=nodeById(n.parent);}return false;}
function isSelected(n){return selectedDocuments.some(id=>under(n.id,id));}
function toggleNode(n,checked){
  if(checked){selectedDocuments=selectedDocuments.filter(id=>!under(id,n.id));selectedDocuments.push(n.id);}
  else{
    // Expand a checked ancestor into its current leaves to allow excluding one child.
    const affected=selectedDocuments.filter(id=>under(n.id,id));
    let keep=selectedDocuments.filter(id=>!affected.includes(id)&&!under(id,n.id));
    for(const root of affected)for(const item of libraryNodes)if(item.kind==='file'&&under(item.id,root)&&!under(item.id,n.id))keep.push(item.id);
    selectedDocuments=[...new Set(keep)];
  }
  renderTree();updateSelectionBadge();
}
function fillDestinations(select,exclude=null){
  const currentValue=select.value;select.replaceChildren();const root=document.createElement('option');root.value='';root.textContent=T('Mes fichiers');select.append(root);
  for(const n of libraryNodes.filter(n=>n.kind==='folder'&&(!exclude||!under(n.id,exclude)))){
    const option=document.createElement('option');option.value=n.id;let parts=[n.name],parent=nodeById(n.parent);while(parent){parts.unshift(parent.name);parent=nodeById(parent.parent);}option.textContent=parts.join(' / ');select.append(option);
  }select.value=[...select.options].some(o=>o.value===currentValue)?currentValue:'';
}
function renderTree(){
  const tree=$('library-tree');tree.replaceChildren();
  if(!libraryNodes.length){const p=document.createElement('p');p.className='library-empty';p.textContent=T('Ta bibliothèque est vide. Importe un document ou crée un dossier.');tree.append(p);return;}
  function branch(parent){const ul=document.createElement('ul');ul.className='file-tree';
    const children=libraryNodes.filter(n=>(n.parent||null)===parent).sort((a,b)=>(a.kind===b.kind?0:a.kind==='folder'?-1:1)||a.name.localeCompare(b.name,I18N.locale));
    for(const n of children){const li=document.createElement('li');const row=document.createElement('div');row.className='node-row '+n.kind;
      const application=n.status==='application';
      const check=document.createElement('input');check.type='checkbox';check.disabled=application;check.checked=isSelected(n);check.setAttribute('aria-label',T('Sélection')+' : '+n.name);check.onchange=()=>toggleNode(n,check.checked);
      if(n.kind==='folder'&&!check.checked)check.indeterminate=libraryNodes.some(child=>under(child.id,n.id)&&isSelected(child));
      const main=document.createElement('button');main.type='button';main.className='node-main';const icon=document.createElement('span');icon.className='node-icon';icon.textContent=n.kind==='folder'?(expandedFolders.has(n.id)?'▾':'▸'):'▤';const name=document.createElement('span');name.className='node-name';name.textContent=n.name;main.append(icon,name);
      main.onclick=()=>{if(n.kind==='folder'){if(expandedFolders.has(n.id))expandedFolders.delete(n.id);else expandedFolders.add(n.id);$('library-destination').value=n.id;renderTree();}else if(application){const link=document.createElement('a');link.href='/api/files/'+encodeURIComponent(n.file);link.click();}else previewDocument(n.id);};
      if(n.kind==='folder')main.setAttribute('aria-expanded',String(expandedFolders.has(n.id)));
      const meta=document.createElement('span');meta.className='node-meta';meta.textContent=n.kind==='folder'?'':formatBytes(n.size)+' · '+T(n.status==='ready'?'Indexé':'Aucun texte lisible');
      if(application)meta.textContent=formatBytes(n.size)+' · Application Windows';
      if(n.extraction?.ocr_pages)meta.textContent+=' · OCR';
      if(n.extraction?.truncated||n.extraction?.empty_pages?.length)meta.textContent+=' · '+T('Extraction partielle');
      const actions=document.createElement('div');actions.className='node-actions';
      if(n.kind==='file'){const link=document.createElement('a');link.href='/api/files/'+encodeURIComponent(n.file);link.textContent='↧';link.title=T('Télécharger');link.setAttribute('aria-label',T('Télécharger')+' '+n.name);actions.append(link);}
      for(const [kind,glyph,label]of [['rename','✎','Renommer'],['move','↗','Déplacer'],['delete','×','Supprimer']]){const b=labelButton(label,()=>openAction(kind,n),'');b.textContent=glyph;b.title=T(label);b.setAttribute('aria-label',T(label)+' '+n.name);actions.append(b);}
      row.append(check,main,meta,actions);li.append(row);if(n.kind==='folder'&&expandedFolders.has(n.id))li.append(branch(n.id));ul.append(li);
    }return ul;
  }tree.append(branch(null));
}
function formatBytes(n){n=Number(n||0);const unit=n>=1e6?'MB':n>=1000?'kB':'B';return (n/(unit==='MB'?1e6:unit==='kB'?1000:1)).toLocaleString(I18N.locale,{maximumFractionDigits:2})+' '+unit;}
async function refreshLibrary(){
  const result=await api('/library');libraryNodes=result.nodes;selectedDocuments=selectedDocuments.filter(id=>nodeById(id));
  $('storage-label').textContent=formatBytes(result.used)+' / 500 MB';$('storage-meter').value=result.used;$('storage-meter').max=result.limit;
  fillDestinations($('library-destination'));renderTree();updateSelectionBadge();
}
async function openLibrary(){
  if(busy)return;$('library-dialog').showModal();notice('library-message','Chargement…');
  try{await refreshLibrary();notice('library-message','');}catch(e){notice('library-message',e.message,true);}
}
$('folder-open').onclick=()=>{$('folder-form').hidden=!$('folder-form').hidden;if(!$('folder-form').hidden)$('folder-form').elements.name.focus();};
$('folder-form').onsubmit=async e=>{e.preventDefault();try{await api('/library/folders',{name:e.target.elements.name.value,parent:$('library-destination').value||null});e.target.reset();e.target.hidden=true;await refreshLibrary();}catch(err){notice('library-message',err.message,true);}};
$('library-upload').onclick=()=>$('library-picker').click();
async function uploadLibrary(chosen){
  $('library-upload').disabled=true;notice('library-message','Importation, OCR local si nécessaire, puis indexation…');
  try{for(const file of chosen){if(file.size>50_000_000)throw new Error(T('50 Mo maximum par document de bibliothèque.'));const query=new URLSearchParams({name:file.name});const parent=$('library-destination').value;if(parent)query.set('parent',parent);
      const response=await fetch('/api/library/upload?'+query,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/octet-stream','X-KChat-Request':'1'},body:file});const result=await response.json();if(!response.ok)throw new Error(typeof result.detail==='string'?result.detail:T('Vérifie les informations saisies.'));if(parent)expandedFolders.add(parent);}
    await refreshLibrary();notice('library-message','Import terminé. Vérifie le statut et l’aperçu des documents.');
  }catch(e){notice('library-message',e.message,true);await refreshLibrary().catch(()=>{});}finally{$('library-upload').disabled=false;$('library-picker').value='';}
}
$('library-picker').onchange=e=>uploadLibrary([...e.target.files]);
$('library-tree').addEventListener('dragover',e=>e.preventDefault());$('library-tree').addEventListener('drop',e=>{e.preventDefault();e.stopPropagation();if(e.dataTransfer.files.length)uploadLibrary([...e.dataTransfer.files]);});
$('library-clear').onclick=()=>{selectedDocuments=[];renderTree();updateSelectionBadge();};
$('library-use').onclick=async()=>{try{if(current)await api('/sessions/'+current+'/documents',{ids:selectedDocuments});updateSelectionBadge();$('library-dialog').close();$('prompt').focus();}catch(e){notice('library-message',e.message,true);}};
function openAction(kind,n){actionKind=kind;actionNode=n;$('action-title').textContent=T({rename:'Renommer',move:'Déplacer',delete:'Confirmer la suppression ?'}[kind]);$('action-description').textContent=kind==='delete'?T('Le dossier et son contenu seront supprimés de ta bibliothèque.')+' '+n.name:n.name;$('action-name-label').hidden=kind!=='rename';$('action-name').required=kind==='rename';$('action-name').value=n.name;$('action-parent-label').hidden=kind!=='move';fillDestinations($('action-parent'),n.id);$('action-submit').textContent=T(kind==='delete'?'Supprimer':'Enregistrer');$('library-action').showModal();}
$('library-action-form').onsubmit=async e=>{e.preventDefault();const b=e.submitter;b.disabled=true;try{const payload=actionKind==='rename'?{name:$('action-name').value}:actionKind==='move'?{parent:$('action-parent').value||null}:{};await api('/library/'+actionNode.id+'/'+actionKind,payload);$('library-action').close();await refreshLibrary();}catch(err){$('library-action').close();notice('library-message',err.message,true);}finally{b.disabled=false;}};
async function previewDocument(id,excerpt){
  $('library-preview').showModal();$('library-preview-name').textContent='';$('library-preview-text').textContent=T('Chargement…');
  try{const r=await api('/library/'+id+'/text'+(excerpt?'?excerpt='+encodeURIComponent(excerpt):''));$('library-preview-name').textContent=r.name;
    const warnings=[];if(r.extraction?.ocr_pages)warnings.push(T('Texte reconnu par OCR : vérifie les passages importants.'));
    if(r.extraction?.truncated)warnings.push(T('Extraction limitée à un million de caractères.'));
    if(r.extraction?.empty_pages?.length)warnings.push(T('Pages sans texte reconnu')+' : '+r.extraction.empty_pages.join(', '));
    $('library-preview-text').textContent=(warnings.length?warnings.join('\n')+'\n\n':'')+(r.text||T('Aucun texte lisible'));
  }catch(e){$('library-preview-text').textContent=T(e.message);}
}
function renderSources(container,sources){container.replaceChildren();for(const s of sources||[]){const button=labelButton('Sources documentaires',()=>s.complete&&typeof productReadDocument==='function'?productReadDocument(s.id):previewDocument(s.id,s.excerpt),'source-link');button.textContent='['+s.number+'] '+s.name+(s.complete?' · '+T('Lecture complète')+' · '+s.covered_excerpts+' extraits':s.page?' · p. '+s.page:' · #'+s.excerpt);button.classList.add('source-title');container.append(button);}}
applyPreferences(accountPreferences||preferences);
