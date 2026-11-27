const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const elements=new Map(),events=new Map(),requests=[];
const ctx=vm.createContext({console,Intl,AbortController,me:{email:'a@example.invalid'},I18N:{lang:'fr',locale:'fr-FR'},setInterval:()=>1,clearInterval:()=>{},document:{hidden:false,getElementById:id=>{if(!elements.has(id))elements.set(id,{textContent:'',dataset:{},title:'',open:false});return elements.get(id)},addEventListener:(name,fn)=>events.set(name,fn)},api:(path,body,options)=>{assert.equal(path,'/usage');return new Promise(resolve=>requests.push(resolve))}});
vm.runInContext(fs.readFileSync(process.argv[2],'utf8'),ctx);
const sample=(n)=>({available:true,stale:false,total_tokens:n,input_tokens:n-10,output_tokens:10,cloud_equivalent_usd:.25,reference:{model:'Qwen3.6-35B-A3B',provider:'Frankfurt',input_per_million:.248,output_per_million:1.485,checked:'2026-11-27'}});
(async()=>{
 ctx.value=sample(1234567);vm.runInContext('renderAccountUsage(value)',ctx);assert.match(elements.get('account-total-tokens').textContent,/1\D234\D567/);assert.match(elements.get('account-cloud-cost').textContent,/0,25/);
 const old=vm.runInContext('refreshAccountUsage()',ctx);ctx.me={email:'b@example.invalid'};vm.runInContext('startAccountUsage()',ctx);requests[0](sample(99000000));await old;assert.equal(elements.get('account-total-tokens').textContent,'—');
 requests[1](sample(999));await new Promise(resolve=>setImmediate(resolve));assert.equal(elements.get('account-total-tokens').textContent,'999');
 ctx.I18N.lang='en';ctx.I18N.locale='en-GB';vm.runInContext('renderAccountUsage(accountUsageValue)',ctx);assert.equal(elements.get('account-usage-title').textContent,'Total tokens');
 ctx.me=null;vm.runInContext('stopAccountUsage()',ctx);assert.equal(elements.get('account-total-tokens').textContent,'—');assert.equal(elements.get('account-usage').open,false);
 console.log('Account usage formatting, locale, account switch and logout PASS');
})().catch(error=>{console.error(error);process.exitCode=1});
