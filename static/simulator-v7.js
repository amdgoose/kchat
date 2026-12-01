(function () {
  'use strict';
  const E=window.KChatSimulator, $=id=>document.getElementById(id), STORAGE='kchat-simulator-v1';
  const nf=(n,d=1)=>new Intl.NumberFormat(window.KChatSimLocale?.locale||'fr-FR',{maximumFractionDigits:d}).format(n);
  const node=(tag,text,cls)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;};
  const groups=[
    {title:'Usage & contexte',open:true,help:'Un batch = plusieurs séquences générées ensemble. Le contexte est le nombre total de tokens d’entrée par séquence.',fields:[
      ['context','Contexte d’entrée','tokens'],['output','Réponse visible','tokens'],['batch','Séquences en parallèle','batch'],['thinking','Raisonnement caché','tokens'],
      ['prefix','Préfixe déjà en cache','tokens','Cache réutilisable déjà disponible ; aucune lecture du prompt n’est facturée pour ces tokens.'],
      ['fixedLatency','Attente + réseau','ms','Ajout fixe avant la réponse. N’inclut pas le préfill ni les tokens cachés.']]},
    {title:'GPU & efficacités',open:true,help:'Par GPU. Les TFLOPS sont indépendants du nombre de bits des poids : ajustez-les au format de calcul et aux kernels disponibles.',fields:[
      ['memory','VRAM disponible','Gio'],['bandwidth','Bande passante HBM','Go/s'],['compute','Calcul matriciel dense','TFLOPS'],
      ['bwEfficiency','Efficacité mémoire','%'],['computeEfficiency','Efficacité calcul décode','%'],['prefillEfficiency','Efficacité calcul préfill','%'],
      ['reserve','Réserve / GPU','Gio','Runtime, activations de pointe, fragmentation et autres services.'],['overhead','Surcoût séquentiel / étape','ms','Kernels, lancement, déquantification et synchronisations non couverts par les plafonds. Hypothèse à mesurer.']]},
    {title:'Multi-GPU & liaisons',open:true,help:'Tensor parallel : le modèle est partagé entre les GPU. Un bridge est un pont physique xGMI ou NVLink, pas un protocole universel. Les plafonds sont par sens, les efficacités et latences des hypothèses modifiables.',fields:[
      ['gpus','Nombre de GPU','TP'],['link','Type de liaison','select'],['topology','Chemin entre les GPU','select'],['algorithm','Algorithme de collectif','select'],
      ['communicationBW','Plafond par sens','Go/s','Par chemin actif / port d’injection GPU. Ne pas saisir la somme émission + réception ni multiplier par le nombre de GPU.'],
      ['linkEfficiency','Efficacité de liaison','%'],['communicationLatency','Latence / saut','µs','Hypothèse par étape de communication et par saut. À calibrer sur de petits collectifs.'],
      ['linkHops','Sauts par chemin','sauts'],['contention','Partage / contention','×','1 = chemin dédié. 2 = débit disponible divisé par deux. La latence n’est pas divisée.'],['communicationBits','Format des activations','bits'],
      ['collectives','Collectives / couche','nombre','2 all-reduce par couche par défaut. 0 = étude d’une borne sans communications.'],
      ['hostBW','RAM CPU partagée','Go/s','Sans P2P : bande passante totale disponible aux copies de tous les GPU.'],['hostLatency','Surcoût RAM CPU','µs','Par étape du collectif, uniquement pour le chemin sans P2P.']]},
    {title:'Poids & architecture',open:false,help:'La VRAM contient tous les paramètres. Un MoE peut n’en lire qu’une partie par étape ; le batching augmente l’union des experts utilisés.',fields:[
      ['architecture','Architecture','select'],['params','Paramètres totaux','milliards'],['active','Actifs / token (calcul)','milliards','MoE uniquement : coût matriciel actif, sans confondre avec les poids résidents.'],
      ['bits','Poids : précision moyenne','bits'],['weightOverhead','Surcoût poids','%','Métadonnées de quantification et couches conservées à plus haute précision.'],
      ['actualWeights','Poids réels chargés','Go','0 = calcul automatique. Sinon remplace paramètres × bits pour le stockage et le trafic.'],
      ['shared','Paramètres partagés','milliards','MoE : hypothèse sur la partie lue par tous les tokens.'],['experts','Experts routés / couche','experts'],['selected','Experts choisis / token','experts'],
      ['layers','Couches totales','couches'],['attentionLayers','Couches à attention globale','couches','Pour un hybride, exclure les couches linéaires/récurrentes. Une même fenêtre glissante s’applique à toutes les couches d’attention simulées.'],
      ['heads','Têtes de requête Q','têtes'],['kvHeads','Têtes K/V','têtes'],['headDim','Dimension de tête','valeurs'],['hidden','Dimension cachée','valeurs'],['maxContext','Contexte maximal','tokens']]},
    {title:'KV cache & trafic',open:false,help:'La résidence et le trafic du KV évoluent avec le contexte. Le format doit être supporté par le moteur d’inférence.',fields:[
      ['kvBits','Précision KV','bits'],['kvOverhead','Métadonnées KV','%'],['kvTraffic','Facteur de lecture KV','×','1 = une lecture idéale du cache par étape. Augmenter pour représenter des relectures.'],
      ['localLayers','Couches à attention locale','couches'],['localWindow','Fenêtre locale','tokens'],
      ['kvElements','Largeur KV stockée / couche','valeurs','0 = GQA classique. MLA : latent KV + composante RoPE, selon le moteur.'],['kvReplicated','Cache KV répliqué en TP','select'],
      ['valueDim','Dimension des têtes V','valeurs','0 = identique à la tête Q/K. Permet les dimensions différentes de MLA.'],
      ['window','Fenêtre d’attention','tokens','0 = attention globale sans fenêtre.'],['state','État récurrent / séquence','Gio','Pour les architectures hybrides : résidence fixe, lue et écrite à chaque étape.'],
      ['activationTraffic','Trafic activations','×','Multiple de couches × dimension cachée × 2 octets par token. Approximation des transferts intermédiaires.'],
      ['computeExtra','Calcul supplémentaire','%','Marge sur les FLOP : opérations non matricielles, routage, déquantification… Ne remplace pas une mesure des kernels.']]},
    {title:'Préfill',open:false,help:'Le préfill se calcule séparément du décodage et inclut les communications des blocs non cachés.',fields:[
      ['chunk','Bloc de préfill','tokens'],['prefillTraffic','Facteur trafic préfill','×','Majore une approximation minimale : poids par bloc, KV et activations. TTFT à calibrer en priorité.']]},
    {title:'Votre mesure réelle',open:true,help:'Mesure de décodage uniquement, par séquence au contexte d’entrée saisi. Ne pas utiliser le débit total du batch ou le débit qui inclut le préfill.',fields:[
      ['observed','Débit observé / utilisateur','tok/s','0 = aucune mesure. Le rapport au plafond donne l’efficacité globale apparente de cette configuration.']]}
  ];
  const gpuFields=new Set(['bandwidth','compute','memory']);
  const linkFields=new Set(['communicationBW','communicationLatency','linkEfficiency']);
  const choices={architecture:{dense:'Dense',moe:'MoE / hybride MoE'},kvReplicated:{0:'Non · partition selon les têtes KV',1:'Oui · latent conservé sur chaque GPU'},link:{custom:'Liaison personnalisée',...Object.fromEntries(Object.entries(E.LINKS).map(([id,p])=>[id,p.name]))},topology:E.TOPOLOGIES,algorithm:E.ALGORITHMS};
  const validResult=r=>r.runnable;
  const modelFields=new Set(['architecture','params','active','bits','weightOverhead','actualWeights','shared','experts','selected','layers','attentionLayers','heads','kvHeads','headDim','hidden','maxContext','state','window','localLayers','localWindow','kvElements','kvReplicated','valueDim']);
  let current={...E.DEFAULTS}, result=null, renderPending=false, measuredReference=null, referenceScope=null;
  function option(value,text){const o=node('option',text);o.value=value;return o;}
  const sortedModels=Object.entries(E.MODELS).sort((a,b)=>a[1].params-b[1].params||a[1].name.localeCompare(b[1].name));
  const filterFamilies=[...new Set(sortedModels.map(([,m])=>m.family))].sort();
  for(const name of filterFamilies)$('model-family').append(option(name,name));
  function refreshModels(selected=$('model').value||current.model){
    const query=$('model-search').value.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase();
    const family=$('model-family').value,size=$('model-size').value;
    const matches=sortedModels.filter(([,m])=>{
      const text=(m.name+' '+m.family+' '+(m.repo||'')).normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase();
      const inSize=!size||size==='tiny'&&m.params<1||size==='small'&&m.params>=1&&m.params<7||size==='medium'&&m.params>=7&&m.params<30||size==='large'&&m.params>=30&&m.params<100||size==='xl'&&m.params>=100&&m.params<500||size==='xxl'&&m.params>=500;
      return text.includes(query)&&(!family||m.family===family)&&inSize;
    });
    $('model').replaceChildren();
    const label=m=>m.name+' · '+nf(m.params,3)+'B'+(m.limited?' · ◇':'');
    for(const [id,m]of matches)$('model').append(option(id,label(m)));
    if(E.MODELS[selected]&&!matches.some(([id])=>id===selected)){
      const group=node('optgroup');group.label='Sélection actuelle hors filtre';group.append(option(selected,label(E.MODELS[selected])));$('model').append(group);
    }
    $('model').append(option('custom','Modèle personnalisé'));$('model').value=selected;
    $('model-count').textContent=nf(matches.length,0)+' modèles · triés par paramètres totaux croissants';
  }
  for(const id of ['model-search','model-family','model-size'])$(id).addEventListener(id==='model-search'?'input':'change',()=>refreshModels());
  for(const [id,p]of Object.entries(E.GPUS)) $('gpu').append(option(id,p.name));
  $('gpu').append(option('custom','GPU personnalisé'));
  for(const group of groups){
    const details=node('details',undefined,'parameter-group');details.open=group.open;
    details.append(node('summary',group.title),node('p',group.help,'group-help'));
    const grid=node('div',undefined,'field-grid');
    for(const [id,label,unit,help] of group.fields){
      const wrapper=node('div',undefined,'field'+(id==='observed'||unit==='select'||id==='actualWeights'?' full':''));
      const l=node('label');l.htmlFor=id;
      const line=node('span',undefined,'field-label');line.append(node('span',label));
      if(unit!=='select')line.append(node('span',unit,'field-unit'));
      l.append(line);let input;
      if(unit==='select'){input=node('select');for(const [key,text]of Object.entries(choices[id]))input.append(option(key,text));}
      else{input=node('input');input.type='number';const [min,max,int]=E.RANGES[id];input.min=min;input.max=max;input.step=int?'1':'any';input.required=true;input.inputMode='decimal';}
      input.name=id;input.id=id;l.append(input);wrapper.append(l);
      if(help){const p=node('small',help);p.id=id+'-help';wrapper.append(p);input.setAttribute('aria-describedby',p.id);}
      grid.append(wrapper);
    }
    details.append(grid);$('parameter-groups').append(details);
    if(group.title==='Multi-GPU & liaisons'){const info=node('div',undefined,'link-info');info.id='link-info';details.append(info);}
  }
  function fill(c){refreshModels(c.model);for(const key of Object.keys(E.RANGES))$(key).value=c[key];for(const key of ['architecture','gpu','link','topology','algorithm'])$(key).value=c[key];toggleMoE(c.architecture);toggleHost(c.topology);}
  function toggleMoE(arch){for(const id of ['active','shared','experts','selected'])$(id).disabled=arch!=='moe';}
  function toggleHost(topology){for(const id of ['hostBW','hostLatency'])$(id).disabled=topology!=='host';}
  function read(){
    const c={};for(const key of Object.keys(E.RANGES))c[key]=$(key).value;
    for(const key of ['architecture','model','gpu','link','topology','algorithm'])c[key]=$(key).value;
    if(c.architecture==='dense'){c.active=c.params;$( 'active').value=c.params;}
    return E.normalize(c,true);
  }
  function feedback(message=''){$('config-feedback').textContent=message;}
  function storeConfig(){try{localStorage.setItem(STORAGE,JSON.stringify({version:3,parameters:current}));}catch{feedback('Stockage local indisponible : vous pouvez exporter les paramètres.');}}
  function loadConfig(){try{const saved=JSON.parse(localStorage.getItem(STORAGE)||'null');if([1,2,3].includes(saved?.version))return E.normalize(E.migrateSaved(saved.parameters),true);}catch{feedback('La configuration mémorisée était invalide. Les valeurs par défaut ont été rétablies.');}return {...E.DEFAULTS};}
  function setConfig(c){current=E.normalize(c,true);fill(current);update();}
  function withGPU(c,id){const p=E.GPUS[id],previous=E.GPUS[c.gpu];return {...c,...p,reserve:p.reserve??(previous?.reserve===c.reserve?E.DEFAULTS.reserve:c.reserve),gpu:id};}
  $('configuration').addEventListener('submit',e=>e.preventDefault());
  $('configuration').addEventListener('change',e=>{
    if(e.target.id==='model' && E.MODELS[e.target.value]){setConfig({...readFallback(),...E.MODELS[e.target.value],model:e.target.value,allowApproximation:0});return;}
    if(e.target.id==='gpu' && E.GPUS[e.target.value]){setConfig(withGPU({...readFallback(),gpu:current.gpu},e.target.value));return;}
    if(e.target.id==='link' && E.LINKS[e.target.value]){setConfig({...readFallback(),...E.LINKS[e.target.value],link:e.target.value});return;}
    if(['model','gpu','link'].includes(e.target.id)){update();return;}
    if(e.target.id==='topology'){setConfig({...readFallback(),linkHops:e.target.value==='direct'?1:2});}
  });
  $('configuration').addEventListener('input',e=>{
    if(['model','gpu','link','topology','model-search','model-family','model-size'].includes(e.target.id))return;
    if(gpuFields.has(e.target.id))$('gpu').value='custom';
    if(modelFields.has(e.target.id)&&!E.MODELS[$('model').value]?.limited)$('model').value='custom';
    if(linkFields.has(e.target.id))$('link').value='custom';
    if(e.target.id==='architecture')toggleMoE(e.target.value);
    if(!renderPending){renderPending=true;requestAnimationFrame(()=>{renderPending=false;update();});}
  });
  function readFallback(){try{return read();}catch{return current;}}
  $('reset').addEventListener('click',()=>{feedback();setConfig({...E.DEFAULTS});});
  $('example-memory').addEventListener('click',()=>setConfig({...E.DEFAULTS}));
  $('example-kchat').addEventListener('click',()=>setConfig({...E.DEFAULTS,...E.MODELS.qwen35,...E.GPUS.mi210,...E.LINKS.xgmi_mi210,model:'qwen35',gpu:'mi210',link:'xgmi_mi210',gpus:2}));
  $('export').addEventListener('click',()=>{
    try{const c=read();const url=URL.createObjectURL(new Blob([JSON.stringify({version:3,parameters:c},null,2)+'\n'],{type:'application/json'}));
      const a=node('a');a.href=url;a.download='kchat-simulator.json';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);feedback('Configuration exportée.');}
    catch(e){feedback(e.message);}
  });
  $('import').addEventListener('click',()=>$('import-file').click());
  $('import-file').addEventListener('change',async e=>{
    const f=e.target.files[0];if(!f)return;
    try{if(f.size>65536)throw new Error('Fichier trop volumineux (64 Ko maximum).');
      const saved=JSON.parse(await f.text());if(![1,2,3].includes(saved.version)||!saved.parameters)throw new Error('Format attendu : export JSON du simulateur KChat V1, V2 ou V3.');
      setConfig(E.normalize(E.migrateSaved(saved.parameters),true));feedback('Configuration importée et recalculée.');}
    catch(error){feedback('Import refusé : '+error.message);}finally{e.target.value='';}
  });
  function table(headers,rows,selected=-1){const t=node('table'),thead=node('thead'),tr=node('tr');for(const h of headers)tr.append(node('th',h));thead.append(tr);t.append(thead);const b=node('tbody');rows.forEach((row,i)=>{const r=node('tr',undefined,i===selected?'selected':undefined);for(const cell of row){const td=node('td');td.append(cell instanceof Node?cell:document.createTextNode(String(cell)));r.append(td);}b.append(r);});t.append(b);return t;}
  function update(){
    let r;
    try{current=read();r=E.estimate(current);result=r;}
    catch(error){$('validation').textContent='Vérifiez les paramètres : '+error.message;$('validation').hidden=false;$('result-content').classList.add('stale');return;}
    $('validation').hidden=true;$('result-content').classList.remove('stale');storeConfig();
    const c=r.config,valid=validResult(r);
    $('rate').textContent=valid?nf(r.start.tps):'—';
    $('tpot').textContent=valid?nf(r.start.seconds*1000,2):'—';
    $('ttft').textContent=valid?nf(r.ttft,2):'—';$('e2e').textContent=valid?nf(r.e2e,1):'—';
    $('metrics').classList.toggle('unavailable',!valid);
    $('rate-label').textContent='Débit du calcul simplifié / utilisateur';
    $('projection-quality').textContent=r.coverage==='minimal'?'≈ Estimation très approximative · configuration architecturale indisponible':r.approximate?'≈ Estimation approximative · architecture partiellement couverte':'Projection analytique · non calibrée';
    $('projection-quality').className=r.approximate?'feedback':'hint';
    $('projection-feasibility').hidden=valid;
    $('projection-feasibility').textContent=valid?'':'Configuration non exécutable : aucun débit réalisable ne peut être annoncé. Le calcul théorique reste disponible dans le détail de dimensionnement.';
    $('ideal-rate').textContent=valid?'Borne simplifiée sans surcoûts : '+nf(r.ideal.tps)+' tok/s':'Impossible dans cette configuration';
    $('aggregate').textContent=valid?nf(r.start.totalTps)+' tok/s au total · batch '+c.batch:'Débit indisponible';
    $('response-length').textContent=valid?nf(c.output,0)+' tokens visibles · moyenne '+nf(r.averageTps)+' tok/s':'Durée indisponible';
    $('bottleneck').classList.toggle('status-error',!valid);
    $('bottleneck').textContent=!r.feasible?'VRAM insuffisante':!r.contextValid?'Contexte dépassé':!r.link.valid?'Liaison incompatible':!r.parallelValid?'Découpage TP incompatible':r.start.comm>Math.max(r.start.computeTime,r.start.memoryTime)?'Limite du calcul simplifié : communications':r.start.bound==='memory'?'Limite du calcul simplifié : mémoire':'Limite du calcul simplifié : calcul';
    $('results-title').textContent=c.batch===1?'Une séquence, à ce contexte':c.batch+' séquences en parallèle';
    $('intensity').textContent=nf(r.start.intensity,2)+' FLOP / octet';
    measuredReference=renderMeasuredReference(r);renderMemory(r);renderCapacity(r);renderWarnings(r);renderRoofline(r);renderCurves(r);renderObserved(r);renderAudit(r);renderGPUs(r);renderInterconnect(r);renderModelInfo(r);
    if(!demo.running&&!demo.started)prepareDemos();
  }
  function renderMeasuredReference(r){
    const M=window.KChatSimMeasurements,match=r.runnable&&M.matching(r.config),box=$('measured-reference');
    box.hidden=!match;
    if(referenceScope!==match){$('analytical-results').open=!match;referenceScope=match;}
    if(!match){box.replaceChildren();return null;}
    const d=M.data;box.replaceChildren();
    const title=node('h3','Références mesurées sur le serveur KChat');title.id='measured-title';
    box.append(node('p','MESURES RÉELLES · 01/12/2026','eyebrow'),title,
      node('p','Qwen3.6-35B-A3B · BF16 · 2 MI210 · xGMI · batch 1','hint'),node('p',d.profile,'hint'));
    box.append(node('p','Les mesures ci-dessous sont fixes. Elles ne prédisent pas votre scénario et ne changent pas avec les curseurs. Aucun coefficient universel n’est appliqué aux autres GPU ou modèles.','hint'));
    const rows=d.enginePoints.map(p=>[nf(p.minContext,0)+'–'+nf(p.maxContext,0),nf(p.decodeTps,1)+' tok/s',nf(p.endToEndTps,1)+' tok/s',nf(p.ttftSeconds,2)+' s']);
    const scroll=node('div',undefined,'table-scroll');scroll.append(table(['Contexte mesuré','Décodage moteur','Moteur avec préfill','Premier token moteur'],rows));box.append(scroll);
    box.append(node('p','Deux répétitions par point, sortie de 256 tokens, raisonnement désactivé. Le débit de décodage exclut le préfill.','hint'));
    const chatScroll=node('div',undefined,'table-scroll');chatScroll.append(table(['Essai dans KChat','Tokens d’entrée','Tokens de sortie','Durée totale','Compteur KChat'],d.kchatPoints.map(p=>[p.language==='fr'?'Français':'Anglais',nf(p.inputTokens,0),nf(p.outputTokens,0),nf(p.seconds,1)+' s',nf(p.averageTps,1)+' tok/s'])));box.append(chatScroll);
    box.append(node('p','KChat : essais texte sans outils ni fichiers, avec le contexte habituel et la politique de raisonnement du chat. Son compteur inclut toute la durée de la réponse.','hint'));
    const a=node('a','Protocole et résultats bruts publics');a.href='/static/simulator-kchat-reference-v7.json';a.target='_blank';a.rel='noopener';box.append(a);
    return d.enginePoints.reduce((a,b)=>Math.abs(a.targetContext-r.config.context)<=Math.abs(b.targetContext-r.config.context)?a:b);
  }
  function renderMemory(r){
    const c=r.config,m=r.memory,kvDiv=E.kvDivisor(c);
    const required=m.perGPU;
    const segments=[['weights','Poids',m.weights/c.gpus/E.GiB],['kv','KV final',m.kv/kvDiv/E.GiB],['state','État',m.state/c.gpus/E.GiB],['reserve','Réserve',c.reserve]];
    $('memory-label').textContent=(r.approximate?'≈ ':'')+nf(required/E.GiB,2)+' / '+nf(c.memory)+' Gio';
    const bar=$('memory-bar');bar.replaceChildren();$('memory-legend').replaceChildren();
    $('memory-panel').classList.toggle('capacity-exceeded',!r.feasible);
    const scale=Math.max(c.memory,required/E.GiB);
    for(const [cls,label,n]of segments){const s=node('span',undefined,cls);s.style.width=(100*n/scale)+'%';s.title=label+' : '+nf(n,3)+' Gio';bar.append(s);
      const item=node('span');item.append(node('i',undefined,'key '+cls),document.createTextNode(label+' '+nf(n,2)+' Gio'));$('memory-legend').append(item);}
    bar.setAttribute('aria-label',segments.map(([,label,n])=>label+' : '+nf(n,2)+' Gio').join(', '));
    if(!r.feasible){const marker=node('span',undefined,'capacity-marker');marker.style.left=(100*c.memory/scale)+'%';marker.title='Capacité GPU : '+nf(c.memory)+' Gio';bar.append(marker);}
    $('memory-note').textContent='Au dernier token ('+nf(c.context+c.thinking+c.output,0)+' tokens de contexte), réserve incluse. '+(r.feasible?'Marge / GPU : '+nf(c.memory-m.perGPU/E.GiB,2)+' Gio.':'Dépassement / GPU : '+nf(m.perGPU/E.GiB-c.memory,2)+' Gio.');
    if(r.approximate)$('memory-note').append(document.createTextNode(' Estimation mémoire indicative : le cache et les états spécifiques peuvent être incomplets.'));
  }
  function renderCapacity(r){
    const c=r.config,box=$('capacity-advice'),detail=$('theoretical-panel');box.replaceChildren();box.hidden=r.runnable;
    detail.hidden=r.runnable;if(r.runnable){detail.open=false;return;}
    if(!r.feasible){
      const available=Math.max(0,c.memory-c.reserve);
      const lead=r.memory.weights/c.gpus/E.GiB>available
        ?'Les poids seuls demandent environ '+nf(r.memory.weights/c.gpus/E.GiB,1)+' Gio par GPU, pour '+nf(available,1)+' Gio disponibles après réserve.'
        :'Poids, cache et réserve demandent environ '+nf(r.memory.perGPU/E.GiB,1)+' Gio par GPU, pour une capacité de '+nf(c.memory,1)+' Gio.';
      box.append(node('p',lead));
      if(c.architecture==='moe')box.append(node('p','Sans offload, tous les poids du MoE doivent résider en VRAM, même si seuls certains experts sont actifs par token.'));
      const counts=E.capacityOptions(c);
      box.append(node('p',counts.length?'Nombres de GPU compatibles avec les contraintes modélisées : '+counts.join(', ')+'. Le moteur et le câblage réels restent à vérifier.':'Aucune configuration compatible jusqu’à 16 GPU avec ces paramètres et cette liaison. Ajustez la quantification, la mémoire, le contexte ou la liaison.'));
    }else box.append(node('p','Corrigez la longueur de contexte, la liaison ou le découpage tensor-parallel. La mémoire disponible ne suffit pas à garantir une configuration compatible.'));
    $('theoretical-values').replaceChildren(table(['Calcul hors capacité · aucune prédiction d’offload','Valeur analytique'],[
      ['Débit hypothétique si toutes les contraintes étaient levées',nf(r.start.tps)+' tok/s'],
      ['TPOT hypothétique',nf(r.start.seconds*1000,2)+' ms']
    ]));
  }
  function renderWarnings(r){const box=$('warnings');box.replaceChildren();if(!r.warnings.length)return;const ul=node('ul');for(const w of r.warnings)ul.append(node('li',w));box.append(ul);}
  function renderModelInfo(r){
    const m=E.MODELS[r.config.model],box=$('model-info');box.replaceChildren();
    const gpu=E.GPUS[r.config.gpu];$('gpu-source').replaceChildren();if(gpu?.source){const a=node('a','Source des caractéristiques du GPU / APU');a.href=gpu.source;a.target='_blank';a.rel='noopener noreferrer';$('gpu-source').append(a);}
    if(!m){box.append(node('p','Configuration manuelle : vérifiez les paramètres et le support du moteur.','hint'));return;}
    box.append(node('p',m.limited?'◇ Estimation approximative · couverture architecturale partielle.':'Projection analytique générique · aucun débit mesuré inclus.','hint'));
    if(m.limitation)box.append(node('p',m.limitation,'hint'));
    if(m.parameterSource)box.append(node('p',m.parameterSource,'hint'));
    if(m.source){const a=node('a','Configuration et source du modèle');a.href=m.source;a.target='_blank';a.rel='noopener noreferrer';box.append(a);}
  }
  const NS='http://www.w3.org/2000/svg';
  function svgEl(tag,attrs={},text){const el=document.createElementNS(NS,tag);for(const [key,value]of Object.entries(attrs))el.setAttribute(key,value);if(text!==undefined)el.textContent=text;return el;}
  function plot(container,{title,description,series,xMin,xMax,yMin,yMax,xLabel,yLabel,logX=false,logY=false,xTicks,yTicks,points=[],wide=false}){
    if(!series.some(s=>s.data.some(p=>Number.isFinite(p.y)&&p.y>0))){$(container).replaceChildren(node('p','Aucune configuration compatible parmi les points testés. Ajustez la mémoire, le contexte, le nombre de GPU ou la liaison.','hint'));return;}
    const width=wide?750:440,height=wide?320:290,pad={l:66,r:25,t:22,b:60};
    const svg=svgEl('svg',{viewBox:`0 0 ${width} ${height}`,role:'img',class:wide?'wide-plot':'compact-plot','aria-labelledby':container+'-title '+container+'-desc'});
    svg.append(svgEl('title',{id:container+'-title'},title),svgEl('desc',{id:container+'-desc'},description));
    const transform=(v,min,max,log)=>log?(Math.log10(v)-Math.log10(min))/(Math.log10(max)-Math.log10(min)):(v-min)/(max-min);
    const x=v=>pad.l+transform(v,xMin,xMax,logX)*(width-pad.l-pad.r),y=v=>height-pad.b-transform(v,yMin,yMax,logY)*(height-pad.t-pad.b);
    for(const value of xTicks){if(value<xMin||value>xMax)continue;svg.append(svgEl('line',{x1:x(value),x2:x(value),y1:pad.t,y2:height-pad.b,class:'gridline'}),svgEl('text',{x:x(value),y:height-pad.b+23,'text-anchor':'middle'},value>=1000?nf(value/1000,1)+'k':nf(value,2)));}
    for(const value of yTicks){if(value<yMin||value>yMax)continue;svg.append(svgEl('line',{x1:pad.l,x2:width-pad.r,y1:y(value),y2:y(value),class:'gridline'}),svgEl('text',{x:pad.l-10,y:y(value)+4,'text-anchor':'end'},value>=1000?nf(value/1000,1)+'k':nf(value,2)));}
    svg.append(svgEl('text',{x:(pad.l+width-pad.r)/2,y:height-10,'text-anchor':'middle',class:'axis-label'},xLabel),svgEl('text',{transform:`translate(16 ${(pad.t+height-pad.b)/2}) rotate(-90)`,'text-anchor':'middle',class:'axis-label'},yLabel));
    for(const s of series){let path='',pen=false;for(const p of s.data){if(p.y===null||!Number.isFinite(p.y)||logY&&p.y<=0){pen=false;continue;}path+=(pen?'L':'M')+x(p.x).toFixed(2)+','+y(p.y).toFixed(2);pen=true;}if(path)svg.append(svgEl('path',{d:path,class:'line '+s.class}));}
    for(const p of points){if(p.y<=0||p.x<xMin||p.x>xMax||p.y<yMin||p.y>yMax)continue;const dot=svgEl('circle',{cx:x(p.x),cy:y(p.y),r:5,class:p.class});dot.append(svgEl('title',{},p.label));svg.append(dot);}
    $(container).replaceChildren(svg);
  }
  const powers=(min,max)=>{const a=[];for(let e=Math.ceil(Math.log10(min));e<=Math.floor(Math.log10(max));e++)a.push(10**e);return a;};
  function renderRoofline(r){
    const c=r.config,peak=c.compute*c.gpus,bw=c.bandwidth*c.gpus/1000,knee=peak/bw;
    const xMin=10**Math.floor(Math.log10(Math.min(r.start.intensity,knee)/3)),xMax=10**Math.ceil(Math.log10(Math.max(r.start.intensity,knee)*8));
    const all=[];for(let i=0;i<=100;i++){const x=xMin*(xMax/xMin)**(i/100);all.push({x,ideal:Math.min(peak,bw*x),effective:Math.min(peak*c.computeEfficiency/100,bw*c.bwEfficiency/100*x)});}
    const points=[];if(validResult(r))points.push({x:r.start.intensity,y:r.start.tflops,class:'point-mark',label:'Estimation : '+nf(r.start.tflops,2)+' TFLOP/s'});
    if(r.observed)points.push({x:r.start.intensity,y:r.observed.tflops,class:'observed-mark',label:'Mesure : '+nf(r.observed.tflops,2)+' TFLOP/s'});
    const yMin=10**Math.floor(Math.log10(Math.min(bw*xMin*c.bwEfficiency/100,r.start.tflops,r.observed?.tflops||Infinity)/2));
    const yMax=10**Math.ceil(Math.log10(Math.max(peak,r.observed?.tflops||0)*1.15));
    plot('roofline',{title:'Roofline de la configuration',description:'Axes logarithmiques. Intensité du décodage : '+nf(r.start.intensity,2)+' FLOP par octet. '+(r.start.bound==='memory'?'Limite mémoire.':'Limite calcul.'),
      series:[{class:'ideal-line',data:all.map(p=>({x:p.x,y:p.ideal}))},{class:'estimate-line',data:all.map(p=>({x:p.x,y:p.effective}))}],xMin,xMax,yMin,yMax,
      xLabel:'Intensité arithmétique (FLOP / octet)',yLabel:'Performance (TFLOP/s)',logX:true,logY:true,xTicks:powers(xMin,xMax),yTicks:powers(yMin,yMax),points,wide:true});
  }
  function ticks(max,steps=4){const exp=10**Math.floor(Math.log10(Math.max(max/steps,0.00001)));const n=max/steps/exp;const unit=(n<=1?1:n<=2?2:n<=5?5:10)*exp;const a=[];for(let i=0;i*unit<=max*1.001&&i<10;i++)a.push(i*unit);return a;}
  function renderCurves(r){
    const c=r.config,contexts=[0,1024,4096,8192,16384,32768,65536,131072,262144,524288,1048576];
    const maxContext=Math.min(1048576,Math.max(32768,Math.min(c.maxContext,Math.max(c.context*2,131072))));
    const xs=[...new Set([...contexts.filter(x=>x<=maxContext),c.context,maxContext])].sort((a,b)=>a-b);
    const contextData=xs.map(x=>{const p=E.estimate({...c,context:x,prefix:Math.min(x,c.prefix)});return{x,y:validResult(p)?p.start.tps:null};});
    const yMax=Math.max(1,...contextData.map(p=>p.y||0))*1.15;
    plot('context-chart',{title:'Débit selon le contexte',description:'Même batch. Les valeurs impossibles en mémoire ou hors contexte du modèle ne sont pas tracées.',series:[{class:'estimate-line',data:contextData}],xMin:0,xMax:Math.max(maxContext,c.context),yMin:0,yMax,xLabel:'Contexte (tokens)',yLabel:'Débit / utilisateur (tok/s)',xTicks:ticks(Math.max(maxContext,c.context)),yTicks:ticks(yMax),points:contextData.filter(p=>p.y!==null).map(p=>({...p,class:'point-mark',label:nf(p.x,0)+' tokens : '+nf(p.y)+' tok/s'}))});
    $('context-data').replaceChildren(table(['Contexte','tok/s / utilisateur'],contextData.map(p=>[nf(p.x,0),p.y===null?'Hors capacité':nf(p.y)])));
    const batches=[...new Set([1,2,4,8,16,32,64,128,256,c.batch])].sort((a,b)=>a-b);
    const data=batches.map(x=>{const p=E.estimate({...c,batch:x});return{x,total:validResult(p)?p.start.totalTps:null,seq:validResult(p)?p.start.tps:null};});
    const maxY=Math.max(1,...data.map(p=>p.total||0))*1.15;
    plot('batch-chart',{title:'Débit total et individuel selon le batch',description:'Échelle logarithmique du batch. Le débit total augmente par mutualisation des poids, le débit individuel peut diminuer.',series:[{class:'estimate-line',data:data.map(p=>({x:p.x,y:p.total}))},{class:'secondary-line',data:data.map(p=>({x:p.x,y:p.seq}))}],xMin:1,xMax:256,yMin:0,yMax:maxY,xLabel:'Séquences (batch, échelle log)',yLabel:'Débit (tok/s)',logX:true,xTicks:[1,4,16,64,256],yTicks:ticks(maxY)});
    $('batch-data').replaceChildren(table(['Batch','tok/s total','tok/s / utilisateur'],data.map(p=>[p.x,p.total===null?'—':nf(p.total),p.seq===null?'Hors capacité':nf(p.seq)])));
  }
  function renderObserved(r){
    const box=$('observed-output');box.replaceChildren();const o=r.observed;if(!o){box.append(node('p','Ajoutez votre mesure dans les paramètres pour comparer.'));return;}
    if(!r.runnable){box.append(node('p','La mesure saisie ne peut pas être comparée à cette configuration non exécutable. Vérifiez la précision, le nombre de GPU, le contexte et la liaison.'));return;}
    box.append(node('strong',nf(o.efficiency,1)+' %'),node('span','du plafond idéal de cette configuration'),node('p',nf(o.predictionRatio,1)+' % de l’estimation · '+nf(o.latency,2)+' ms/token'),node('p','Bande passante apparente : '+nf(o.apparentBW,0)+' Go/s agrégés.'));
    if(r.approximate)box.append(node('p','Efficacité indicative : elle dépend du trafic approximatif de ce modèle.','hint'));
  }
  function renderAudit(r){
    const s=r.start,c=r.config;
    const rows=[['Poids résidents, tous GPU',nf(r.memory.weights/E.GB,3)+' Go'],['Poids lus / étape (union des experts)',nf(s.weightBytes/E.GB,3)+' Go'],['KV lu / étape, réplication incluse',nf(s.kvRead/E.GB,3)+' Go'],['KV écrit / étape',nf(s.kvWrite/1e6,3)+' Mo'],['Trafic total modélisé / étape',nf(s.bytes/E.GB,3)+' Go'],['Calcul / étape',nf(s.flops/1e9,3)+' GFLOP'],['Intensité arithmétique',nf(s.intensity,3)+' FLOP/octet'],['Temps mémoire effectif',nf(s.memoryTime*1000,3)+' ms'],['Temps calcul effectif',nf(s.computeTime*1000,3)+' ms'],['Communications TP / étape',nf(s.comm*1000,3)+' ms'],['Surcoût séquentiel / étape',nf(s.overhead*1000,3)+' ms'],['Minimum roofline, sans surcoûts',nf(r.ideal.seconds*1000,3)+' ms'],['Préfill estimé ('+nf(c.context-c.prefix,0)+' tokens non cachés)',nf(r.prompt.seconds,3)+' s'],['Raisonnement caché estimé',nf(r.hidden,3)+' s'],['TPOT au dernier token visible',nf(r.final.seconds*1000,3)+' ms'],['Débit visible moyen sur la réponse',nf(r.averageTps,2)+' tok/s / utilisateur']];
    rows.push(['Transferts inter-GPU / étape',nf(r.link.transfer*1000,3)+' ms'],['Latences des collectifs / étape',nf(r.link.latency*1000,3)+' ms'],['Étapes de communication / décodage',nf(r.link.steps,0)],['Volume critique inter-GPU / étape',nf(r.link.criticalBytes/1e6,3)+' Mo']);
    $('calculation-details').replaceChildren(table(['Quantité','Valeur analytique'],rows));
  }
  function renderGPUs(r){
    const entries=Object.entries(E.GPUS),rows=entries.map(([id,p])=>{const e=E.estimate(withGPU(r.config,id));const choose=node('button',p.name,'text-button');choose.addEventListener('click',()=>setConfig(withGPU(readFallback(),id)));return[choose,nf(p.bandwidth,0)+' Go/s',validResult(e)?nf(e.start.tps)+' tok/s':!e.link.valid?'Liaison incompatible':'Hors capacité',validResult(e)?nf(e.start.seconds*1000,2)+' ms':'—'];});
    $('gpu-comparison').replaceChildren(table(['GPU','Bande passante','Par utilisateur','TPOT'],rows,entries.findIndex(([id])=>id===r.config.gpu)));
  }
  function renderInterconnect(r){
    const c=r.config,info=$('link-info');info.replaceChildren(node('p',r.link.note,'hint'));
    if(r.link.source){const a=node('a','Source du plafond matériel');a.href=r.link.source;a.target='_blank';a.rel='noopener noreferrer';info.append(a);}
    info.append(node('p',c.gpus===1?'1 GPU : ces paramètres de liaison n’affectent pas le résultat.':'Latences et efficacités des préréglages illustratives, à remplacer par vos mesures.','hint'));
    $('link-name').textContent=c.gpus===1?'1 GPU · pas de communication':r.link.name;
    $('link-bandwidth').textContent=nf(r.link.effectiveBW,2)+' Go/s / sens';
    $('link-cost').textContent=nf(r.start.comm*1000,3)+' ms / étape';
    $('link-share').textContent=nf(100*r.start.comm/r.start.seconds,1)+' % du temps';
    const one=E.estimate({...c,gpus:1});
    $('link-gain').textContent=c.gpus===1?'Référence : 1 GPU':!validResult(r)?'Configuration actuelle non réalisable':validResult(one)?'Gain vs 1 GPU : ×'+nf(r.start.tps/one.start.tps,2):'Référence 1 GPU hors capacité ou contexte';
    renderTopology(c);
    const counts=[...new Set([1,2,4,8,16,c.gpus])].sort((a,b)=>a-b);
    const scaling=counts.map(x=>{const v=E.estimate({...c,gpus:x});return{x,y:validResult(v)?v.start.tps:null,comm:v.start.comm*1000,valid:validResult(v),linkValid:v.link.valid};});
    const yMax=Math.max(1,...scaling.map(p=>p.y||0))*1.15;
    plot('scaling-chart',{title:'Débit par utilisateur selon le nombre de GPU et la liaison',description:'Même modèle et même batch. Configurations incompatibles ou hors mémoire omises.',series:[{class:'estimate-line',data:scaling}],
      xMin:1,xMax:16,yMin:0,yMax,logX:true,xTicks:[1,2,4,8,16],yTicks:ticks(yMax),xLabel:'GPU en tensor parallel',yLabel:'Débit / utilisateur (tok/s)',wide:true,
      points:scaling.filter(p=>p.valid).map(p=>({...p,class:'point-mark',label:p.x+' GPU : '+nf(p.y)+' tok/s, communications '+nf(p.comm,3)+' ms'}))});
    $('scaling-data').replaceChildren(table(['GPU','Par utilisateur','Communications / étape'],scaling.map(p=>[p.x,p.valid?nf(p.y)+' tok/s':!p.linkValid?'Liaison incompatible':'Hors capacité',p.valid?nf(p.comm,3)+' ms':'—']),counts.indexOf(c.gpus)));
    const profiles=Object.entries(E.LINKS);
    const rows=profiles.map(([id,p])=>{const v=E.estimate({...c,...p,link:id}),b=node('button',p.name,'text-button');b.addEventListener('click',()=>setConfig({...readFallback(),...p,link:id}));
      return[b,nf(v.link.effectiveBW,2)+' Go/s',validResult(v)?nf(v.start.comm*1000,3)+' ms':'—',validResult(v)?nf(v.start.tps)+' tok/s':!v.link.valid?'Incompatible':'Hors capacité'];});
    $('link-comparison').replaceChildren(table(['Liaison','Après η / partage, par sens','Communications / étape','Par utilisateur'],rows,profiles.findIndex(([id])=>id===c.link)));
  }
  function renderTopology(c){
    const width=700,height=300,cx=350,cy=152,svg=svgEl('svg',{viewBox:`0 0 ${width} ${height}`,role:'img','aria-labelledby':'topology-title topology-desc'});
    svg.append(svgEl('title',{id:'topology-title'},E.TOPOLOGIES[c.topology]),svgEl('desc',{id:'topology-desc'},'Schéma logique illustratif de '+c.gpus+' GPU. Ce dessin ne relève pas le câblage réel.'));
    const positions=Array.from({length:c.gpus},(_,i)=>c.gpus===1?{x:cx,y:cy}:{x:cx+270*Math.cos(-Math.PI/2+2*Math.PI*i/c.gpus),y:cy+115*Math.sin(-Math.PI/2+2*Math.PI*i/c.gpus)});
    const edge=(a,b)=>svg.append(svgEl('line',{x1:a.x,y1:a.y,x2:b.x,y2:b.y,class:'topology-edge'}));
    if(c.gpus>1){
      if(c.topology!=='direct')for(const p of positions)edge(p,{x:cx,y:cy});
      else if(c.algorithm==='tree')for(let i=1;i<positions.length;i++)edge(positions[i],positions[Math.floor((i-1)/2)]);
      else positions.forEach((p,i)=>{if(c.gpus!==2||i===0)edge(p,positions[(i+1)%c.gpus]);});
    }
    if(c.gpus>1&&c.topology!=='direct'){
      svg.append(svgEl('rect',{x:cx-70,y:cy-20,width:140,height:40,rx:8,class:'topology-hub'}),svgEl('text',{x:cx,y:cy+5,'text-anchor':'middle',class:'topology-label'},c.topology==='host'?'RAM CPU':c.topology==='fabric'?'Fabric / NVSwitch':'Switch PCIe / RC'));
    }
    positions.forEach((p,i)=>svg.append(svgEl('rect',{x:p.x-26,y:p.y-14,width:52,height:28,rx:6,class:'topology-node'}),svgEl('text',{x:p.x,y:p.y+5,'text-anchor':'middle',class:'topology-label'},'GPU '+i)));
    $('topology-diagram').replaceChildren(svg);
  }
  // Prewritten text, split into illustrative 4-character pieces. Not a model tokenizer.
  const pieces=[];
  function makePieces(){pieces.length=0;const sample=window.KChatSimLocale?.sample()||'Un modèle local transforme votre matériel en un atelier d’idées. La bande passante nourrit le calcul, le contexte conserve le fil de la conversation, et chaque token ajoute une petite pièce à la réponse.';for(const part of sample.match(/\s+|\S+/gu)){const chars=Array.from(part);for(let i=0;i<chars.length;i+=4)pieces.push(chars.slice(i,i+4).join(''));}}
  makePieces();
  const demo={running:false,started:false,elapsed:0,last:0,frame:0,delay:500,rates:[],cards:[]};
  function prepareDemos(){
    const valid=result&&validResult(result);
    demo.rates=[2,50,200,valid?(measuredReference?measuredReference.decodeTps:result.start.tps):0];demo.cards=[];
    $('demo-panels').replaceChildren();
    demo.rates.forEach((rate,i)=>{
      const card=node('article',undefined,'demo-card'+(i===3?' highlight':'')),h=node('h3',rate?nf(rate):'—');h.append(node('small',' tok/s'));
      const output=node('p',window.KChatSimLocale.t('Le texte apparaîtra ici…'),'demo-text demo-placeholder'),count=node('span','0 / '+pieces.length+' jetons'),time=node('span',nf(0,1)+' s'),progress=node('progress');progress.max=pieces.length;progress.value=0;progress.setAttribute('aria-label','Progression à '+nf(rate)+' jetons par seconde');
      const status=node('div',undefined,'demo-progress');status.append(count,time);card.append(h,node('p',i===3?(valid?(measuredReference?'Référence moteur mesurée · contexte '+nf(measuredReference.targetContext,0)+' tokens':'Votre calcul simplifié · par utilisateur'):'Simulation indisponible · configuration non exécutable'):i===0?'Prendre le temps':i===1?'Réponse fluide':'Génération rapide','demo-label'),output,status,progress);$('demo-panels').append(card);demo.cards.push({output,count,time,progress,shown:-1});
      if(!rate)output.textContent=window.KChatSimLocale.t('Impossible dans cette configuration');
    });
  }
  function drawDemo(){
    let done=true;
    demo.cards.forEach((card,i)=>{
      const rate=demo.rates[i];if(!rate)return;
      const count=E.demoCount(demo.elapsed,rate,demo.delay,pieces.length);if(count<pieces.length)done=false;
      if(card.shown!==count){card.output.textContent=count?pieces.slice(0,count).join(''):window.KChatSimLocale.t('En attente du premier jeton…');card.output.classList.toggle('demo-placeholder',!count);card.count.textContent=count+' / '+pieces.length+' jetons';card.progress.value=count;card.output.scrollTop=card.output.scrollHeight;card.shown=count;}
      const end=demo.delay+(pieces.length-1)*1000/rate;card.time.textContent=nf(Math.min(demo.elapsed,end)/1000,1)+' s';
    });
    return done;
  }
  function tick(now){if(!demo.running)return;demo.elapsed+=now-demo.last;demo.last=now;if(drawDemo()){demo.running=false;$('demo-play').textContent='Relancer la comparaison';$('demo-status').textContent='Comparaison terminée';return;}demo.frame=requestAnimationFrame(tick);}
  function pauseDemo(message='Comparaison en pause'){demo.running=false;cancelAnimationFrame(demo.frame);$('demo-play').textContent='Reprendre';$('demo-status').textContent=message;}
  function resetDemo(){cancelAnimationFrame(demo.frame);demo.running=false;demo.started=false;demo.elapsed=0;prepareDemos();$('demo-play').textContent='Lancer la comparaison';$('demo-status').textContent='Prêt à démarrer';}
  $('demo-play').addEventListener('click',()=>{
    if(demo.running){pauseDemo();return;}
    if(demo.started && drawDemo())resetDemo();
    if(!demo.started){prepareDemos();const delay=Number($('demo-delay').value);if(!Number.isFinite(delay)||delay<0||delay>30000){$('demo-status').textContent='Attente : 0 à 30 000 ms.';return;}demo.delay=delay;demo.started=true;}
    demo.running=true;demo.last=performance.now();$('demo-play').textContent='Mettre en pause';$('demo-status').textContent='Comparaison en cours';demo.frame=requestAnimationFrame(tick);
  });
  $('demo-reset').addEventListener('click',resetDemo);
  document.addEventListener('visibilitychange',()=>{if(document.hidden&&demo.running)pauseDemo('Pause : onglet masqué');});
  document.addEventListener('kchat-simulator-language',()=>{refreshModels();makePieces();resetDemo();update();});
  current=loadConfig();fill(current);update();
})();
