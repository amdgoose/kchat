// DOM-free regression test for the production drop/paste/upload wiring.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const nodes = new Map(), calls = [], intervals = [];let serverSessions=[], feedbackMessages=[];
function element(id='') {
  return {id,hidden:true,value:'',disabled:false,children:[],listeners:{},dataset:{},
    classList:{toggle(){},add(){},remove(){}},append(...children){this.children.push(...children)},
    replaceChildren(){this.children=[]},after(){},focus(){},setAttribute(){},addEventListener(name,fn){this.listeners[name]=fn},showModal(){this.open=true},close(){this.open=false},
    get elements(){return new Proxy({}, {get:(_,name)=>node('field-'+String(name))})}};
}
function node(id){if(!nodes.has(id))nodes.set(id,element(id));return nodes.get(id)}
const context=vm.createContext({
  atob,
  document:{getElementById:node,createElement:()=>element(),querySelectorAll:()=>[],addEventListener(){}},
  fetch:async(url,options)=>{
    calls.push({url,options});
    if(url==='/api/sessions')return {ok:true,json:async()=>serverSessions};
    if(url==='/api/sessions/feedback-session/native-progress') {
      return {ok:true,json:async()=>({latest_message_id:feedbackMessages.at(-1).id,active:false,phase:'',project:null})};
    }
    if(url==='/api/sessions/feedback-session') {
      return {ok:true,json:async()=>({id:'feedback-session',title:'Feedback',messages:feedbackMessages,stats:{}})};
    }
    if(url.endsWith('/delete')) {
      serverSessions=[];
      return {ok:true,json:async()=>({ok:true})};
    }
    return {ok:true,json:async()=>({id:'fixture123',name:'note.txt',mime:'text/plain',size:14})};
  },
  console,URLSearchParams,TextDecoder,setTimeout,clearTimeout,setInterval:(callback,delay)=>{intervals.push({callback,delay});return intervals.length},clearInterval(){},navigator:{},history:{},location:{hash:''}
});
const source=fs.readFileSync(__dirname+'/../static/app.js','utf8').split('const hash=new URLSearchParams')[0];
vm.runInContext(fs.readFileSync(__dirname+'/../static/vendor/markdown-it.min.js','utf8'),context);
vm.runInContext(source,context);
async function run(){
  vm.runInContext("stats({context_used:32768,context_limit:131072,total_tokens:999999})",context);
  assert.match(node('context-label').textContent,/25 %/);
  assert.equal(node('context-meter').value,32768);
  assert.equal(node('context-meter').max,131072);
  vm.runInContext("stats({context_used:null,context_limit:131072})",context);
  assert.equal(node('context-meter').hidden,true);
  assert.doesNotMatch(node('context-label').textContent,/NaN|0 %/);
  vm.runInContext("stats({context_used:0,context_limit:131072})",context);
  assert.match(node('context-label').textContent,/0 %/);
  vm.runInContext("stats({context_used:140000,context_limit:131072})",context);
  assert.equal(node('context-status').dataset.pressure,'high');
  assert.equal(node('context-meter').value,131072);
  const drop=node('dropzone').listeners.drop;
  let prevented=false;
  const fixture={name:'note.txt',size:14};
  drop({preventDefault(){prevented=true},dataTransfer:{files:[fixture],getData(){return ''}}});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(prevented,true);
  assert.equal(calls[0].url,'/api/files?name=note.txt');
  assert.equal(calls[0].options.body,fixture);
  assert.equal(calls[0].options.headers['X-KChat-Request'],'1');
  assert.equal(node('attachments').children.length,1);
  assert.equal(node('drop-overlay').hidden,true);
  drop({preventDefault(){},dataTransfer:{files:[],getData(){return 'Texte déposé'}}});
  assert.equal(node('prompt').value,'Texte déposé');
  const before=calls.length;
  drop({preventDefault(){},dataTransfer:{files:[{name:'oversize.txt',size:21*1024*1024}],getData(){return ''}}});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(calls.length,before);
  assert.match(node('chat-error').textContent,/20 Mo/);
  vm.runInContext("showAuth('register'); $('auth-form').elements.whatsapp.checked=true; showAuth('login')",context);
  assert.equal(node('field-phone').required,false);
  serverSessions=[{id:'delete-test',title:'Conversation à supprimer',updated:1}];
  await context.refreshSessions();
  const trash=node('session-list').children[1].children[1];
  const beforeDelete=calls.length;trash.onclick();
  assert.equal(node('delete-session-dialog').open,true);
  assert.equal(node('delete-session-name').textContent,'Conversation à supprimer');
  node('delete-session-cancel').onclick();assert.equal(calls.length,beforeDelete);
  vm.runInContext("current='delete-test'",context);
  trash.onclick();await node('delete-session-confirm').onclick();
  assert.equal(calls.filter(c=>c.url==='/api/sessions/delete-test/delete').length,1);
  assert.equal(node('delete-session-dialog').open,false);
  assert.equal(vm.runInContext('current',context),null);
  const raw='Voici ta vidéo :\n![Vidéo](kchat://attachment/'+ 'f'.repeat(48) +'?mime=video/mp4)';
  const rendered=context.addMessage('assistant',raw,[
    {id:'video-owned',name:'clip.mp4',mime:'video/mp4'},
    {id:'image-owned',name:'photo.png',mime:'image/png'}
  ]);
  assert.match(rendered.text.innerHTML,/Voici ta vidéo/);
  assert.doesNotMatch(rendered.text.innerHTML,/kchat:|attachment\/|mime=/);
  assert.equal(rendered.media.children.length,2);
  assert.equal(rendered.media.children[0].src,'/api/files/video-owned');
  assert.equal(rendered.media.children[0].controls,true);
  assert.equal(rendered.media.children[1].children[0].src,'/api/files/image-owned');
  // The 5s background refresh must preserve controls and the saved vote when
  // it replaces a streamed answer, including later native background results.
  context.productAnswerControls=(message,record)=>{
    const controls=element();controls.feedback=record.feedback;controls.messageId=record.id;
    message.article.append(controls);
  };
  feedbackMessages=[{id:1,role:'user',content:'Question',files:[]},
    {id:2,role:'assistant',content:'**Réponse formatée**',files:[],feedback:{vote:-1,reason:'slow'}}];
  vm.runInContext("me={first:'Test'};current='feedback-session';nativeCursor=0",context);
  const poll=intervals.find(interval=>interval.delay===5000).callback;
  await poll();
  let saved=node('messages').children[1];
  assert.match(saved.children[1].innerHTML,/<strong>Réponse formatée<\/strong>/);
  assert.equal(saved.children.at(-1).messageId,2);
  assert.equal(saved.children.at(-1).feedback.vote,-1);
  await poll();
  assert.equal(node('messages').children[1],saved,'An unchanged response must keep its existing controls');
  feedbackMessages.push({id:3,role:'assistant',content:'Résultat en arrière-plan',files:[]});
  await poll();
  assert.equal(node('messages').children[1].children.at(-1).messageId,2);
  assert.equal(node('messages').children[2].children.at(-1).messageId,3);
  await context.openSession('feedback-session');
  assert.equal(node('messages').children[1].children.at(-1).feedback.vote,-1);
  assert.equal(node('messages').children[2].children.at(-1).messageId,3);
  console.log('PASS: file drop uses authenticated upload and preview; text drop; oversized-file rejection; hidden-field validation.');
  console.log('PASS: feedback controls and saved votes survive the background refresh and history rendering.');
}
run().catch(error=>{console.error(error);process.exitCode=1});
