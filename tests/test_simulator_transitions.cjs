'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const E=require('../static/simulator-engine-v6.js'),C=require('../static/simulator-config-v9.js');
const base=(extra={})=>E.normalize({...E.DEFAULTS,...E.MODELS.llama8bf16,...E.GPUS.mi210,...E.LINKS.xgmi_mi210,model:'llama8bf16',gpu:'mi210',gpus:2,link:'xgmi_mi210',observed:80,...extra},true);
test('MI210 to MI355X reproduces and fixes the screenshot without disabling compatibility checks',()=>{
  const old=base({gpu:'mi355x',...E.GPUS.mi355x});assert.equal(E.estimate(old).link.valid,false);
  const fixed=C.selectGPU(base(),'mi355x');assert.equal(fixed.config.link,'pcie4x16');assert.equal(fixed.adjustments[0].from,'xgmi_mi210');assert.equal(E.estimate(fixed.config).runnable,true);
  for(const field of ['model','params','context','output','observed','batch','gpus','bits'])assert.equal(fixed.config[field],base()[field],field);
  assert.equal(fixed.config.communicationBW,E.LINKS.pcie4x16.communicationBW);assert.equal(fixed.config.topology,'switch');
});
test('saved incompatible named-link configurations are repaired without modifying the input',()=>{
  const saved=base({gpu:'mi355x',...E.GPUS.mi355x});const snapshot=JSON.stringify(saved),result=C.reconcile(saved);
  assert.equal(JSON.stringify(saved),snapshot);assert.equal(result.adjustments.length,1);assert.equal(E.estimate(result.config).runnable,true);
});
test('all supported discrete GPU pairs get a compatible baseline on GPU selection',()=>{
  for(const from of Object.keys(E.GPUS))for(const gpu of Object.keys(E.GPUS)){
    const start=C.selectGPU(base(),from).config,result=C.selectGPU(start,gpu),c=E.normalize(result.config,true);assert.ok(E.interconnect(c).valid,from+' → '+gpu);assert.ok(E.estimate(c).runnable,from+' → '+gpu);
  }
});
test('compatible named links and expert custom links are preserved',()=>{
  const c=base({...E.LINKS.pcie5x16,link:'pcie5x16',gpu:'mi300x',...E.GPUS.mi300x,linkEfficiency:63,communicationLatency:7});
  const a=C.selectGPU(c,'mi325x');assert.equal(a.config.link,'pcie5x16');assert.equal(a.config.linkEfficiency,63);assert.equal(a.config.communicationLatency,7);assert.equal(a.adjustments.length,0);
  const custom=base({link:'custom',communicationBW:37,communicationLatency:11,topology:'host'}),b=C.selectGPU(custom,'mi355x');assert.equal(b.config.link,'custom');assert.equal(b.config.communicationBW,37);assert.equal(b.config.communicationLatency,11);assert.equal(b.config.topology,'host');
});
test('bridge size limits repair on GPU-count change; single GPU has no irrelevant link restriction',()=>{
  const c=base({...E.LINKS.nvlink_bridge,link:'nvlink_bridge',gpu:'a6000',...E.GPUS.a6000,gpus:4});assert.equal(C.reconcile(c).config.link,'pcie4x16');
  const one=base({...E.GPUS.mi355x,gpu:'mi355x',gpus:1});assert.equal(C.reconcile(one).adjustments.length,0);assert.equal(E.interconnect(one).valid,true);
});
test('APU selection explains the one-GPU limit; manual invalid APU clusters remain blocked',()=>{
  const a=C.selectGPU(base(),'strix_halo');assert.equal(a.config.gpus,1);assert.ok(a.adjustments.some(x=>x.type==='gpu-count'));
  const invalid=C.reconcile({...a.config,gpus:2});assert.equal(invalid.config.gpus,2);assert.equal(E.estimate(E.normalize(invalid.config,true)).runnable,false);
});
test('link repair never masks memory, context or tensor-partition constraints',()=>{
  for(const change of [{memory:1},{context:131072,output:1},{gpus:3}]){
    const c=base({gpu:'mi355x',...E.GPUS.mi355x,...change});const a=E.estimate(E.normalize(C.reconcile(c).config,true));assert.equal(a.runnable,false,JSON.stringify(change));
  }
});
