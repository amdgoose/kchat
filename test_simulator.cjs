'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const E=require('./static/simulator-engine.js');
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
