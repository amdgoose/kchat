(function(){
  'use strict';
  const rows=window.KChatSimLexicon||[],maps={en:new Map(),es:new Map(),de:new Map()},valid=['fr','en','es','de'];
  const escape=s=>s.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
  for(const row of rows)for(const [i,lang]of ['en','es','de'].entries())maps[lang].set(row[0],row[i+1]);
  const patterns={};
  for(const lang of ['en','es','de'])patterns[lang]=[...maps[lang]].filter(([key])=>key.includes('{')).map(([key,value])=>{
    const keys=[];let source='',last=0;for(const m of key.matchAll(/\{(\w+)\}/g)){source+=escape(key.slice(last,m.index))+'(.+?)';keys.push(m[1]);last=m.index+m[0].length;}source+=escape(key.slice(last));
    return {rx:new RegExp('^'+source+'$','u'),keys,value};
  });
  const fragments={};
  for(const lang of ['en','es','de']){
    const keys=[...maps[lang].keys()].filter(k=>!k.includes('{')&&k.length>=3).sort((a,b)=>b.length-a.length);
    fragments[lang]=new RegExp('(?<![\\p{L}\\p{N}_])(?:'+keys.map(escape).join('|')+')(?![\\p{L}\\p{N}_])','gu');
  }
  let lang='fr';try{const saved=localStorage.getItem('kchat-language');if(valid.includes(saved))lang=saved;}catch{}
  const memo=new WeakMap(),attrs=new WeakMap();
  function t(text){
    if(lang==='fr'||!text)return text;
    const exact=maps[lang].get(text);if(exact)return exact;
    for(const p of patterns[lang]){const m=p.rx.exec(text);if(m){const values=Object.fromEntries(p.keys.map((k,i)=>[k,m[i+1]]));return p.value.replace(/\{(\w+)\}/g,(_,k)=>t(values[k]||''));}}
    return text.replace(fragments[lang],key=>maps[lang].get(key));
  }
  function textNode(n){
    if(['SCRIPT','STYLE','OPTION'].includes(n.parentElement?.tagName)&&n.parentElement?.closest('#sim-language')||n.parentElement?.closest('script,style,.demo-text'))return;
    let m=memo.get(n);if(!m||n.textContent!==m.last)m={source:n.textContent,last:n.textContent};
    const raw=m.source.trim(),translation=t(raw),value=m.source.replace(raw,translation);m.last=value;memo.set(n,m);
    if(n.textContent!==value)n.textContent=value;
  }
  function attributes(el){
    if(!el.getAttribute)return;
    let m=attrs.get(el)||{};
    for(const key of ['title','placeholder','aria-label','label']){
      const raw=el.getAttribute(key);if(!raw)continue;
      if(!m[key]||raw!==m[key].last)m[key]={source:raw,last:raw};
      const value=t(m[key].source);m[key].last=value;if(raw!==value)el.setAttribute(key,value);
    }
    attrs.set(el,m);
  }
  function apply(root=document.body){
    if(root.nodeType===3){textNode(root);return;}
    const walk=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);let n;while((n=walk.nextNode()))textNode(n);
    attributes(root);for(const el of root.querySelectorAll?.('[title],[placeholder],[aria-label],[label]')||[])attributes(el);
  }
  function set(value,persist=true){
    if(!valid.includes(value))return;lang=value;
    if(persist)try{localStorage.setItem('kchat-language',value);}catch{}
    document.documentElement.lang=value;document.title=t('Simulateur de performance LLM · KChat');
    const picker=document.getElementById('sim-language');if(picker)picker.value=value;
    document.dispatchEvent(new CustomEvent('kchat-simulator-language',{detail:{language:value}}));apply();
  }
  const samples={
    fr:'Un modèle local transforme votre matériel en un atelier d’idées. La bande passante nourrit le calcul, le contexte conserve le fil de la conversation, et chaque token ajoute une petite pièce à la réponse.\n\nÀ faible vitesse, on attend les mots. À cinquante tokens par seconde, la réponse prend forme pendant la lecture. À deux cents, un paragraphe est déjà là avant que l’on ait fini sa première phrase.\n\nLe bon choix dépend aussi du délai avant le premier mot, du nombre d’utilisateurs et de la qualité attendue. Mesurer ces trois dimensions aide à choisir un système agréable au quotidien.',
    en:'A local model turns your hardware into a workshop for ideas. Memory bandwidth feeds computation, context keeps track of the conversation, and every token adds another small piece to the answer.\n\nAt low speed, you wait for the words. At fifty tokens per second, the answer takes shape as you read. At two hundred, a paragraph is ready before you have finished its first sentence.\n\nThe right choice also depends on the delay before the first word, the number of users, and the quality you need. Measuring these dimensions helps you choose a system that feels good to use every day.',
    es:'Un modelo local convierte tu equipo en un taller de ideas. El ancho de banda alimenta el cálculo, el contexto mantiene el hilo de la conversación y cada token añade una pequeña pieza a la respuesta.\n\nA baja velocidad, esperas las palabras. A cincuenta tokens por segundo, la respuesta toma forma mientras lees. A doscientos, un párrafo ya está listo antes de que termines su primera frase.\n\nLa elección también depende del tiempo hasta la primera palabra, del número de usuarios y de la calidad que necesitas. Medir estas dimensiones ayuda a elegir un sistema cómodo para el uso diario.',
    de:'Ein lokales Modell macht deine Hardware zur Ideenwerkstatt. Die Speicherbandbreite versorgt die Berechnungen, der Kontext hält den Gesprächsfaden fest und jedes Token fügt der Antwort ein kleines Stück hinzu.\n\nBei niedriger Geschwindigkeit wartest du auf die Wörter. Bei fünfzig Tokens pro Sekunde entsteht die Antwort beim Lesen. Bei zweihundert ist ein Absatz bereits fertig, bevor du seinen ersten Satz zu Ende gelesen hast.\n\nDie passende Wahl hängt auch von der Wartezeit bis zum ersten Wort, der Nutzerzahl und der gewünschten Qualität ab. Diese Größen zu messen hilft, ein System für den Alltag auszuwählen.'
  };
  window.KChatSimLocale={t,set,apply,sample:()=>samples[lang],get lang(){return lang},get locale(){return {fr:'fr-FR',en:'en-GB',es:'es-ES',de:'de-DE'}[lang]}};
  document.addEventListener('DOMContentLoaded',()=>{
    set(lang,false);document.getElementById('sim-language')?.addEventListener('change',e=>set(e.target.value));
    new MutationObserver(records=>{for(const r of records){if(r.type==='characterData')textNode(r.target);else if(r.type==='attributes')attributes(r.target);else for(const n of r.addedNodes)if(n.nodeType===1||n.nodeType===3)apply(n);}}).observe(document.body,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['title','placeholder','aria-label','label']});
  });
  window.addEventListener('storage',e=>{if(e.key==='kchat-language'&&valid.includes(e.newValue)&&e.newValue!==lang)set(e.newValue,false);});
})();
