/* KChat inference estimator v1. Analytical scenarios, not measured benchmarks.
 * Decimal GB and GB/s internally; memory capacity/reservation inputs use GiB.
 * Standalone module: shared by the browser and node:test. No network calls. */
(function (root, factory) {
  const catalog=typeof module==='object'&&module.exports?require('./simulator-catalog-v6.js'):root.KChatSimulatorCatalog;
  const api = factory(catalog);
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.KChatSimulator = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function (catalog) {
  'use strict';
  const GB = 1e9, GiB = 2 ** 30;
  // Ceilings in ONE direction. Efficiencies and hop latencies are illustrative,
  // not vendor benchmarks. No automatic multiplication by GPU/link count.
  const PCIE_SOURCE='https://cdrdv2-public.intel.com/743844/743844-015.pdf';
  const HOPPER_SOURCE='https://docs.nvidia.com/cuda/hopper-tuning-guide/index.html';
  const LINKS = {
    pcie3x16:{name:'PCIe 3.0 ×16 · P2P',communicationBW:8*16*128/130/8,linkEfficiency:75,communicationLatency:4,topology:'switch',linkHops:2,
      note:'15,75 Go/s par sens après codage, avant protocole ; P2P et chemin du switch à vérifier.',source:PCIE_SOURCE},
    pcie4x8:{name:'PCIe 4.0 ×8 · P2P',communicationBW:16*8*128/130/8,linkEfficiency:75,communicationLatency:3,topology:'switch',linkHops:2,
      note:'Lien ×8 : moitié de la capacité ×16. Débit négocié, P2P et contention à vérifier.',source:PCIE_SOURCE},
    pcie4x16:{name:'PCIe 4.0 ×16 · P2P',communicationBW:16*16*128/130/8,linkEfficiency:75,communicationLatency:3,topology:'switch',linkHops:2,
      note:'31,51 Go/s par sens après codage, avant paquets ; un switch ne garantit pas le P2P.',source:PCIE_SOURCE},
    pcie5x16:{name:'PCIe 5.0 ×16 · P2P',communicationBW:32*16*128/130/8,linkEfficiency:75,communicationLatency:2.5,topology:'switch',linkHops:2,allowedGPUs:['mi300x','mi325x','mi355x','h100','r9700','b200','b300'],
      note:'63,02 Go/s par sens après codage. Les 128 Go/s annoncés sont arrondis et bidirectionnels.',source:PCIE_SOURCE},
    xgmi_mi210:{name:'Infinity Fabric / xGMI · bridge MI210',communicationBW:50,linkEfficiency:80,communicationLatency:3,topology:'direct',linkHops:1,maxGPUs:4,allowedGPUs:['mi210'],
      note:'Un lien MI210 : 100 Go/s bidirectionnels, soit 50 par sens. Domaine dual/quad GPU ; les 3 liens de la carte ne sont pas automatiquement cumulés vers un seul voisin.',source:'https://www.amd.com/en/products/accelerators/instinct/mi200/mi210.html'},
    nvlink_bridge:{name:'NVLink Bridge · RTX A6000 · 2 GPU',communicationBW:56.25,linkEfficiency:80,communicationLatency:3,topology:'direct',linkHops:1,maxGPUs:2,allowedGPUs:['a6000'],
      note:'Bridge pour une paire de RTX A6000 compatibles : 112,5 Go/s au total, 56,25 par sens. Ce n’est pas un NVSwitch ni un bridge universel.',source:'https://www.nvidia.com/content/dam/en-zz/Solutions/products/workstations/nvidia-rtx-a6000-datasheet.pdf'},
    nvswitch_a100:{name:'NVLink 3 / NVSwitch · A100 SXM',communicationBW:300,linkEfficiency:80,communicationLatency:1.5,topology:'fabric',linkHops:2,allowedGPUs:['a100'],
      note:'600 Go/s bidirectionnels agrégés par GPU, soit 300 par sens vers le fabric. Câblage, canaux et débit réellement utilisable à calibrer.',source:HOPPER_SOURCE},
    nvswitch_blackwell:{name:'NVLink 5 / NVSwitch · B200 / B300',communicationBW:900,linkEfficiency:80,communicationLatency:1,topology:'fabric',linkHops:2,allowedGPUs:['b200','b300'],
      note:'1,8 To/s bidirectionnel agrégé par GPU, soit 900 Go/s par sens vers le fabric. Latence et efficacité à mesurer.',source:'https://resources.nvidia.com/en-us-gpu-resources/blackwell-ultra-datasheet'},
    nvswitch_h100:{name:'NVLink 4 / NVSwitch · H100 SXM',communicationBW:450,linkEfficiency:80,communicationLatency:1,topology:'fabric',linkHops:2,allowedGPUs:['h100'],
      note:'900 Go/s bidirectionnels agrégés par GPU, soit 450 par sens vers le fabric, pas 900 par lien ni par paire.',source:HOPPER_SOURCE}
  };
  const TOPOLOGIES={direct:'P2P direct / bridge',switch:'Switch PCIe / root complex (P2P)',fabric:'Fabric commuté / NVSwitch',host:'Via RAM CPU · sans P2P'};
  const ALGORITHMS={ring:'Anneau · reduce-scatter + all-gather',tree:'Arbre binaire simple · approximation'};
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
      source:'https://www.nvidia.com/en-us/data-center/h100/'},
    a6000: {name:'NVIDIA RTX A6000 · Ampere',bandwidth:768,compute:154.85,memory:48,
      source:'https://www.nvidia.com/content/dam/en-zz/Solutions/products/workstations/nvidia-rtx-a6000-datasheet.pdf'},
    mi325x:{name:'AMD Instinct MI325X · 256 Gio',bandwidth:6000,compute:1307.4,memory:256,
      source:'https://www.amd.com/en/products/accelerators/instinct/mi300/mi325x.html'},
    r9700:{name:'AMD Radeon AI PRO R9700 · 32 Gio',bandwidth:640,compute:191,memory:32,
      note:'Plafond matriciel FP16 dense ; support BF16 et kernels à vérifier. Aucun xGMI/bridge présumé.',
      source:'https://www.amd.com/en/products/graphics/workstations/radeon-ai-pro/ai-9000-series/amd-radeon-ai-pro-r9700.html'},
    strix_halo:{name:'AMD Strix Halo · Ryzen AI Max+ 395 · 128 Gio partagés',bandwidth:256,compute:60,memory:128,reserve:32,maxGPUs:1,
      note:'RAM CPU/GPU partagée : réserve initiale de 32 Gio, budget GPU à ajuster selon UMA/OS. Calcul GPU FP16 uniquement, hors NPU. Pas de cluster APU simulé.',
      source:'https://www.amd.com/en/products/processors/desktops/ryzen/ryzen-ai-halo/ryzen-ai-max-plus-395.html'},
    gorgon_halo:{name:'AMD Gorgon Halo · Ryzen AI Max+ PRO 495 · 192 Gio partagés',bandwidth:273,compute:61,memory:192,reserve:48,maxGPUs:1,
      note:'RAM CPU/GPU partagée : réserve initiale de 48 Gio illustrative, budget GPU à ajuster selon UMA/OS. Calcul GPU FP16 uniquement, hors NPU. Pas de cluster APU simulé.',
      source:'https://www.amd.com/en/products/processors/desktops/ryzen/ryzen-ai-halo/ryzen-ai-max-plus-pro-495.html'},
    b200:{name:'NVIDIA B200 HGX · 180 Gio utiles',bandwidth:7700,compute:2250,memory:180,
      note:'Profil HGX : 180 Gio utilisables, 7,7 To/s, 2,25 PFLOPS BF16 denses. Capacité exposée selon SKU/ECC à vérifier, distincte des 192 Go physiques annoncés.',
      source:'https://resources.nvidia.com/en-us-blackwell-architecture'},
    b300:{name:'NVIDIA B300 HGX · 270 Gio utiles',bandwidth:7700,compute:2250,memory:270,
      note:'Profil HGX B300 : 270 Gio utiles et 7,7 To/s ; 4,5 PFLOPS annoncés avec sparsité = 2,25 PFLOPS denses. Ce profil est distinct du GB300 NVL72.',
      source:'https://resources.nvidia.com/en-us-gpu-resources/blackwell-ultra-datasheet'}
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
  for(const m of Object.values(MODELS))Object.assign(m,{family:m.name.startsWith('Qwen')?'Qwen':'Llama',localLayers:0,localWindow:4096,kvElements:0,kvReplicated:0,valueDim:0,allowApproximation:0,limited:false});
  Object.assign(MODELS,catalog?.models||{});
  function migrateSaved(input){
    const m=Object.hasOwn(MODELS,input?.model)?MODELS[input.model]:null;
    if(!m?.legacyDefaults)return input;
    const shape=['layers','attentionLayers','heads','kvHeads','headDim','hidden','experts','selected','architecture'];
    if(!shape.every(key=>input[key]===(Object.hasOwn(m.legacyDefaults,key)?m.legacyDefaults[key]:m[key]))||!Object.entries(m.legacyDefaults).every(([key,value])=>input[key]===value))return input;
    return {...input,...Object.fromEntries(Object.keys(m.legacyDefaults).map(key=>[key,m[key]]))};
  }
  // [minimum, maximum, integer]. Limits also bound chart and integration work.
  const RANGES = {
    params:[0.01,10000], active:[0.01,10000], bits:[1,64], weightOverhead:[0,200], actualWeights:[0,100000],
    shared:[0,10000], experts:[1,8192,true], selected:[1,8192,true], layers:[1,1024,true],
    attentionLayers:[0,512,true], heads:[1,512,true], kvHeads:[1,512,true], headDim:[8,1024,true],
    hidden:[64,131072,true], state:[0,128], window:[0,1048576,true], maxContext:[1,16777216,true],
    localLayers:[0,1024,true],localWindow:[1,1048576,true],kvElements:[0,1048576,true],kvReplicated:[0,1,true],valueDim:[0,2048,true],allowApproximation:[0,1,true],
    bandwidth:[1,100000], compute:[0.01,100000], memory:[0.25,32768], gpus:[1,16,true], reserve:[0,1024],
    bwEfficiency:[1,100], computeEfficiency:[1,100], prefillEfficiency:[1,100], overhead:[0,1000],
    communicationBW:[0.1,10000], communicationLatency:[0,10000], collectives:[0,16,true],
    linkEfficiency:[1,100], linkHops:[1,16,true], contention:[1,64], communicationBits:[8,64], hostBW:[0.1,10000], hostLatency:[0,10000],
    context:[0,1048576,true], prefix:[0,1048576,true], output:[1,16384,true], thinking:[0,65536,true],
    batch:[1,256,true], kvBits:[1,32], kvOverhead:[0,100], kvTraffic:[0.1,16],
    computeExtra:[0,500], activationTraffic:[0,128], prefillTraffic:[1,100], chunk:[1,65536,true],
    fixedLatency:[0,600000], observed:[0,100000]
  };
  const DEFAULTS = {...MODELS.llama8q4, ...GPUS.mi210, model:'llama8q4', gpu:'mi210',
    gpus:1, reserve:4, bwEfficiency:70, computeEfficiency:35, prefillEfficiency:55,
    overhead:0.6, communicationBW:50, communicationLatency:8, collectives:2,
    link:'custom',topology:'direct',algorithm:'ring',linkEfficiency:100,linkHops:1,contention:1,communicationBits:16,hostBW:100,hostLatency:5,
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
    for(const [key,values,fallback]of [['link',{...LINKS,custom:{}},'custom'],['topology',TOPOLOGIES,'direct'],['algorithm',ALGORITHMS,'ring']]){
      if(input[key]!==undefined&&!Object.hasOwn(values,input[key])&&strict)throw new Error('Option invalide : '+key+'.');
      c[key]=Object.hasOwn(values,input[key])?input[key]:fallback;
    }
    const fail = message => { if (strict) throw new Error(message); };
    if (c.attentionLayers>c.layers) {fail('Les couches d’attention ne peuvent pas dépasser le total.');c.attentionLayers=c.layers;}
    if(c.attentionLayers+c.localLayers>c.layers){fail('Les couches globales et locales dépassent le total.');c.localLayers=Math.max(0,c.layers-c.attentionLayers);}
    if (c.active>c.params) {fail('Les paramètres actifs ne peuvent pas dépasser le total.');c.active=c.params;}
    if (c.shared>c.params) {fail('Les paramètres partagés ne peuvent pas dépasser le total.');c.shared=c.params;}
    if (c.selected>c.experts) {fail('Le routage ne peut pas dépasser le nombre d’experts.');c.selected=c.experts;}
    if (c.kvHeads>c.heads) {fail('Les têtes KV ne peuvent pas dépasser les têtes Q.');c.kvHeads=c.heads;}
    if (c.prefix>c.context) {fail('Le préfixe déjà en cache ne peut pas dépasser le contexte.');c.prefix=c.context;}
    // Kept for old JSON imports. Architectural uncertainty is now a warning,
    // never an opt-in gate; do not let saved V3/V4 values hide a projection.
    c.allowApproximation=1;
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
  const kvWidth=c=>c.kvElements||2*c.kvHeads*c.headDim;
  const kvPerToken = c => kvWidth(c)*c.attentionLayers*c.kvBits/8*(1+c.kvOverhead/100);
  const kvAtContext=(c,context)=>kvWidth(c)*c.kvBits/8*(1+c.kvOverhead/100)*(c.attentionLayers*span(c,context)+(c.localLayers||0)*Math.min(context,c.localWindow||4096));
  const kvDivisor=c=>c.kvReplicated?1:Math.min(c.gpus,c.kvHeads);
  function parallelCompatible(c){
    if(c.gpus===1)return true;
    if(c.heads%c.gpus||c.hidden%c.gpus)return false;
    if(c.kvReplicated)return true;
    return c.kvHeads<c.gpus?c.gpus%c.kvHeads===0:c.kvHeads%c.gpus===0;
  }
  function memoryBudget(c){
    const kv=kvAtContext(c,c.context+c.thinking+c.output)*c.batch,W=weights(c),state=c.state*GiB*c.batch;
    const perGPU=W/c.gpus+kv/kvDivisor(c)+state/c.gpus+c.reserve*GiB;
    return {weights:W,kv,state,perGPU,required:perGPU*c.gpus,capacity:c.memory*GiB*c.gpus,reserve:c.reserve*GiB*c.gpus};
  }
  function capacityOptions(input){
    const c=normalize(input,true),counts=[];
    if(c.context+c.thinking+c.output>c.maxContext)return counts;
    for(let gpus=1;gpus<=RANGES.gpus[1];gpus++){
      const p={...c,gpus};if(memoryBudget(p).perGPU<=p.memory*GiB&&parallelCompatible(p)&&interconnect(p).valid)counts.push(gpus);
    }
    return counts;
  }
  // Sum min(prefix+i,window), i=1..count. Exact causal-attention pair count.
  function positions(prefix,count,window) {
    if (!window) return count*prefix+count*(count+1)/2;
    const n=Math.max(0,Math.min(count,window-prefix));
    return n*prefix+n*(n+1)/2+(count-n)*window;
  }
  function interconnect(c) {
    const profile=LINKS[c.link],warnings=[];
    let valid=true;
    if(GPUS[c.gpu]?.maxGPUs&&c.gpus>GPUS[c.gpu].maxGPUs){valid=false;warnings.push('Le cluster d’APU à mémoire unifiée n’est pas couvert par le modèle de liaisons PCIe/NVLink. Utilisez une configuration personnalisée adaptée au réseau.');}
    if(c.gpus>1&&profile){
      if(profile.maxGPUs&&c.gpus>profile.maxGPUs){valid=false;warnings.push('Ce préréglage couvre au maximum '+profile.maxGPUs+' GPU dans un domaine. Relier plusieurs paires ou domaines exige un chemin supplémentaire, non représenté par ce préréglage.');}
      if(profile.allowedGPUs&&c.gpu!=='custom'&&!profile.allowedGPUs.includes(c.gpu)){valid=false;warnings.push('Le GPU sélectionné ne prend pas en charge ce préréglage de liaison. Choisissez un lien compatible ou une configuration matérielle personnalisée vérifiée.');}
      if(c.gpu==='custom'&&profile.allowedGPUs)warnings.push('GPU personnalisé : compatibilité du protocole et du bridge non vérifiée.');
    }
    const effectiveBW=c.communicationBW*c.linkEfficiency/100/c.contention;
    return {valid,warnings,effectiveBW,name:profile?.name||'Liaison personnalisée',note:profile?.note||'Renseignez le débit par sens du chemin effectivement emprunté.',source:profile?.source||null};
  }
  function communicationDetails(c,tokens,chunks=1) {
    const link=interconnect(c);
    if(c.gpus===1||c.collectives===0)return {...link,seconds:0,transfer:0,latency:0,steps:0,criticalBytes:0};
    const levels=Math.ceil(Math.log2(c.gpus));
    const steps=c.algorithm==='tree'?2*levels:2*(c.gpus-1);
    const factor=c.algorithm==='tree'?2*levels:2*(c.gpus-1)/c.gpus;
    const volume=factor*tokens*c.batch*c.hidden*c.communicationBits/8;
    const host=c.topology==='host';
    // Host path: serialized D2H + H2D and shared RAM reads/writes, no overlap.
    const transfer=host ? 2*volume/(link.effectiveBW*GB)+2*volume*c.gpus/(c.hostBW*GB)
      : volume/(link.effectiveBW*GB);
    const latency=steps*(c.communicationLatency*c.linkHops*(host?2:1)+(host?c.hostLatency:0))*1e-6*chunks;
    const count=c.layers*c.collectives;
    return {...link,seconds:(transfer+latency)*count,transfer:transfer*count,latency:latency*count,
      steps:steps*chunks*count,criticalBytes:volume*count};
  }
  const communication=(c,tokens,chunks=1)=>communicationDetails(c,tokens,chunks).seconds;
  function step(c, context, ideal=false) {
    const W=weights(c), replica=c.gpus/kvDivisor(c);
    const weightBytes=W*activeFraction(c,c.batch);
    const kvRead=kvAtContext(c,context)*c.batch*c.kvTraffic*replica;
    const kvWrite=kvWidth(c)*(c.attentionLayers+(c.localLayers||0))*c.kvBits/8*(1+c.kvOverhead/100)*c.batch*replica;
    const stateBytes=c.state*GiB*c.batch*2;
    const activation=c.activationTraffic*c.layers*c.hidden*2*c.batch;
    const bytes=weightBytes+kvRead+kvWrite+stateBytes+activation;
    const active=c.architecture==='dense'?c.params:c.active;
    const attentionSpan=c.attentionLayers*span(c,context)+(c.localLayers||0)*Math.min(context,c.localWindow||4096);
    const flops=(2*active*GB*c.batch+2*c.heads*(c.headDim+(c.valueDim||c.headDim))*attentionSpan*c.batch)*(1+c.computeExtra/100);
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
    const replica=c.gpus/kvDivisor(c);
    const kvBytes=(kvAtContext(c,p)+chunks*kvAtContext(c,c.prefix))*c.batch*replica;
    const activation=c.activationTraffic*c.layers*c.hidden*2*p*c.batch;
    const bytes=(reads+kvBytes+activation+2*c.state*GiB*c.batch*chunks)*c.prefillTraffic;
    const active=c.architecture==='dense'?c.params:c.active;
    const attentionPairs=c.attentionLayers*positions(c.prefix,p,c.window)+(c.localLayers||0)*positions(c.prefix,p,c.localWindow||4096);
    const flops=(2*active*GB*p*c.batch+2*c.heads*(c.headDim+(c.valueDim||c.headDim))*attentionPairs*c.batch)*(1+c.computeExtra/100);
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
    const endContext=c.context+c.thinking+c.output,memory=memoryBudget(c);
    const feasible=memory.perGPU<=c.memory*GiB;
    const prompt=prefill(c), hidden=duration(c,c.context,c.thinking);
    const first=step(c,c.context+c.thinking).seconds;
    const ttft=c.fixedLatency/1000+prompt.seconds+hidden+first;
    const remaining=duration(c,c.context+c.thinking+1,c.output-1);
    const decodeSeconds=first+remaining;
    const link=communicationDetails(c,1),warnings=[...link.warnings];
    const selectedModel=MODELS[c.model],modelValid=true,approximate=Boolean(selectedModel?.limited);
    const coverage=approximate?(selectedModel.modelType==='unknown'?'minimal':'partial'):'generic';
    if(approximate){
      warnings.push('Estimation approximative : architecture partiellement couverte. Le débit et la mémoire utilisent un modèle générique ; caches, états récurrents et paramètres actifs peuvent différer du moteur réel.');
      if(selectedModel.limitation)warnings.push(selectedModel.limitation);
      if(coverage==='minimal')warnings.push('Configuration architecturale indisponible : plusieurs dimensions sont des hypothèses génériques modifiables. Estimation très approximative.');
    }
    if(GPUS[c.gpu]?.note)warnings.push(GPUS[c.gpu].note);
    if(!feasible) warnings.push('Mémoire insuffisante : le modèle, le cache final et la réserve ne tiennent pas sur chaque GPU. Débits non réalisables sans changer la configuration ; offload CPU non simulé.');
    if(endContext>c.maxContext) warnings.push('La longueur totale dépasse la limite de contexte renseignée pour ce modèle.');
    const parallelValid=Boolean(parallelCompatible(c));
    if(!parallelValid) warnings.push('Découpage tensor-parallel incompatible avec les têtes ou dimensions renseignées. Choisissez un nombre de GPU compatible ; aucun débit réalisable n’est annoncé.');
    if(c.gpus>1) warnings.push('Multi-GPU : poids équilibrés, KV réparti ou répliqué. Liaison '+link.name+' ; '+TOPOLOGIES[c.topology]+'. Latence, contention et efficacité sont des hypothèses à mesurer, pas un relevé automatique.');
    if(c.gpus>1&&c.topology==='host')warnings.push('Sans P2P : copies GPU → RAM CPU → GPU modélisées sans recouvrement, avec RAM partagée. Modèle conservateur ; NUMA et copies réelles à mesurer.');
    if(c.architecture==='moe') warnings.push('MoE : résidence de tous les poids, union des experts sous routage uniforme indépendant. Routage réel, états récurrents et coûts non matriciels restent des approximations.');
    if(c.model==='qwen35') warnings.push('Qwen hybride : 10 couches à attention globale sur 40. Les 2B partagés et 0,06 Gio d’état par séquence sont des hypothèses modifiables, pas des mesures de KChat.');
    if(c.kvBits<16 || c.bits<16) warnings.push('Quantification : disponibilité des formats et vitesse de déquantification dépendent du GPU et des kernels. Les TFLOPS ne sont pas multipliés automatiquement quand on réduit les bits.');
    const observed=c.observed>0 ? {efficiency:c.observed/ideal.tps*100,
      predictionRatio:c.observed/start.tps*100, apparentBW:c.observed*start.bytes/GB,
      tflops:c.observed*start.flops/1e12, latency:1000/c.observed}:null;
    if(observed?.efficiency>100) warnings.push('La mesure dépasse le plafond de ce modèle analytique : revoir le trafic, les unités et le batching ; cache ou speculative decoding peuvent modifier les hypothèses.');
    return {config:c,start,ideal,prompt,hidden,ttft,e2e:ttft+remaining,decodeSeconds,averageTps:c.output/decodeSeconds,
      final:step(c,endContext-1),memory,feasible,link,modelValid,approximate,coverage,parallelValid,
      runnable:feasible&&link.valid&&parallelValid&&endContext<=c.maxContext,contextValid:endContext<=c.maxContext,warnings,observed};
  }
  function demoCount(elapsedMs,rate,ttftMs,length) {
    return elapsedMs<ttftMs ? 0 : Math.min(length,1+Math.floor((elapsedMs-ttftMs)*rate/1000));
  }
  return {GB,GiB,GPUS,MODELS,LINKS,TOPOLOGIES,ALGORITHMS,RANGES,DEFAULTS,normalize,migrateSaved,weights,activeFraction,kvPerToken,kvAtContext,kvDivisor,parallelCompatible,memoryBudget,capacityOptions,positions,interconnect,communicationDetails,step,prefill,duration,estimate,demoCount};
});
