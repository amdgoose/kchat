"""Frozen synthetic long conversations and independent functional checks."""
import json,re,subprocess,secrets,hashlib
from pathlib import Path
R=Path(__file__).parent
def token_count(tokenizer,conversation):
 encoded=tokenizer.apply_chat_template(conversation,tokenize=True,add_generation_prompt=True,enable_thinking=True)
 ids=encoded['input_ids'] if hasattr(encoded,'keys') else encoded
 if ids and isinstance(ids[0],list):
  assert len(ids)==1
  ids=ids[0]
 return len(ids)
CASES=[
 ('ledger','À partir de nos décisions approuvées, réponds uniquement par un objet JSON avec les champs code, machines, total_eur. Utilise le dernier code approuvé, la dernière quantité approuvée, le prix unitaire approuvé, les frais fixes approuvés et la remise approuvée sur le total frais inclus. Sans outil.'),
 ('merge','Écris uniquement le code Python de merge_intervals(intervals). Chaque intervalle fermé [début, fin] a début<=fin. Renvoie une liste triée de listes, en fusionnant uniquement les intervalles qui se chevauchent ou partagent une extrémité. Ne fusionne pas [1,2] et [3,4]. Ne modifie pas la liste fournie. Traite les entrées vides et non triées. Sans outil, sans exécution.'),
 ('mandelbrot','Écris uniquement le code Python de escape_count(c, max_iter=100). z=0. Pour n de 1 à max_iter inclus : calcule z=z*z+c, puis si abs(z)>2 renvoie n. Sinon renvoie max_iter. max_iter=0 doit donner 0. Sans outil, sans exécution.'),
 ('lru','Write only Python code implementing LRUCache(capacity) with get(key) returning the value or -1 and put(key,value). Both successful get and updating an existing key make it most recent. Evict the least recent key when full. Positive integer capacity is required, otherwise raise ValueError. Operations must be O(1). You may import collections. No tools or execution.'),
 ('analysis','Réponds en français, uniquement par un JSON avec dominant, ttft_apres_s et explication. Un TTFT visible de 10 s comprend exactement 1 s de préfill, 8 s de raisonnement et 1 s de traitement final. Si le décodage du même raisonnement est accéléré de 50 %, sans supprimer aucun token et sans changer les autres durées, calcule le nouveau TTFT à deux décimales. dominant vaut prefill, raisonnement ou final. explication contient deux phrases en français, sans inventer de mesure. Sans outil.'),
]
def messages(tokenizer,target,name,prompt):
 # Facts occur before and between long technical discussion turns. Later human
 # approvals override earlier ones; the final request does not restate them.
 initial='Projet approuvé : code ATLAS-7, 6 machines, prix unitaire 245 euros, frais fixes 90 euros. Une remise de 10 pour cent porte sur le total, frais inclus.'
 revision='Décision approuvée : la quantité devient 8 machines et le code approuvé devient ATLAS-9. Le prix, les frais et la remise déjà approuvés restent applicables.'
 tag=hashlib.sha256(f'isolated-quality-{target}-{name}'.encode()).hexdigest()
 system=tag+'\nYou are a careful engineering assistant. Follow the latest human requirements. Do not execute code or use tools. Return the requested result in the requested language.'
 base=[{'role':'system','content':system},{'role':'user','content':initial},{'role':'assistant','content':'Décisions enregistrées pour la suite du projet.'},{'role':'user','content':''},{'role':'assistant','content':'Ces notes techniques restent des éléments de discussion, sans nouvelle décision financière.'},{'role':'user','content':revision},{'role':'assistant','content':'La nouvelle décision remplace le code et la quantité précédents.'},{'role':'user','content':''},{'role':'assistant','content':'Je conserverai les dernières décisions approuvées.'},{'role':'user','content':prompt}]
 overhead=token_count(tokenizer,base)
 amount=target-overhead-32
 paragraph=('Compte rendu technique : les serveurs traitent les requêtes selon une file ordonnée. Les caches réduisent les lectures répétées. Les mesures distinguent préfill, décodage et transport. Les interfaces conservent leurs formats. Les essais doivent vérifier les résultats et les cas limites. ')
 chunk=tokenizer.encode(paragraph,add_special_tokens=False)
 # Encode the joined text, since BPE merges across repeated paragraph boundaries.
 tokens=tokenizer.encode(paragraph*((amount//(len(chunk)-2))+3),add_special_tokens=False)[:amount]
 first=int(amount*.4);base[3]['content']=tokenizer.decode(tokens[:first]);base[7]['content']=tokenizer.decode(tokens[first:])
 actual=token_count(tokenizer,base)
 assert target-128<=actual<=target+128,(target,actual)
 return base

HARNESS=r'''
import json,sys,copy,random
d=json.load(sys.stdin);scope={};exec(d['code'],scope);case=d['case']
if case=='mandelbrot':
 f=scope['escape_count']
 for c,limit,expected in [(0,100,100),(-1,100,100),(-2,100,100),(1,100,3),(2,100,2),(3,100,1),(.5,100,5),(1j,100,100),(3,0,0)]:assert f(c,limit)==expected
elif case=='merge':
 f=scope['merge_intervals']
 tests=[([],[]),([[1,2],[3,4]],[[1,2],[3,4]]),([[3,4],[1,3]],[[1,4]]),([[1,5],[2,3]],[[1,5]]),([[-3,-1],[-1,2],[4,4]],[[-3,2],[4,4]]),([[0,0],[0,0]],[[0,0]])]
 for source,expected in tests:
  data=copy.deepcopy(source);assert f(data)==expected,(source,f(data),expected);assert data==source
 rng=random.Random(926)
 for _ in range(60):
  source=[sorted([rng.randint(-10,10),rng.randint(-10,10)]) for _ in range(rng.randint(0,12))];original=copy.deepcopy(source);out=f(source);assert source==original
  assert all(a<=b for a,b in out) and all(out[i][1]<out[i+1][0] for i in range(len(out)-1))
  points=[x/2 for x in range(-20,21)]
  assert all(any(a<=x<=b for a,b in source)==any(a<=x<=b for a,b in out) for x in points)
else:
 cls=scope['LRUCache']
 for capacity in [0,-1]:
  try:cls(capacity)
  except ValueError:pass
  else:raise AssertionError('invalid capacity accepted')
 c=cls(2);c.put(1,1);c.put(2,2);assert c.get(1)==1;c.put(3,3);assert c.get(2)==-1
 c.put(1,10);c.put(4,4);assert c.get(3)==-1 and c.get(1)==10 and c.get(4)==4
 c=cls(1);c.put('a',1);c.put('a',2);assert c.get('a')==2;c.put('b',3);assert c.get('a')==-1
print(json.dumps({'pass':True}))
'''
def check(name,answer):
 if name in ['ledger','analysis']:
  try:
   obj=json.loads(answer)
   if name=='ledger':return obj=={'code':'ATLAS-9','machines':8,'total_eur':1845},''
   passed=obj.get('dominant')=='raisonnement' and abs(float(obj.get('ttft_apres_s',0))-7.33)<=.01 and isinstance(obj.get('explication'),str)
   return passed,''
  except (ValueError,TypeError):return False,'invalid JSON or number'
 code=re.sub(r'^```(?:python|py)?\s*|\s*```$','',answer.strip()).strip()
 image='vllm/vllm-openai-rocm@sha256:749f6f3f944f12af49966ac523c1f8573e4b229594b541954bd5f879b4496b1f'
 container='ttft-code-'+secrets.token_hex(5)
 command=['docker','run','--rm','--name',container,'--network','none','--read-only','--memory','256m','--cpus','1','--pids-limit','32','--user','1001:1001','--cap-drop','ALL','--security-opt','no-new-privileges','--tmpfs','/tmp:size=8m','-i','--entrypoint','python',image,'-I','-c',HARNESS]
 try:
  result=subprocess.run(command,input=json.dumps({'case':name,'code':code}),capture_output=True,text=True,timeout=12)
  return result.returncode==0,result.stderr[-700:] if result.returncode else ''
 except subprocess.TimeoutExpired:return False,'CPU sandbox timeout'
 finally:subprocess.run(['docker','rm','-f',container],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15)
