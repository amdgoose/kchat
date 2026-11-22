'use strict';

let productActiveProject = null;
let productProjects = [];
const productText = value => typeof I18N !== 'undefined' ? I18N.t(value) : value;

function productNode(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = /product-user-text|product-session/.test(className || '') ? text : productText(text);
  if (className) node.className = className;
  return node;
}

function productButton(text, action, className = 'secondary') {
  const button = productNode('button', text, className);
  button.type = 'button';
  button.onclick = async () => {
    button.disabled = true;
    try { await action(); }
    catch (error) { productError.textContent = error.message; }
    finally { button.disabled = false; }
  };
  return button;
}

const productDialog = productNode('dialog', '', 'product-dialog');
productDialog.setAttribute('aria-labelledby', 'product-heading');
const productHeader = productNode('div', '', 'dialog-header');
const productHeading = productNode('h2'); productHeading.id = 'product-heading';
productHeader.append(productHeading, productButton('Fermer', () => productDialog.close()));
const productError = productNode('p', '', 'notice error'); productError.setAttribute('role', 'alert');
const productBody = productNode('div');
productDialog.append(productHeader, productError, productBody); document.body.append(productDialog);

function productPanel(title, userTitle = false) {
  productHeading.classList.toggle('product-user-text', userTitle);
  productHeading.textContent = userTitle ? title : productText(title);
  productError.textContent = '';
  productBody.replaceChildren();
  if (!productDialog.open) productDialog.showModal();
}

function productField(label, tag = 'input', value = '') {
  const wrapper = productNode('label', label);
  const input = productNode(tag); input.value = value;
  wrapper.append(input);
  return {wrapper, input};
}

const productToolbar = productNode('div', '', 'product-toolbar');
const productProjectLabel = productNode('label', 'Projet');
const productProjectSelect = productNode('select');
productProjectSelect.setAttribute('aria-label', 'Projet de la conversation');
productProjectLabel.append(productProjectSelect);
const productModeLabel = productNode('label', 'Documents');
const productModeSelect = productNode('select'); productModeSelect.id = 'document-mode';
for (const [value, text] of [['search', 'Recherche ciblée'], ['complete', 'Lecture complète']]) {
  const option = productNode('option', text); option.value = value; productModeSelect.append(option);
}
productModeLabel.append(productModeSelect);
const productSpaceButton = productButton('Mon espace', () => productPersonal());
productToolbar.append(productProjectLabel, productButton('Gérer les projets', () => productProjectList()), productModeLabel, productSpaceButton);
document.querySelector('.composer').after(productToolbar);

async function productBoot() {
  productActiveProject = null;
  await productRefreshProjects();
}

async function productRefreshProjects() {
  productProjects = await api('/projects');
  productProjectSelect.replaceChildren();
  const empty = productNode('option', 'Sans projet'); empty.value = ''; productProjectSelect.append(empty);
  for (const project of productProjects) {
    const option = productNode('option', project.name, 'product-user-text'); option.value = project.id; productProjectSelect.append(option);
  }
  if (!productProjects.some(project => project.id === productActiveProject)) productActiveProject = null;
  productProjectSelect.value = productActiveProject || '';
}

productProjectSelect.onchange = async () => {
  const previous = productActiveProject;
  try {
    if (busy) throw new Error(productText('Attends la fin de la réponse.'));
    const next = productProjectSelect.value || null;
    if (current) await api('/sessions/' + current + '/project', {project: next});
    productActiveProject = next;
  } catch (error) {
    productProjectSelect.value = previous || '';
    notice('chat-error', error.message, true);
  }
};

async function productSessionOpened(sid) {
  const result = await api('/sessions/' + sid + '/project');
  if (current !== sid) return;
  productActiveProject = result.project;
  await productRefreshProjects();
}

async function productAssignNewSession(sid) {
  if (productActiveProject) await api('/sessions/' + sid + '/project', {project: productActiveProject});
}

async function productProjectList() {
  await productRefreshProjects();
  productPanel('Mes projets');
  productBody.append(productNode('p', 'Regroupe tes conversations, tes documents et tes livrables autour d’un même travail.', 'field-help'));
  productBody.append(productButton('Nouveau projet', () => productEditProject()));
  if (!productProjects.length) productBody.append(productNode('p', 'Crée ton premier projet pour commencer.', 'product-empty'));
  for (const project of productProjects) {
    const card = productNode('section', '', 'product-card');
    card.append(productNode('h3', project.name, 'product-user-text'), productNode('p', project.conversations + ' conversation(s)', 'field-help'));
    card.append(productButton('Ouvrir le projet', () => productReadProject(project.id)), productButton('Modifier', () => productEditProject(project)));
    productBody.append(card);
  }
}

async function productEditProject(project = null) {
  const library = await api('/library');
  productPanel(project ? 'Modifier le projet' : 'Nouveau projet');
  const form = productNode('form');
  const name = productField('Nom du projet', 'input', project?.name || ''); name.input.required = true; name.input.maxLength = 100;
  const instructions = productField('Consignes du projet', 'textarea', project?.instructions || ''); instructions.input.maxLength = 6000; instructions.input.rows = 5;
  form.append(name.wrapper, instructions.wrapper, productNode('h3', 'Documents du projet'));
  const choices = [];
  for (const file of library.nodes.filter(node => node.kind === 'file' && node.status === 'ready')) {
    const label = productNode('label', '', 'product-check');
    const check = productNode('input'); check.type = 'checkbox'; check.checked = (project?.documents || []).includes(file.id);
    choices.push({check, id: file.id}); label.append(check, document.createTextNode(file.name)); form.append(label);
  }
  if (!choices.length) form.append(productNode('p', 'Importe des documents dans la bibliothèque pour les ajouter au projet.', 'field-help'));
  const submit = productNode('button', 'Enregistrer', 'primary'); submit.type = 'submit'; form.append(submit);
  form.onsubmit = async event => {
    event.preventDefault(); submit.disabled = true;
    try {
      const result = await api(project ? '/projects/' + project.id : '/projects', {
        name: name.input.value, instructions: instructions.input.value,
        documents: choices.filter(choice => choice.check.checked).map(choice => choice.id)
      });
      await productRefreshProjects(); await productReadProject(result.id);
    } catch (error) { productError.textContent = error.message; }
    finally { submit.disabled = false; }
  };
  productBody.append(form);
  if (project) productBody.append(productButton('Supprimer le projet', async () => {
    if (!confirm(productText('Supprimer le projet ? Les conversations et les fichiers seront conservés.'))) return;
    await api('/projects/' + project.id + '/delete', {}); await productProjectList();
  }, 'text-button'));
  name.input.focus();
}

async function productReadProject(pid) {
  const project = await api('/projects/' + pid);
  const library = await api('/library');
  productPanel(project.name, true);
  productBody.append(productNode('p', project.instructions || 'Aucune consigne de projet.', 'product-user-text'));
  if (project.documents.length) {
    productBody.append(productNode('h3', 'Documents du projet'));
    for (const node of library.nodes.filter(node => project.documents.includes(node.id))) {
      productBody.append(productButton(node.name, () => productReadDocument(node.id), 'product-session'));
    }
  }
  productBody.append(productButton('Nouvelle conversation dans ce projet', () => {
    if (busy) throw new Error(productText('Attends la fin de la réponse.'));
    productActiveProject = pid; productProjectSelect.value = pid; newChat(); productDialog.close();
  }));
  productBody.append(productNode('h3', 'Conversations'));
  if (!project.sessions.length) productBody.append(productNode('p', 'Aucune conversation.', 'product-empty'));
  for (const session of project.sessions) productBody.append(productButton(session.title, async () => {
    if (busy) throw new Error(productText('Attends la fin de la réponse.'));
    productDialog.close(); await openSession(session.id);
  }, 'product-session'));
  productBody.append(productNode('h3', 'Livrables'));
  if (!project.files.length) productBody.append(productNode('p', 'Les fichiers créés dans les conversations apparaîtront ici.', 'product-empty'));
  for (const file of project.files) {
    const link = productNode('a', file.name, 'product-session'); link.href = '/api/files/' + encodeURIComponent(file.id); link.target = '_blank'; link.rel = 'noopener'; productBody.append(link);
  }
  productBody.append(productButton('Tous les projets', () => productProjectList()));
}

function productAnswerControls(assistant, message) {
  if (!message.id || assistant.article.dataset.productControls) return;
  assistant.article.dataset.productControls = String(message.id);
  const bar = productNode('div', '', 'answer-actions');
  const up = productButton('👍', () => vote(1), 'text-button'); up.setAttribute('aria-label', 'Réponse utile');
  const down = productButton('👎', () => { form.hidden = !form.hidden; }, 'text-button'); down.setAttribute('aria-label', 'Signaler un problème');
  const form = productNode('form', '', 'feedback-form'); form.hidden = true;
  const reason = productField('Quel problème as-tu rencontré ?', 'select');
  for (const [value, text] of [['incorrect', 'Incorrect'], ['slow', 'Trop lent'], ['misunderstood', 'Demande mal comprise'], ['file', 'Fichier inutilisable'], ['other', 'Autre']]) {
    const option = productNode('option', text); option.value = value; reason.input.append(option);
  }
  const comment = productField('Précision facultative', 'textarea', message.feedback?.comment || ''); comment.input.maxLength = 1000;
  const submit = productNode('button', 'Envoyer le retour', 'secondary'); submit.type = 'submit';
  const status = productNode('span', '', 'field-help'); status.setAttribute('role', 'status');
  const update = () => {
    up.setAttribute('aria-pressed', String(message.feedback?.vote === 1));
    down.setAttribute('aria-pressed', String(message.feedback?.vote === -1));
  };
  async function vote(value) {
    try {
      const voteValue = message.feedback?.vote === value && value === 1 ? 0 : value;
      const result = await api('/messages/' + message.id + '/feedback', {vote: voteValue, reason: value < 0 ? reason.input.value : '', comment: value < 0 ? comment.input.value : ''});
      message.feedback = result; form.hidden = true; update(); status.textContent = productText('Retour enregistré.');
    } catch (error) { status.textContent = error.message; }
  }
  form.onsubmit = async event => { event.preventDefault(); submit.disabled = true; try { await vote(-1); } finally { submit.disabled = false; } };
  form.append(reason.wrapper, comment.wrapper, submit);
  bar.append(up, down, productButton('Partager', () => productShare(message), 'text-button'), status);
  assistant.article.append(bar, form); update();
}

async function productShare(message) {
  productPanel('Partager ce résultat');
  productBody.append(productNode('p', 'Toute personne disposant du lien pourra lire cette réponse et télécharger les fichiers cochés.', 'field-help'));
  productBody.append(productNode('pre', message.content || '', 'share-preview product-user-text'));
  const choices = [];
  for (const file of message.files || []) {
    const label = productNode('label', '', 'product-check'); const check = productNode('input'); check.type = 'checkbox';
    choices.push({check, id: file.id}); label.append(check, document.createTextNode(file.name)); productBody.append(label);
  }
  const days = productField('Expiration', 'select');
  for (const day of [1, 7, 30]) { const option = productNode('option', day + ' jour(s)'); option.value = day; days.input.append(option); }
  days.input.value = '7'; productBody.append(days.wrapper);
  const create = productButton('Créer le lien', async () => {
    const result = await api('/messages/' + message.id + '/share', {days: Number(days.input.value), files: choices.filter(choice => choice.check.checked).map(choice => choice.id)});
    const link = productField('Lien de partage', 'input', result.url); link.input.readOnly = true;
    productBody.append(link.wrapper, productButton('Copier le lien', async () => { await navigator.clipboard.writeText(result.url); }));
    const preview = productNode('a', 'Ouvrir le lien'); preview.href = result.url; preview.target = '_blank'; preview.rel = 'noopener noreferrer'; productBody.append(preview);
    create.hidden = true; link.input.focus(); link.input.select();
  }, 'primary');
  productBody.append(create, productNode('p', 'Tu peux révoquer ce lien dans Mon espace → Partages.', 'field-help'));
}

async function productPersonal(tab = 'memory') {
  const data = tab === 'templates' ? null : await api('/personal');
  productPanel('Mon espace');
  const tabs = productNode('nav', '', 'product-tabs'); tabs.setAttribute('aria-label', 'Rubriques de mon espace');
  for (const [key, title] of [['memory', 'Mémoire'], ['tasks', 'Tâches et rappels'], ['shares', 'Partages'], ['templates', 'Modèles PowerPoint']]) {
    const button = productButton(title, () => productPersonal(key)); button.setAttribute('aria-current', String(tab === key)); tabs.append(button);
  }
  productBody.append(tabs);
  if (tab === 'templates') { await productPowerpointTemplates(); return; }
  if (tab === 'memory') {
    productBody.append(productNode('p', 'Ces souvenirs sont utilisés entre tes conversations. Tu peux les corriger ou les oublier.', 'field-help'));
    productBody.append(productButton('Ajouter un souvenir', () => productEditMemory()));
    if (!data.notes.length) productBody.append(productNode('p', 'Aucun souvenir enregistré.', 'product-empty'));
    for (const note of data.notes) {
      const card = productNode('section', '', 'product-card');
      card.append(productNode('h3', note.name, 'product-user-text'), productNode('p', note.text, 'product-user-text'), productButton('Modifier', () => productEditMemory(note)), productButton('Oublier', async () => {
        if (!confirm(productText('Oublier ce souvenir ?'))) return;
        await api('/personal/memory', {...note, action: 'forget'}); await productPersonal();
      }, 'text-button')); productBody.append(card);
    }
  } else if (tab === 'tasks') {
    if (!data.tasks.length && !data.reminders.length) productBody.append(productNode('p', 'Demande un rappel ou une tâche programmée dans le chat pour commencer.', 'product-empty'));
    for (const [kind, list] of [['reminders', data.reminders], ['tasks', data.tasks]]) {
      productBody.append(productNode('h3', kind === 'tasks' ? 'Tâches programmées' : 'Rappels'));
      for (const task of list) {
        const card = productNode('section', '', 'product-card');
        card.append(productNode('strong', task.name || task.text, 'product-user-text'), productNode('p', productState(task.state), 'product-state'));
        const when = task.next_run || task.when;
        if (when) card.append(productNode('p', new Date(when).toLocaleString(I18N.locale), 'field-help'));
        if (task.last_result) card.append(productNode('p', task.last_result, 'product-user-text'));
        if (['active', 'pending', 'paused', 'running'].includes(task.state)) {
          for (const [action, title] of [[task.state === 'paused' ? 'resume' : 'pause', task.state === 'paused' ? 'Reprendre' : 'Suspendre'], ['cancel', 'Annuler']]) {
            card.append(productButton(title, async () => {
              await api('/personal/' + kind + '/' + task.id, {action}); await productPersonal('tasks');
            }));
          }
        }
        if (kind === 'tasks') card.append(productButton('Historique des exécutions', async () => {
          const result = await api('/personal/tasks/' + task.id + '/runs');
          productPanel('Historique des exécutions');
          if (!result.runs.length) productBody.append(productNode('p', 'Aucune exécution.', 'product-empty'));
          for (const run of result.runs) {
            const entry = productNode('section', '', 'product-card');
            entry.append(productNode('strong', productState(run.state)), productNode('p', new Date(run.created * 1000).toLocaleString(I18N.locale)), productNode('p', run.result || '', 'product-user-text')); productBody.append(entry);
          }
          productBody.append(productButton('Retour', () => productPersonal('tasks')));
        }));
        productBody.append(card);
      }
    }
  } else {
    const shares = await api('/shares');
    if (!shares.length) productBody.append(productNode('p', 'Aucun lien de partage.', 'product-empty'));
    for (const share of shares) {
      const card = productNode('section', '', 'product-card');
      const active = !share.revoked && share.expires * 1000 > Date.now();
      card.append(productNode('p', share.preview, 'product-user-text'), productNode('p', share.revoked ? 'Révoqué' : active ? 'Actif' : 'Expiré', 'product-state'));
      card.append(productNode('p', new Date(share.expires * 1000).toLocaleString(I18N.locale), 'field-help'));
      if (active) card.append(productButton('Révoquer le lien', async () => {
        await api('/shares/' + share.id + '/revoke', {}); await productPersonal('shares');
      }));
      productBody.append(card);
    }
  }
}

async function productPowerpointTemplates() {
  const data = await api('/powerpoint-templates');
  productBody.append(productNode('p', 'Ajoute un fichier .potx ou .pptx et donne-lui un nom de référence. Dans le chat, écris par exemple : « Crée une présentation avec le modèle AMD1 ».', 'field-help'));
  if (current) {
    const selection = await api('/sessions/' + current + '/powerpoint-template');
    if (selection.template) {
      const chosen = productNode('div', '', 'ppt-template-selection');
      chosen.append(productNode('p', 'Modèle de cette conversation : ' + selection.template.name, 'product-user-text'));
      chosen.append(productButton('Ne plus utiliser de modèle', async () => {
        await api('/sessions/' + current + '/powerpoint-template', {template:null}); await productPersonal('templates');
      }, 'text-button')); productBody.append(chosen);
    }
  }
  const form=productNode('form', '', 'ppt-template-upload');
  const name=productField('Nom de référence'); name.input.required=true; name.input.maxLength=64; name.input.placeholder='AMD1'; name.input.name='template_name';
  const file=productField('Fichier PowerPoint'); file.input.type='file'; file.input.accept='.potx,.pptx'; file.input.required=true; file.input.name='template_file';
  const submit=productNode('button','Ajouter le modèle','primary'); submit.type='submit';
  form.append(name.wrapper,file.wrapper,submit);
  form.onsubmit=async event=>{
    event.preventDefault();submit.disabled=true;productError.textContent='';
    try {
      const chosen=file.input.files[0];if(!chosen)throw new Error(productText('Choisis un fichier PowerPoint.'));
      const query=new URLSearchParams({name:name.input.value.trim(),filename:chosen.name});
      const response=await fetch('/api/powerpoint-templates?'+query,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/octet-stream','X-KChat-Request':'1'},body:chosen});
      const value=await response.json();if(!response.ok)throw new Error(typeof value.detail==='string'?value.detail:productText('Le modèle n’a pas pu être enregistré.'));
      await productPersonal('templates');
    } catch(error){productError.textContent=error.message;} finally{submit.disabled=false;}
  };
  productBody.append(form);
  if(!data.templates.length)productBody.append(productNode('p','Aucun modèle PowerPoint enregistré.','product-empty'));
  for(const template of data.templates){
    const card=productNode('section','','product-card ppt-template-card');
    if(template.preview_url){const image=document.createElement('img');image.className='ppt-template-preview';image.alt=productText('Aperçu du modèle')+' '+template.name;image.src=template.preview_url;image.loading='lazy';card.append(image);}
    card.append(productNode('h3',template.name,'product-user-text'));
    card.append(productNode('p',template.metadata.format.toUpperCase()+' · '+template.metadata.layouts.length+' disposition(s)','field-help'));
    const actions=productNode('div','','ppt-template-actions');
    actions.append(productButton('Utiliser',async()=>{
      if(busy)throw new Error(productText('Attends la fin de la réponse.'));
      if(current){await api('/sessions/'+current+'/powerpoint-template',{template:template.id});notice('chat-error',productText('Modèle sélectionné : ')+template.name);}
      else $('prompt').value='Avec le modèle '+template.name+', ';
      productDialog.close();$('prompt').focus();
    }));
    actions.append(productButton('Renommer',async()=>{
      const next=prompt(productText('Nouveau nom de référence'),template.name);if(next===null)return;
      await api('/powerpoint-templates/'+template.id+'/rename',{name:next});await productPersonal('templates');
    },'text-button'));
    const download=productNode('a','Télécharger l’original','secondary');download.href=template.source_url;download.download='';actions.append(download);
    actions.append(productButton('Supprimer',async()=>{
      if(!confirm(productText('Supprimer ce modèle ? Les présentations déjà créées sont conservées.')))return;
      await api('/powerpoint-templates/'+template.id+'/delete',{});await productPersonal('templates');
    },'text-button'));card.append(actions);productBody.append(card);
  }
}

function productState(state) {
  return productText({active: 'Actif', pending: 'À venir', paused: 'Suspendu', running: 'En cours', cancelled: 'Annulé', completed: 'Terminé', failed: 'Échec', done: 'Terminé', delivering: 'Envoi en cours', interrupted: 'Interrompu', uncertain: 'À vérifier', cancel_requested: 'Annulation demandée', stopping: 'Arrêt en cours', starting: 'Démarrage'}[state] || state);
}

function productEditMemory(note = null) {
  productPanel(note ? 'Modifier le souvenir' : 'Ajouter un souvenir');
  const form = productNode('form'); const name = productField('Nom du souvenir', 'input', note?.name || '');
  name.input.required = true; name.input.maxLength = 100; name.input.readOnly = !!note;
  const text = productField('Souvenir', 'textarea', note?.text || ''); text.input.required = true; text.input.maxLength = 1600; text.input.rows = 5;
  const submit = productNode('button', 'Enregistrer', 'primary'); submit.type = 'submit';
  form.append(name.wrapper, text.wrapper, submit);
  form.onsubmit = async event => {
    event.preventDefault(); submit.disabled = true;
    try { await api('/personal/memory', {name: name.input.value, text: text.input.value, action: 'save'}); await productPersonal(); }
    catch (error) { productError.textContent = error.message; }
    finally { submit.disabled = false; }
  };
  productBody.append(form); (note ? text.input : name.input).focus();
}

async function productReadDocument(nid, offset = 0) {
  const data = await api('/library/' + nid + '/reading?offset=' + offset);
  productPanel(data.name, true);
  productBody.append(productNode('p', 'Texte extrait · passages ' + Math.min(offset + 1, data.total) + '–' + Math.min(offset + 5, data.total) + ' / ' + data.total, 'field-help'));
  if (data.extraction.truncated) productBody.append(productNode('p', 'Extraction limitée à un million de caractères.', 'notice'));
  if (data.extraction.empty_pages?.length) productBody.append(productNode('p', 'Pages sans texte reconnu' + ' · ' + data.extraction.empty_pages.join(', '), 'notice'));
  if (data.extraction.pages) productBody.append(productNode('p', data.extraction.pages + ' page(s) dans le fichier importé', 'field-help'));
  for (const chunk of data.chunks) {
    const entry = productNode('section', '', 'product-card');
    entry.append(productNode('h3', '#' + (chunk.ordinal + 1)), productNode('pre', chunk.text, 'product-user-text')); productBody.append(entry);
  }
  const nav = productNode('div', '', 'product-tabs');
  if (offset > 0) nav.append(productButton('Précédent', () => productReadDocument(nid, Math.max(0, offset - 5))));
  if (offset + 5 < data.total) nav.append(productButton('Suivant', () => productReadDocument(nid, offset + 5)));
  productBody.append(nav);
}
