'use strict';
let accountUsageValue=null,accountUsageTimer=null,accountUsageEpoch=0,accountUsageController=null;
const usageCopy={
 fr:['Tokens cumulés','Équivalent cloud','Entrée','Sortie','Estimation au tarif standard, hors remises de cache ou de lots. Les coûts de génération d’images, de vidéos et d’audio ne sont pas inclus.','Historique disponible repris ; le cumul est ensuite conservé même si une conversation est supprimée.','Référence','Relevé temporairement indisponible'],
 en:['Total tokens','Cloud equivalent','Input','Output','Estimate at standard rates, excluding cache or batch discounts. Image, video and audio generation costs are not included.','Available history included; totals are then retained even when a conversation is deleted.','Reference','Usage temporarily unavailable'],
 es:['Tokens acumulados','Equivalente en la nube','Entrada','Salida','Estimación con tarifa estándar, sin descuentos de caché o lotes. No incluye la generación de imágenes, vídeo o audio.','Se incluye el historial disponible; después el total se conserva aunque se elimine una conversación.','Referencia','Consumo temporalmente no disponible'],
 de:['Token insgesamt','Cloud-Gegenwert','Eingabe','Ausgabe','Schätzung zum Standardtarif, ohne Cache- oder Batchrabatte. Bild-, Video- und Audioerzeugung sind nicht enthalten.','Verfügbarer Verlauf wird berücksichtigt; danach bleibt der Gesamtverbrauch auch nach dem Löschen einer Unterhaltung erhalten.','Referenz','Verbrauch vorübergehend nicht verfügbar']
};
function renderAccountUsage(value){
 const lang=typeof I18N!=='undefined'?I18N.lang:'fr',locale=typeof I18N!=='undefined'?I18N.locale:'fr-FR',copy=usageCopy[lang]||usageCopy.fr;
 const number=n=>Number.isSafeInteger(n)&&n>=0?n.toLocaleString(locale):'—';
 const money=(n,rate=false)=>Number.isFinite(n)&&n>=0?new Intl.NumberFormat(locale,{style:'currency',currency:'USD',minimumFractionDigits:2,maximumFractionDigits:rate?6:n<1?4:2}).format(n):'—';
 document.getElementById('account-usage-title').textContent=copy[0];
 document.getElementById('account-total-tokens').textContent=number(value?.total_tokens);
 document.getElementById('account-cloud-title').textContent=copy[1];
 document.getElementById('account-cloud-cost').textContent='≈ '+money(value?.cloud_equivalent_usd);
 document.getElementById('account-input-label').textContent=copy[2];document.getElementById('account-output-label').textContent=copy[3];
 document.getElementById('account-input-tokens').textContent=number(value?.input_tokens);document.getElementById('account-output-tokens').textContent=number(value?.output_tokens);
 document.getElementById('account-usage-note').textContent=copy[4];document.getElementById('account-usage-coverage').textContent=copy[5];
 const ref=value?.reference;
 document.getElementById('account-usage-reference').textContent=ref?copy[6]+' : '+ref.model+' · '+ref.provider+' · '+money(ref.input_per_million,true)+' / 1 M '+copy[2].toLowerCase()+' · '+money(ref.output_per_million,true)+' / 1 M '+copy[3].toLowerCase()+' · '+ref.checked:copy[6];
 const root=document.getElementById('account-usage');root.dataset.stale=String(!value?.available||!!value?.stale);root.title=value?.available&&!value.stale?'':copy[7];
}
async function refreshAccountUsage(){
 if(!me||document.hidden||accountUsageController)return;
 const epoch=accountUsageEpoch,owner=me.email;const controller=accountUsageController=new AbortController();
 try{
  const value=await api('/usage',undefined,{signal:controller.signal});
  if(epoch===accountUsageEpoch&&me?.email===owner){accountUsageValue=value;renderAccountUsage(value);}
 }catch(error){if(error.name!=='AbortError'&&epoch===accountUsageEpoch)renderAccountUsage(accountUsageValue?{...accountUsageValue,stale:true}:null);}
 finally{if(epoch===accountUsageEpoch)accountUsageController=null;}
}
function stopAccountUsage(){
 accountUsageEpoch++;clearInterval(accountUsageTimer);accountUsageTimer=null;accountUsageController?.abort();accountUsageController=null;accountUsageValue=null;
 const root=document.getElementById('account-usage');if(root){root.open=false;renderAccountUsage(null);}
}
function startAccountUsage(){stopAccountUsage();refreshAccountUsage();accountUsageTimer=setInterval(refreshAccountUsage,15000);}
document.addEventListener('DOMContentLoaded',()=>{if(me)startAccountUsage();else renderAccountUsage(null);});
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refreshAccountUsage();});
document.addEventListener('change',event=>{if(event.target.matches('.language-select'))renderAccountUsage(accountUsageValue);});
