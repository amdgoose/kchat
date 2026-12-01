/* UI scenario transitions. Physical compatibility checks remain in engine V6. */
(function(root){
  'use strict';
  const E=typeof module==='object'&&module.exports?require('./simulator-engine-v6.js'):root.KChatSimulator;
  function linkCompatible(c,id=c.link){
    const p=E.LINKS[id];
    if(c.gpus===1||!p)return true;
    return (!p.maxGPUs||c.gpus<=p.maxGPUs)&&(!p.allowedGPUs||c.gpu==='custom'||p.allowedGPUs.includes(c.gpu));
  }
  function reconcile(c){
    if(linkCompatible(c))return {config:{...c},adjustments:[]};
    // Conservative common baseline, never assume an undocumented high-speed
    // fabric. All communication assumptions stay visible/editable in the form.
    const link='pcie4x16';
    return {config:{...c,...E.LINKS[link],link},adjustments:[{type:'link',from:c.link,to:link}]};
  }
  function selectGPU(c,id){
    const p=E.GPUS[id];if(!p)throw new Error('Unknown GPU preset');
    const previous=E.GPUS[c.gpu],adjustments=[];
    let next={...c,...p,reserve:p.reserve??(previous?.reserve===c.reserve?E.DEFAULTS.reserve:c.reserve),gpu:id};
    if(p.maxGPUs&&next.gpus>p.maxGPUs){adjustments.push({type:'gpu-count',from:next.gpus,to:p.maxGPUs});next.gpus=p.maxGPUs;}
    const fixed=reconcile(next);
    return {config:fixed.config,adjustments:[...adjustments,...fixed.adjustments]};
  }
  const api={linkCompatible,reconcile,selectGPU};
  if(typeof module==='object'&&module.exports)module.exports=api;else root.KChatSimConfig=api;
})(globalThis);
