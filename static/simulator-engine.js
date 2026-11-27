/* KChat inference estimator v1. Analytical scenarios, not measured benchmarks.
 * Decimal GB and GB/s internally; memory capacity/reservation inputs use GiB.
 * Standalone module: shared by the browser and node:test. No network calls. */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.KChatSimulator = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const GB = 1e9, GiB = 2 ** 30;
  const GPUS = {
    mi210: {name:'AMD Instinct MI210', bandwidth:1600, compute:181, memory:64,
      source:'https://www.amd.com/en/products/accelerators/instinct/mi200/mi210.html'},
    mi300x: {name:'AMD Instinct MI300X', bandwidth:5300, compute:1307.4, memory:192,
      source:'https://instinct.docs.amd.com/develop/gpu-arch/mi300.html'},
    mi355x: {name:'AMD Instinct MI355X', bandwidth:8000, compute:2500, memory:288,
      source:'https://www.amd.com/en/products/accelerators/instinct/mi350/mi355x.html'},
    a100: {name:'NVIDIA A100 80 GB SXM', bandwidth:2039, compute:312, memory:80,
      source:'https://www.nvidia.com/en-us/data-center/a100/'},
    h100: {name:'NVIDIA H100 80 GB SXM', bandwidth:3350, compute:989.5, memory:80,
      source:'https://www.nvidia.com/en-us/data-center/h100/'}
  };
  const MODEL_BASE = {architecture:'dense', shared:0, experts:1, selected:1, state:0, window:0, actualWeights:0};
  const MODELS = {
    llama8q4: {...MODEL_BASE, name:'Llama 3.1 · 8B · Q4 (~5 Go)', params:8, active:8, bits:4, weightOverhead:25,
      layers:32, attentionLayers:32, heads:32, kvHeads:8, headDim:128, hidden:4096, maxContext:131072,
      source:'https://huggingface.co/meta-llama/Llama-3.1-8B-Instruct/blob/main/config.json'},
    llama8bf16: {...MODEL_BASE, name:'Llama 3.1 · 8B · BF16', params:8, active:8, bits:16, weightOverhead:0,
      layers:32, attentionLayers:32, heads:32, kvHeads:8, headDim:128, hidden:4096, maxContext:131072,
      source:'https://huggingface.co/meta-llama/Llama-3.1-8B-Instruct/blob/main/config.json'},
    llama70q4: {...MODEL_BASE, name:'Llama 3.1 · 70B · Q4 (~43,8 Go)', params:70, active:70, bits:4, weightOverhead:25,
      layers:80, attentionLayers:80, heads:64, kvHeads:8, headDim:128, hidden:8192, maxContext:131072,
      source:'https://huggingface.co/meta-llama/Llama-3.1-70B-Instruct/blob/main/config.json'},
    qwen35: {...MODEL_BASE, name:'Qwen3.6 · 35B-A3B · BF16 (KChat)', architecture:'moe', params:35, active:3,
      shared:2, experts:256, selected:8, bits:16, weightOverhead:0,
      layers:40, attentionLayers:10, heads:16, kvHeads:2, headDim:256, hidden:2048, state:0.06, maxContext:262144,
      source:'https://huggingface.co/Qwen/Qwen3.6-35B-A3B/blob/main/config.json'}
  };
  // [minimum, maximum, integer]. Limits also bound chart and integration work.
  const RANGES = {
    params:[0.01,2000], active:[0.01,2000], bits:[1,64], weightOverhead:[0,200], actualWeights:[0,10000],
    shared:[0,2000], experts:[1,4096,true], selected:[1,4096,true], layers:[1,512,true],
    attentionLayers:[0,512,true], heads:[1,512,true], kvHeads:[1,512,true], headDim:[8,1024,true],
    hidden:[64,65536,true], state:[0,128], window:[0,1048576,true], maxContext:[1,2097152,true],
    bandwidth:[1,100000], compute:[0.01,100000], memory:[0.25,32768], gpus:[1,16,true], reserve:[0,1024],
    bwEfficiency:[1,100], computeEfficiency:[1,100], prefillEfficiency:[1,100], overhead:[0,1000],
    communicationBW:[0.1,10000], communicationLatency:[0,10000], collectives:[0,16,true],
    context:[0,1048576,true], prefix:[0,1048576,true], output:[1,16384,true], thinking:[0,65536,true],
    batch:[1,256,true], kvBits:[1,32], kvOverhead:[0,100], kvTraffic:[0.1,16],
    computeExtra:[0,500], activationTraffic:[0,128], prefillTraffic:[1,100], chunk:[1,65536,true],
    fixedLatency:[0,600000], observed:[0,100000]
  };
  const DEFAULTS = {...MODELS.llama8q4, ...GPUS.mi210, model:'llama8q4', gpu:'mi210',
    gpus:1, reserve:4, bwEfficiency:70, computeEfficiency:35, prefillEfficiency:55,
    overhead:0.6, communicationBW:50, communicationLatency:8, collectives:2,
    context:4096, prefix:0, output:256, thinking:0, batch:1, kvBits:16, kvOverhead:0, kvTraffic:1,
    computeExtra:10, activationTraffic:8, prefillTraffic:2, chunk:2048, fixedLatency:80, observed:0};
  function normalize(input = {}, strict = false) {
    if (!input || typeof input !== 'object' || Array.isArray(input)) throw new Error('Configuration invalide.');
    const c = {};
    for (const [key, [min,max,integer]] of Object.entries(RANGES)) {
      const raw = input[key] === undefined ? DEFAULTS[key] : input[key];
      let n = (typeof raw === 'number' || typeof raw === 'string' && raw.trim()) ? Number(raw) : NaN;
      if (!Number.isFinite(n) || n < min || n > max || integer && !Number.isInteger(n)) {
        if (strict) throw new Error('Valeur invalide : '+key+' ('+min+' à '+max+').');
        n = Number.isFinite(n) ? Math.min(max,Math.max(min,n)) : DEFAULTS[key];
        if (integer) n = Math.round(n);
      }
      c[key] = n;
    }
    c.architecture = input.architecture === 'moe' ? 'moe' : 'dense';
    c.model = Object.hasOwn(MODELS,input.model) ? input.model : 'custom';
    c.gpu = Object.hasOwn(GPUS,input.gpu) ? input.gpu : 'custom';
    const fail = message => { if (strict) throw new Error(message); };
    if (c.attentionLayers>c.layers) {fail('Les couches d’attention ne peuvent pas dépasser le total.');c.attentionLayers=c.layers;}
    if (c.active>c.params) {fail('Les paramètres actifs ne peuvent pas dépasser le total.');c.active=c.params;}
    if (c.shared>c.params) {fail('Les paramètres partagés ne peuvent pas dépasser le total.');c.shared=c.params;}
    if (c.selected>c.experts) {fail('Le routage ne peut pas dépasser le nombre d’experts.');c.selected=c.experts;}
    if (c.kvHeads>c.heads) {fail('Les têtes KV ne peuvent pas dépasser les têtes Q.');c.kvHeads=c.heads;}
    if (c.prefix>c.context) {fail('Le préfixe déjà en cache ne peut pas dépasser le contexte.');c.prefix=c.context;}
    return c;
  }
  const weights = c => c.actualWeights ? c.actualWeights*GB : c.params*GB*c.bits/8*(1+c.weightOverhead/100);
  function activeFraction(c, tokens) {
    if (c.architecture==='dense') return 1;
    // Expected expert union under independent uniform routing. Shared weights read once.
    const shared = c.shared/c.params;
    return shared+(1-shared)*(1-Math.pow(1-c.selected/c.experts,tokens));
  }
  const span = (c, context) => c.window ? Math.min(context,c.window) : context;
  const kvPerToken = c => 2*c.attentionLayers*c.kvHeads*c.headDim*c.kvBits/8*(1+c.kvOverhead/100);
  // Sum min(prefix+i,window), i=1..count. Exact causal-attention pair count.
  function positions(prefix,count,window) {
    if (!window) return count*prefix+count*(count+1)/2;
    const n=Math.max(0,Math.min(count,window-prefix));
    return n*prefix+n*(n+1)/2+(count-n)*window;
  }
  function communication(c, tokens, chunks=1) {
    if(c.gpus===1 || c.collectives===0) return 0;
    const volume = 2*(c.gpus-1)/c.gpus*tokens*c.batch*c.hidden*2;
    const latency = 2*(c.gpus-1)*c.communicationLatency*1e-6*chunks;
    return c.layers*c.collectives*(volume/(c.communicationBW*GB)+latency);
  }
  function step(c, context, ideal=false) {
    const W=weights(c), replica=c.gpus/Math.min(c.gpus,c.kvHeads);
    const weightBytes=W*activeFraction(c,c.batch);
    const kvRead=kvPerToken(c)*span(c,context)*c.batch*c.kvTraffic*replica;
    const kvWrite=kvPerToken(c)*c.batch*replica;
    const stateBytes=c.state*GiB*c.batch*2;
    const activation=c.activationTraffic*c.layers*c.hidden*2*c.batch;
    const bytes=weightBytes+kvRead+kvWrite+stateBytes+activation;
    const active=c.architecture==='dense'?c.params:c.active;
    const flops=(2*active*GB*c.batch+4*c.attentionLayers*c.heads*c.headDim*span(c,context)*c.batch)*(1+c.computeExtra/100);
    const memoryTime=bytes/(c.bandwidth*GB*c.gpus*(ideal?1:c.bwEfficiency/100));
    const computeTime=flops/(c.compute*1e12*c.gpus*(ideal?1:c.computeEfficiency/100));
    const comm=ideal?0:communication(c,1), overhead=ideal?0:c.overhead/1000;
    const seconds=Math.max(memoryTime,computeTime)+comm+overhead;
    return {seconds, memoryTime, computeTime, comm, overhead, bytes, flops, weightBytes, kvRead, kvWrite,
      tps:1/seconds, totalTps:c.batch/seconds, intensity:flops/bytes, tflops:flops/seconds/1e12,
      bound:memoryTime>=computeTime?'memory':'compute'};
  }
  function prefill(c) {
    const p=c.context-c.prefix;
    if(!p) return {seconds:0, memoryTime:0, computeTime:0, comm:0, flops:0, bytes:0};
    const chunks=Math.ceil(p/c.chunk), last=p-(chunks-1)*c.chunk;
    const W=weights(c);
    const reads=W*((chunks-1)*activeFraction(c,c.batch*c.chunk)+activeFraction(c,c.batch*last));
    const replica=c.gpus/Math.min(c.gpus,c.kvHeads);
    const kvBytes=kvPerToken(c)*(p+chunks*span(c,c.prefix))*c.batch*replica;
    const activation=c.activationTraffic*c.layers*c.hidden*2*p*c.batch;
    const bytes=(reads+kvBytes+activation+2*c.state*GiB*c.batch*chunks)*c.prefillTraffic;
    const active=c.architecture==='dense'?c.params:c.active;
    const flops=(2*active*GB*p*c.batch+4*c.attentionLayers*c.heads*c.headDim*positions(c.prefix,p,c.window)*c.batch)*(1+c.computeExtra/100);
    const memoryTime=bytes/(c.bandwidth*GB*c.gpus*c.bwEfficiency/100);
    const computeTime=flops/(c.compute*1e12*c.gpus*c.prefillEfficiency/100);
    const comm=communication(c,p,chunks);
    return {seconds:Math.max(memoryTime,computeTime)+comm+chunks*c.overhead/1000,memoryTime,computeTime,comm,bytes,flops};
  }
  function duration(c,context,count) {
    if(count<=0) return 0;
    const samples=Math.min(count,64);
    let t=0;
    // Midpoint quadrature over discrete token positions, exact for linear segments.
    for(let i=0;i<samples;i++) t+=step(c,context+(i+0.5)*count/samples-0.5).seconds;
    return t*count/samples;
  }
  function estimate(input) {
    const c=normalize(input,true), start=step(c,c.context), ideal=step(c,c.context,true);
    const endContext=c.context+c.thinking+c.output;
    const kvBytes=kvPerToken(c)*span(c,endContext)*c.batch;
    const weightBytes=weights(c), stateBytes=c.state*GiB*c.batch;
    const perGPU=weightBytes/c.gpus+kvBytes/Math.min(c.gpus,c.kvHeads)+stateBytes/c.gpus+c.reserve*GiB;
    const feasible=perGPU<=c.memory*GiB;
    const prompt=prefill(c), hidden=duration(c,c.context,c.thinking);
    const first=step(c,c.context+c.thinking).seconds;
    const ttft=c.fixedLatency/1000+prompt.seconds+hidden+first;
    const remaining=duration(c,c.context+c.thinking+1,c.output-1);
    const decodeSeconds=first+remaining;
    const warnings=[];
    if(!feasible) warnings.push('Mémoire insuffisante : le modèle, le cache final et la réserve ne tiennent pas sur chaque GPU. Débits non réalisables sans changer la configuration ; offload CPU non simulé.');
    if(endContext>c.maxContext) warnings.push('La longueur totale dépasse la limite de contexte renseignée pour ce modèle.');
    if(c.gpus>1 && (c.heads%c.gpus || c.hidden%c.gpus || c.kvHeads<c.gpus && c.gpus%c.kvHeads || c.kvHeads>=c.gpus && c.kvHeads%c.gpus)) warnings.push('Découpage tensor-parallel potentiellement incompatible avec les têtes ou dimensions : vérifier le moteur.');
    if(c.gpus>1) warnings.push('Multi-GPU : partition équilibrée des poids, KV réparti ou répliqué selon les têtes. Communications modélisées en anneau ; topologie et kernels réels à mesurer.');
    if(c.architecture==='moe') warnings.push('MoE : résidence de tous les poids, union des experts sous routage uniforme indépendant. Routage réel, états récurrents et coûts non matriciels restent des approximations.');
    if(c.model==='qwen35') warnings.push('Qwen hybride : 10 couches à attention globale sur 40. Les 2B partagés et 0,06 Gio d’état par séquence sont des hypothèses modifiables, pas des mesures de KChat.');
    if(c.kvBits<16 || c.bits<16) warnings.push('Quantification : disponibilité des formats et vitesse de déquantification dépendent du GPU et des kernels. Les TFLOPS ne sont pas multipliés automatiquement quand on réduit les bits.');
    const observed=c.observed>0 ? {efficiency:c.observed/ideal.tps*100,
      predictionRatio:c.observed/start.tps*100, apparentBW:c.observed*start.bytes/GB,
      tflops:c.observed*start.flops/1e12, latency:1000/c.observed}:null;
    if(observed?.efficiency>100) warnings.push('La mesure dépasse le plafond de ce modèle analytique : revoir le trafic, les unités et le batching ; cache ou speculative decoding peuvent modifier les hypothèses.');
    return {config:c,start,ideal,prompt,hidden,ttft,e2e:ttft+remaining,decodeSeconds,averageTps:c.output/decodeSeconds,
      final:step(c,endContext-1),memory:{weights:weightBytes,kv:kvBytes,state:stateBytes,perGPU,required:perGPU*c.gpus,
      capacity:c.memory*GiB*c.gpus,reserve:c.reserve*GiB*c.gpus},feasible,contextValid:endContext<=c.maxContext,warnings,observed};
  }
  function demoCount(elapsedMs,rate,ttftMs,length) {
    return elapsedMs<ttftMs ? 0 : Math.min(length,1+Math.floor((elapsedMs-ttftMs)*rate/1000));
  }
  return {GB,GiB,GPUS,MODELS,RANGES,DEFAULTS,normalize,weights,activeFraction,kvPerToken,positions,step,prefill,duration,estimate,demoCount};
});
