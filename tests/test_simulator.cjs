'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const E=require('../static/simulator-engine-v6.js');
const near=(a,b,relative=1e-9)=>assert.ok(Math.abs(a-b)<=Math.max(1e-12,Math.abs(b)*relative),`${a} != ${b}`);
function cfg(extra={}){return {...E.DEFAULTS,context:0,output:1,thinking:0,prefix:0,
  attentionLayers:0,state:0,activationTraffic:0,computeExtra:0,overhead:0,bwEfficiency:100,computeEfficiency:100,
  prefillEfficiency:100,reserve:0,...extra};}
test('5 GB Q4 / 1600 GB/s gives 320 tok/s and 3.125 ms in the memory-only limit',()=>{
  const r=E.estimate(cfg());near(r.memory.weights,5e9);near(r.start.tps,320);near(r.start.seconds*1000,3.125);
});
test('70% bandwidth gives 224 tok/s; latency is reciprocal, not TTFT',()=>{
  const r=E.estimate(cfg({bwEfficiency:70,fixedLatency:500}));near(r.start.tps,224);near(r.ttft,0.5+1/224);
});
test('Llama GQA KV footprint is 128 KiB/token and 4 GiB for 32768 tokens',()=>{
  const c=cfg({attentionLayers:32});near(E.kvPerToken(c),131072);
  const r=E.estimate({...c,context:32767,output:1});near(r.memory.kv,4*E.GiB);
});
test('more context reduces individual speed and grows final memory',()=>{
  const a=E.estimate(cfg({attentionLayers:32,context:1024})),b=E.estimate(cfg({attentionLayers:32,context:32768}));
  assert.ok(b.start.tps<a.start.tps);assert.ok(b.memory.kv>a.memory.kv);
});
test('ideal dense batching shares weight reads, aggregate differs from sequence rate',()=>{
  const a=E.estimate(cfg()),b=E.estimate(cfg({batch:8}));near(b.start.tps,a.start.tps);near(b.start.totalTps,8*a.start.tps);
});
test('compute ceiling prevents arbitrary throughput increase from batching',()=>{
  const r=E.estimate(cfg({compute:1,bandwidth:100000,batch:32}));near(r.start.totalTps,1e12/(2*8e9));assert.equal(r.start.bound,'compute');
});
test('MoE resident total stays 70 GB while expected weight union grows with batch',()=>{
  const c=cfg({...E.MODELS.qwen35,model:'qwen35',gpu:'mi210',gpus:2});
  const a=E.estimate(c),b=E.estimate({...c,batch:16});near(a.memory.weights,70e9);near(a.start.weightBytes,6.0625e9);
  assert.ok(b.start.weightBytes>a.start.weightBytes);assert.ok(b.start.weightBytes<=b.memory.weights);
});
test('the Qwen hybrid uses 10 global layers, not 40, for context-dependent KV',()=>{
  const c=cfg({...E.MODELS.qwen35});near(E.kvPerToken(c),20480);near(E.kvPerToken({...c,attentionLayers:40}),81920);
});
test('capacity failure includes output KV, runtime reserve and GiB conversion',()=>{
  const r=E.estimate(cfg({params:8,bits:16,weightOverhead:0,memory:16,attentionLayers:32,context:8192,output:4096,reserve:2}));
  assert.equal(r.feasible,false);assert.ok(r.memory.perGPU>16*E.GiB);assert.ok(r.warnings.some(w=>w.includes('Mémoire insuffisante')));
});
test('KV heads replicate rather than magically partition beyond their head count',()=>{
  const c=cfg({kvHeads:1,attentionLayers:32,context:1024,gpus:4,collectives:0});const r=E.estimate(c);
  near(r.start.kvRead,E.kvPerToken(c)*1024*4);near(r.memory.perGPU,r.memory.weights/4+r.memory.kv);
});
test('ring communication and fixed overhead increase TP latency',()=>{
  const c=cfg({gpus:2,collectives:2,overhead:1});const r=E.estimate(c);
  assert.ok(r.start.comm>0);assert.ok(r.start.seconds>r.ideal.seconds+.001);
});
test('causal attention pairs and sliding-window saturation are exact',()=>{
  near(E.positions(0,4,0),10);near(E.positions(3,4,0),22);near(E.positions(3,4,5),19);near(E.positions(10,4,5),20);
  const a=E.estimate(cfg({attentionLayers:32,context:8192,window:4096})),b=E.estimate(cfg({attentionLayers:32,context:32768,window:4096}));
  near(a.start.tps,b.start.tps);near(a.memory.kv,b.memory.kv);
});
test('fully reused prefix removes prefill but still has decode KV reads',()=>{
  const c=cfg({context:4096,prefix:4096,attentionLayers:32}),r=E.estimate(c);
  near(r.prompt.seconds,0);assert.ok(r.start.kvRead>0);
});
test('hidden thinking increases first visible latency; longer generation slows with KV growth',()=>{
  const c=cfg({context:1024,attentionLayers:32,output:256});const a=E.estimate(c),b=E.estimate({...c,thinking:128});
  assert.ok(b.ttft>a.ttft);assert.ok(a.final.seconds>a.start.seconds);assert.ok(a.averageTps<a.start.tps);
  const flat=E.estimate(cfg({output:256,fixedLatency:500}));near(flat.e2e,.5+256/320);
});
test('observed performance yields uncapped efficiency and apparent BW',()=>{
  const r=E.estimate(cfg({observed:200}));near(r.observed.efficiency,62.5);near(r.observed.apparentBW,1000);
  const over=E.estimate(cfg({observed:400}));near(over.observed.efficiency,125);assert.ok(over.warnings.some(w=>w.includes('dépasse le plafond')));
});
test('real weight size overrides quantization storage estimate',()=>{
  near(E.estimate(cfg({actualWeights:6})).memory.weights,6e9);
});
test('invalid, fractional, non-finite and interdependent inputs are rejected',()=>{
  for(const bad of [{bandwidth:0},{gpus:1.5},{context:Infinity},{batch:NaN},{attentionLayers:99,layers:32},{prefix:5,context:4},{active:9,params:8},{selected:9,experts:8},{kvHeads:33,heads:32}])assert.throws(()=>E.estimate(cfg(bad)));
  assert.throws(()=>E.normalize([],true));assert.throws(()=>E.estimate(cfg({bits:'<script>'})));
  const n=E.normalize({...cfg(),unexpected:'<img>',__proto__:{injected:true}},true);assert.equal(n.unexpected,undefined);assert.equal(n.injected,undefined);
});
test('default and preset scenarios are finite, conservative with efficiency and bounded by ideal',()=>{
  for(const [model,p]of Object.entries(E.MODELS))for(const [gpu,g]of Object.entries(E.GPUS))for(const batch of [1,4,32]){
    const r=E.estimate({...E.DEFAULTS,...p,...g,model,gpu,gpus:2,batch});
    for(const v of [r.start.tps,r.ttft,r.e2e,r.memory.perGPU,r.start.intensity])assert.ok(Number.isFinite(v)&&v>0);
    assert.ok(r.start.tps<=r.ideal.tps);assert.ok(r.e2e>=r.ttft);
  }
});
test('timed demos use elapsed time, delay, exact first token and finite text length',()=>{
  assert.equal(E.demoCount(499,50,500,200),0);assert.equal(E.demoCount(500,50,500,200),1);
  assert.equal(E.demoCount(1500,50,500,200),51);assert.equal(E.demoCount(1500,2,500,200),3);
  assert.equal(E.demoCount(999999,200,500,200),200);
});
test('link presets use one-way ceilings, never bidirectional sums',()=>{
  near(E.LINKS.pcie3x16.communicationBW,15.753846153846154);
  near(E.LINKS.pcie4x16.communicationBW,31.50769230769231);
  near(E.LINKS.pcie5x16.communicationBW,63.01538461538462);
  near(E.LINKS.xgmi_mi210.communicationBW,50);near(E.LINKS.nvlink_bridge.communicationBW,56.25);
  near(E.LINKS.nvswitch_a100.communicationBW,300);near(E.LINKS.nvswitch_h100.communicationBW,450);
});
test('single-GPU predictions are independent of all interconnect presets and host staging',()=>{
  const one=E.estimate(cfg());
  for(const [link,p]of Object.entries(E.LINKS)){
    const r=E.estimate(cfg({...p,link,topology:'host',gpus:1}));
    near(r.start.seconds,one.start.seconds);near(r.link.seconds,0);assert.equal(r.link.valid,true);
  }
});
test('V1 configs migrate without changing the old ring cost or enabling a new efficiency assumption',()=>{
  const old=cfg({gpus:2});for(const key of ['link','topology','algorithm','linkEfficiency','linkHops','contention','communicationBits','hostBW','hostLatency'])delete old[key];
  const r=E.estimate(old);near(r.start.comm,0.00103448576);assert.equal(r.config.link,'custom');near(r.config.linkEfficiency,100);
});
test('link efficiency and contention reduce bandwidth without multiplying it by GPU count',()=>{
  const c=E.normalize(cfg({gpus:4,communicationBW:50,linkEfficiency:80,contention:2}),true),link=E.interconnect(c);
  near(link.effectiveBW,20);near(E.interconnect({...c,gpus:8}).effectiveBW,20);
});
test('faster links reduce transfer time but cannot remove propagation/launch latency',()=>{
  const c=E.normalize(cfg({gpus:4,batch:32}),true),a=E.communicationDetails(c,1),b=E.communicationDetails({...c,communicationBW:c.communicationBW*2},1);
  near(b.transfer,a.transfer/2);near(a.latency,b.latency);assert.ok(b.seconds<a.seconds);assert.ok(b.seconds>b.transfer);
});
test('switch hops change latency, not the pipelined bandwidth ceiling',()=>{
  const c=E.normalize(cfg({gpus:4}),true),a=E.communicationDetails(c,1),b=E.communicationDetails({...c,topology:'switch',linkHops:2},1);
  near(b.latency,a.latency*2);near(a.transfer,b.transfer);
});
test('the simple binary tree trades fewer rounds for more critical-path bytes',()=>{
  const c=E.normalize(cfg({gpus:8}),true),a=E.communicationDetails(c,1),b=E.communicationDetails({...c,algorithm:'tree'},1);
  assert.ok(b.steps<a.steps);assert.ok(b.criticalBytes>a.criticalBytes);assert.ok(b.seconds<a.seconds);
});
test('CPU staging adds two copies and shared RAM contention, not free P2P',()=>{
  const c=E.normalize(cfg({gpus:4,batch:32}),true),direct=E.communicationDetails(c,1),host=E.communicationDetails({...c,topology:'host'},1);
  assert.ok(host.transfer>2*direct.transfer);assert.ok(host.latency>direct.latency);
  assert.ok(E.communicationDetails({...c,topology:'host',hostBW:10},1).seconds>host.seconds);
});
test('A6000 bridges accept a supported pair, reject four-card full-speed assumptions and reject AMD',()=>{
  const pair=E.estimate(cfg({...E.GPUS.a6000,...E.LINKS.nvlink_bridge,link:'nvlink_bridge',gpu:'a6000',gpus:2}));
  assert.equal(pair.link.valid,true);
  assert.equal(E.estimate({...pair.config,gpus:4}).link.valid,false);
  assert.equal(E.estimate({...pair.config,gpu:'mi210'}).link.valid,false);
  const manual=E.estimate({...pair.config,gpu:'custom'});assert.equal(manual.link.valid,true);assert.ok(manual.warnings.some(w=>w.includes('non vérifiée')));
});
test('PCIe 5 ceiling is not silently applied to an MI210 with PCIe 4 interface',()=>{
  assert.equal(E.estimate(cfg({...E.LINKS.pcie5x16,link:'pcie5x16',gpus:2,gpu:'mi210'})).link.valid,false);
  assert.equal(E.estimate(cfg({...E.LINKS.pcie4x16,link:'pcie4x16',gpus:2,gpu:'mi210'})).link.valid,true);
  assert.equal(E.estimate(cfg({...E.LINKS.xgmi_mi210,link:'xgmi_mi210',gpus:8,gpu:'mi210'})).link.valid,false);
});
test('poor interconnect can make two GPUs slower than one',()=>{
  const one=E.estimate(cfg()),two=E.estimate(cfg({gpus:2,communicationBW:.1,linkEfficiency:1,communicationLatency:10000}));
  assert.ok(two.start.tps<one.start.tps);assert.ok(two.start.comm>two.start.memoryTime);
});
test('prefill chunks repeat collective latency without duplicating activation payload',()=>{
  const c=E.normalize(cfg({gpus:4,context:512,chunk:512}),true),a=E.communicationDetails(c,512,1),b=E.communicationDetails({...c,chunk:256},512,2);
  near(a.transfer,b.transfer);near(b.latency,a.latency*2);near(E.prefill(c).comm,a.seconds);near(E.prefill({...c,chunk:256}).comm,b.seconds);
});
test('JSON round-trip preserves link configuration and rejects unknown enums and unsafe values',()=>{
  const r=E.estimate(cfg({...E.LINKS.xgmi_mi210,link:'xgmi_mi210',gpus:4,algorithm:'tree',topology:'host',hostBW:40}));
  const again=E.estimate(JSON.parse(JSON.stringify(r.config)));near(again.start.seconds,r.start.seconds);assert.equal(again.config.topology,'host');
  for(const bad of [{link:'unknown'},{topology:'<script>'},{algorithm:'magic'},{linkEfficiency:0},{linkHops:1.5},{contention:0},{hostBW:0}])assert.throws(()=>E.estimate(cfg(bad)));
});
test('catalogue is source-pinned, sorted, covers 28 families and deduplicates tied Qwen embeddings',()=>{
  const C=require('../static/simulator-catalog-v6.js'),models=Object.values(C.models);
  assert.equal(models.length,168);assert.equal(Object.keys(E.MODELS).length,172);
  assert.equal(new Set(models.map(m=>m.family)).size,28);
  for(let i=0;i<models.length;i++){
    const m=models[i];assert.match(m.revision,/^[0-9a-f]{40}$/);assert.ok(m.source.includes('/'+m.revision+'/'));
    if(i)assert.ok(m.params>=models[i-1].params);
  }
  near(E.MODELS.hf_qwen_qwen3_0_6b.params,.59605);
  near(E.MODELS.hf_qwen_qwen3_1_7b.params,1.720575);
  for(const family of ['Mistral','Olala / OVH','DeepSeek','Qwen','GLM','Kimi','EXAONE','Sarvam'])assert.ok(models.some(m=>m.family===family),family);
});
test('specialized and auxiliary-prediction architectures project automatically with warnings',()=>{
  for(const model of ['hf_ovhaillm_olala_v1_0_mini_7a1b','hf_deepseek_ai_deepseek_v3']){
    const c={...E.DEFAULTS,...E.MODELS[model],model};
    for(const allowApproximation of [0,1]){
      const r=E.estimate({...c,allowApproximation});assert.equal(r.modelValid,true);assert.equal(r.approximate,true);
      assert.equal(r.config.allowApproximation,1);assert.ok(r.start.tps>0);
      assert.ok(r.warnings.some(w=>w.startsWith('Estimation approximative')));
    }
  }
});
test('mixed global/local caches saturate only the local layers',()=>{
  const c=cfg({layers:32,attentionLayers:8,localLayers:24,localWindow:1024});
  const width=2*c.kvHeads*c.headDim*c.kvBits/8;
  near(E.kvAtContext(c,512),width*32*512);
  near(E.kvAtContext(c,8192),width*(8*8192+24*1024));
  assert.throws(()=>E.normalize({...c,localLayers:25},true));
});
test('MLA latent KV replicates across TP and unequal value width changes attention FLOPs',()=>{
  const c=cfg({layers:32,attentionLayers:32,kvElements:576,kvReplicated:1,context:1024,gpus:4});
  near(E.kvAtContext(c,1024),576*2*32*1024);near(E.kvDivisor(c),1);
  const r=E.estimate(c);near(r.memory.perGPU,r.memory.weights/4+r.memory.kv);
  const a=E.step({...c,headDim:192,valueDim:128},1024),b=E.step({...c,headDim:192,valueDim:192},1024);
  near(b.flops-a.flops,2*c.heads*64*32*1024);
});
test('new GPU ceilings use dense compute, shared RAM reserves and one-way Blackwell links',()=>{
  assert.equal(Object.keys(E.GPUS).length,12);
  for(const [gpu,bw,compute,memory] of [['mi325x',6000,1307.4,256],['r9700',640,191,32],['strix_halo',256,60,128],['gorgon_halo',273,61,192],['b200',7700,2250,180],['b300',7700,2250,270]]){
    near(E.GPUS[gpu].bandwidth,bw);near(E.GPUS[gpu].compute,compute);near(E.GPUS[gpu].memory,memory);
  }
  near(E.GPUS.strix_halo.reserve,32);near(E.GPUS.gorgon_halo.reserve,48);
  for(const gpu of ['strix_halo','gorgon_halo'])assert.equal(E.estimate(cfg({...E.GPUS[gpu],gpu,gpus:2})).link.valid,false);
  near(E.LINKS.nvswitch_blackwell.communicationBW,900);
  assert.equal(E.estimate(cfg({...E.GPUS.b300,...E.LINKS.nvswitch_blackwell,gpu:'b300',link:'nvswitch_blackwell',gpus:2})).link.valid,true);
});
test('new fields preserve the V2 default estimate exactly',()=>{
  const V2=require('../qa/simulator-baselines/simulator-engine-v2.js');
  for(const model of ['llama8q4','llama8bf16','llama70q4','qwen35']){
    const c={...V2.DEFAULTS,...V2.MODELS[model],model,gpus:2};
    const before=V2.estimate(c),after=E.estimate(c);
    for(const key of ['ttft','e2e','averageTps'])near(after[key],before[key]);
    near(after.memory.perGPU,before.memory.perGPU);
  }
});
test('all four locales translate static and dynamic messages, with consistent dictionary rows',()=>{
  const rows=require('../static/simulator-locale-data-v9.js'),seen=new Map();
  assert.ok(rows.length>400);
  for(const row of rows){assert.equal(row.length,4);assert.ok(row.every(s=>s.trim()));if(seen.has(row[0]))assert.deepEqual(row,seen.get(row[0]));seen.set(row[0],row);}
  const fs=require('node:fs'),vm=require('node:vm');let chosen='en';
  const context={KChatSimLexicon:rows,localStorage:{getItem:()=>chosen,setItem:(k,v)=>{assert.equal(k,'kchat-language');chosen=v;}},
    document:{addEventListener(){},documentElement:{},getElementById(){},dispatchEvent(){},body:{nodeType:1},createTreeWalker:()=>({nextNode:()=>null})},
    NodeFilter:{SHOW_TEXT:4},CustomEvent:class{},addEventListener(){}};
  context.window=context;vm.createContext(context);vm.runInContext(fs.readFileSync(require.resolve('../static/simulator-locale-v3.js'),'utf8'),context);
  const L=context.KChatSimLocale;assert.equal(L.lang,'en');assert.equal(L.t('Votre configuration'),'Your configuration');
  for(const [lang,label]of [['en','Your configuration'],['es','Tu configuración'],['de','Deine Konfiguration'],['fr','Votre configuration']]){
    L.set(lang);assert.equal(L.t('Votre configuration'),label);assert.equal(chosen,lang);assert.ok(L.sample().length>400);
  }
});
test('Qwen 3.5 and 3.6 35B-A3B text profiles project without manual architecture opt-in',()=>{
  for(const model of ['hf_qwen_qwen3_5_35b_a3b','hf_qwen_qwen3_6_35b_a3b']){
    const m=E.MODELS[model],c={...E.DEFAULTS,...m,model,gpus:2};
    assert.equal(m.limited,false);assert.equal(m.profile,'qwen35-hybrid-text');
    const r=E.estimate(c);assert.equal(r.modelValid,true);assert.equal(r.feasible,true);assert.ok(r.start.tps>0);
    const oneQ4=E.estimate({...c,bits:4,gpus:1});assert.equal(oneQ4.modelValid,true);assert.equal(oneQ4.feasible,true);
    near(E.kvPerToken(c),20480);assert.equal(c.attentionLayers,10);
    // A single MI210 still cannot fit this full BF16 checkpoint plus runtime.
    assert.equal(E.estimate({...c,gpus:1}).feasible,false);
  }
});
test('Qwen fixed recurrent state includes FP32 matrices and BF16 convolution history',()=>{
  const m=E.MODELS.hf_qwen_qwen3_5_35b_a3b;
  const expected=30*(32*128*128*4+8192*4*2);near(m.state*E.GiB,expected);
  const a=E.estimate({...E.DEFAULTS,...m,model:'hf_qwen_qwen3_5_35b_a3b',gpus:2,context:4096});
  const b=E.estimate({...a.config,context:32768}),batch=E.estimate({...a.config,batch:4});
  near(a.memory.state,b.memory.state);near(batch.memory.state,a.memory.state*4);assert.ok(b.memory.kv>a.memory.kv);
});
test('saved Qwen catalogue defaults migrate without resetting GPU, precision or user overrides',()=>{
  const model='hf_qwen_qwen3_5_35b_a3b',m=E.MODELS[model];
  const old={...E.DEFAULTS,...m,...m.legacyDefaults,model,gpus:2,bits:4,context:16384},snapshot=JSON.stringify(old);
  const migrated=E.migrateSaved(old);near(migrated.state,m.state);near(migrated.active,m.active);near(migrated.shared,m.shared);
  assert.equal(migrated.gpus,2);assert.equal(migrated.bits,4);assert.equal(migrated.context,16384);assert.equal(JSON.stringify(old),snapshot);
  const edited={...old,state:1};assert.equal(E.migrateSaved(edited),edited);
  const customShape={...old,layers:41};assert.equal(E.migrateSaved(customShape),customShape);
});
test('the Qwen repair changes only two catalogue profiles; partial architectures retain coverage metadata',()=>{
  const before=require('../qa/simulator-baselines/simulator-catalog-v3.js').models,after=require('../qa/simulator-baselines/simulator-catalog-v4.js').models;
  const reviewed=new Set(['hf_qwen_qwen3_5_35b_a3b','hf_qwen_qwen3_6_35b_a3b']);
  assert.deepEqual(Object.keys(before),Object.keys(after));
  for(const [id,m]of Object.entries(before))if(!reviewed.has(id))assert.deepEqual(after[id],m,id);
  assert.equal(Object.values(after).filter(m=>m.limited).length,81);
  const model='hf_ovhaillm_olala_v1_0_mini_7a1b',r=E.estimate({...E.DEFAULTS,...E.MODELS[model],model});assert.equal(r.modelValid,true);assert.equal(r.approximate,true);
});
test('every catalogue entry yields finite positive projections on MI210, including old opt-out saves',()=>{
  let approximate=0,minimal=0;
  for(const [model,m]of Object.entries(E.MODELS)){
    const r=E.estimate({...E.DEFAULTS,...m,...E.GPUS.mi210,model,gpu:'mi210',gpus:1,allowApproximation:0});
    assert.equal(r.modelValid,true,model);
    for(const value of [r.start.tps,r.start.seconds,r.ttft,r.e2e,r.memory.perGPU])assert.ok(Number.isFinite(value)&&value>0,model);
    if(m.limited){approximate++;assert.equal(r.approximate,true);assert.ok(r.warnings.some(w=>w.includes('Estimation approximative')));}
    else assert.equal(r.approximate,false,model);
    if(r.coverage==='minimal'){minimal++;assert.ok(r.warnings.some(w=>w.includes('Estimation très approximative')));}
    assert.ok(!r.warnings.some(w=>w.includes('débit non modélisé')),model);
  }
  assert.equal(approximate,81);assert.ok(minimal>0);
});
test('warning-only architecture handling preserves every V4 mathematical projection',()=>{
  const V4=require('../qa/simulator-baselines/simulator-engine-v4.js');
  for(const [model,m]of Object.entries(E.MODELS)){
    const c={...E.DEFAULTS,...m,model,gpus:2},before=V4.estimate(c),after=E.estimate(c);
    near(after.start.tps,before.start.tps);near(after.memory.perGPU,before.memory.perGPU);near(after.ttft,before.ttft);
  }
});
test('Olala remains a MoE with source-pinned defaults and an immediate indicative TPS estimate',()=>{
  const model='hf_ovhaillm_olala_v1_0_mini_7a1b',m=E.MODELS[model],r=E.estimate({...E.DEFAULTS,...m,model});
  assert.equal(m.architecture,'moe');assert.equal(m.experts,256);assert.equal(m.selected,6);near(m.active,1);
  assert.equal(r.coverage,'partial');assert.equal(r.approximate,true);assert.equal(r.feasible,true);assert.ok(r.start.tps>0);
  assert.ok(r.warnings.some(w=>w===m.limitation));assert.match(m.source,/\/blob\/[0-9a-f]{40}\/config.json$/);
});
test('theoretical estimates never erase memory, context or link feasibility failures',()=>{
  for(const changes of [{memory:1},{maxContext:16},{gpus:2,gpu:'mi210',...E.LINKS.nvlink_bridge,link:'nvlink_bridge'}]){
    const r=E.estimate({...E.DEFAULTS,...changes});assert.ok(r.start.tps>0);assert.equal(r.modelValid,true);
    assert.equal(r.feasible&&r.contextValid&&r.link.valid,false);assert.ok(r.warnings.length>0);
  }
});
test('GLM 5.3 full MoE residency exceeds one MI210 even though its active expert traffic is smaller',()=>{
  const model='hf_zai_org_glm_5_3',m=E.MODELS[model],r=E.estimate({...E.DEFAULTS,...m,model,gpus:1});
  assert.ok(m.params>750);assert.ok(m.active<100);assert.ok(r.memory.weights>700*E.GiB);
  assert.ok(r.start.weightBytes<r.memory.weights/5);assert.equal(r.feasible,false);assert.equal(r.runnable,false);
  assert.ok(r.memory.perGPU>64*E.GiB);assert.equal(r.modelValid,true);assert.equal(r.approximate,true);
});
test('GLM 5.3 uses its compressed latent cache, not expanded generic GQA storage',()=>{
  const m=E.MODELS.hf_zai_org_glm_5_3,c=E.normalize({...E.DEFAULTS,...m},true);
  assert.equal(m.kvElements,576);assert.equal(m.kvReplicated,1);assert.equal(m.headDim,256);assert.equal(m.valueDim,256);
  near(E.kvAtContext(c,4352),78*576*2*4352);
  const expanded=78*2*64*192*2*4352;assert.ok(E.kvAtContext(c,4352)<expanded/40);
});
test('fixed recurrent state is derived for all documented Qwen GDN shapes',()=>{
  for(const m of Object.values(E.MODELS).filter(m=>m.cacheProfile==='qwen-gdn-fixed-state')){
    assert.ok(m.state>0,m.name);assert.ok(m.attentionLayers<m.layers,m.name);
    const a=E.estimate({...E.DEFAULTS,...m,context:1024}),b=E.estimate({...E.DEFAULTS,...m,context:8192});
    near(a.memory.state,b.memory.state);assert.ok(b.memory.kv>a.memory.kv);
  }
});
test('GPU count advice respects memory, basic tensor partitions and the selected link',()=>{
  const model='hf_zai_org_glm_5_3',c={...E.DEFAULTS,...E.MODELS[model],model};
  assert.deepEqual(E.capacityOptions(c),[16]);
  const thirteen=E.estimate({...c,gpus:13});assert.equal(thirteen.feasible,true);assert.equal(thirteen.parallelValid,false);assert.equal(thirteen.runnable,false);
  assert.deepEqual(E.capacityOptions({...c,...E.LINKS.xgmi_mi210,link:'xgmi_mi210'}),[]);
  assert.equal(E.estimate({...c,bits:4,gpus:4}).runnable,false);
  assert.equal(E.estimate({...c,bits:4,gpus:8}).runnable,true);
});
test('runnable status never accepts memory, context, interconnect or tensor-parallel violations',()=>{
  for(const changes of [{memory:1},{maxContext:16},{gpus:2,gpu:'mi210',...E.LINKS.nvlink_bridge,link:'nvlink_bridge'},{gpus:3}]){
    const r=E.estimate({...E.DEFAULTS,...changes});assert.equal(r.runnable,false);
  }
  assert.equal(E.estimate({...E.DEFAULTS}).runnable,true);
  const model='hf_ovhaillm_olala_v1_0_mini_7a1b',r=E.estimate({...E.DEFAULTS,...E.MODELS[model],model});
  assert.equal(r.runnable,true);assert.equal(r.approximate,true);assert.ok(r.start.tps>0);
});
test('saved GLM generic cache defaults migrate while preserving GPU, precision and manual overrides',()=>{
  const model='hf_zai_org_glm_5_3',m=E.MODELS[model],old={...E.DEFAULTS,...m,...m.legacyDefaults,model,bits:4,gpus:4,context:16384};
  const updated=E.migrateSaved(old);assert.equal(updated.headDim,256);assert.equal(updated.kvElements,576);assert.equal(updated.kvReplicated,1);
  assert.equal(updated.bits,4);assert.equal(updated.gpus,4);assert.equal(updated.context,16384);
  const manual={...old,headDim:128};assert.equal(E.migrateSaved(manual),manual);
});
