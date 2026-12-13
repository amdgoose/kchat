const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const ctx=vm.createContext({atob});
vm.runInContext(fs.readFileSync(__dirname+'/../static/vendor/markdown-it.min.js','utf8'),ctx);
vm.runInContext(fs.readFileSync(__dirname+'/../static/app.js','utf8').split('async function api')[0],ctx);
const render=value=>ctx.markdown(value);
const sample=`Voici le comparatif.

| Spécification | **Modèle A** | **Modèle B** | **Modèle C** |
| :--- | ---: | :---: | --- |
| Mémoire | 192 Go | 256 Go | 288 Go |
| Bande passante | 5,3 To/s | 6,0 To/s | 8,0 To/s |

### Détails
* **Modèle A** : premier point.
* **Modèle B** : deuxième point.

1. Premier
2. Second`;
const html=render(sample);
assert.equal((html.match(/<table>/g)||[]).length,1);
assert.equal((html.match(/<th\b/g)||[]).length,4);
assert.equal((html.match(/<td\b/g)||[]).length,8);
assert.match(html,/text-align:right/);assert.match(html,/text-align:center/);
assert.match(html,/<h3>Détails<\/h3>\s*<ul>/);assert.match(html,/<ol>/);
assert.doesNotMatch(html,/<h3>[\s\S]*<li>[\s\S]*<\/h3>/);
assert.match(render('```md\n| A | B |\n|---|---|\n| 1 | 2 |\n```'),/<pre><code/);
assert.doesNotMatch(render('```md\n| A | B |\n|---|---|\n```'),/<table>/);
assert.match(render('| A | B |\n|---|---|\n| a\\|b | **fort** |'),/a\|b/);
for(const input of ['<script>alert(1)</script>','[x](javascript:alert%281%29)','[x](data:text/html,evil)','![x](https://tracker.invalid/x)','<img src=x onerror=alert(1)>','[x](file:///etc/passwd)']){
 const result=render(input);assert.doesNotMatch(result,/<script|<img|href="(?:javascript|data|file):/i);
}
assert.match(render('[site](https://example.com)'),/rel="noopener noreferrer"/);
for(const media of [
 '![Vidéo du chien courant](kchat://attachment/'+ 'f'.repeat(48) +'?mime=video/mp4))',
 '![Image](KCHAT://attachment/'+ 'a'.repeat(48) +'?mime=image/png)',
 'kchat://attachment/'+ 'b'.repeat(48) +'?mime=video/mp4',
 '[Télécharger](kchat://attachment/'+ 'c'.repeat(48) +'?mime=application/pdf)'
]){
 const text='Voici ton média :\n\n'+media+'\n\nBonne journée !';
 const result=render(text);
 assert.doesNotMatch(result,/kchat:|attachment\/|!\[|mime=|\?mime/i);
 assert.match(result,/Voici ton média/);assert.match(result,/Bonne journée/);
 for(let i=0;i<=text.length;i++)assert.doesNotMatch(render(text.slice(0,i)),/kchat:/i);
}
for(let i=0;i<=sample.length;i++)assert.equal(typeof render(sample.slice(0,i)),'string');
console.log('PASS: tables, alignment, headings/lists, code, escaped pipes, safe links/HTML, every streaming prefix.');
