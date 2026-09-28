(function () {
  'use strict';
  const sdk = window.__HERMES_PLUGIN_SDK__;
  if (!sdk) return;
  const h = sdk.React.createElement;
  const {useState, useEffect} = sdk.React;
  const api = '/api/plugins/kchat-admin';
  function Page() {
    const [rows, setRows] = useState([]), [query, setQuery] = useState('');
    const [loading, setLoading] = useState(true), [busy, setBusy] = useState(false);
    const [error, setError] = useState(''), [notice, setNotice] = useState('');
    const [action, setAction] = useState(null), [confirmation, setConfirmation] = useState('');
    async function load() {
      setLoading(true); setError('');
      try { const data = await sdk.fetchJSON(api + '/accounts'); setRows(data.accounts); }
      catch (e) { setError(e.message || 'Chargement impossible.'); }
      finally { setLoading(false); }
    }
    useEffect(() => { load(); }, []);
    function choose(kind, row) { setAction({kind, row}); setConfirmation(''); setError(''); setNotice(''); }
    async function submit(e) {
      e.preventDefault(); if (busy || !action) return;
      setBusy(true); setError('');
      try {
        const data = await sdk.fetchJSON(api + '/accounts/' + encodeURIComponent(action.row.id) + '/' + action.kind, {
          method: 'POST', headers: {'Content-Type': 'application/json', 'X-KChat-Admin-Request': '1'},
          body: JSON.stringify({email: action.kind === 'delete' ? confirmation : action.row.email})
        });
        setNotice(data.message); setAction(null); await load();
      } catch (e) { setError(e.message || 'Opération impossible.'); }
      finally { setBusy(false); }
    }
    const filtered = rows.filter(r => (r.first + ' ' + r.last + ' ' + r.email + ' ' + r.phone).toLocaleLowerCase().includes(query.toLocaleLowerCase()));
    const counts = rows.reduce((n,r) => {n[r.status] = (n[r.status] || 0) + 1; return n;}, {});
    return h('section', {className: 'kca'},
      h('header', {className: 'kca-header'}, h('div', null, h('p', {className: 'kca-eyebrow'}, 'ADMINISTRATION'), h('h1', null, 'Comptes KChat'), h('p', null, 'Les utilisateurs de kchat.toure.pro, réunis au même endroit.')), h('button', {onClick: load, disabled: loading || busy}, loading ? 'Chargement…' : 'Actualiser')),
      h('div', {className: 'kca-stats'}, h('div', null, h('strong', null, counts.active || 0), ' comptes activés'), h('div', null, h('strong', null, (counts.pending || 0)+(counts.expired || 0)), ' inscriptions en attente'), h('div', null, h('strong', null, (rows.reduce((s,r)=>s+r.bytes,0)/1000000).toFixed(1)+' Mo'), ' stockés')),
      notice && h('p', {role: 'status', className: 'kca-success'}, notice),
      error && h('p', {role: 'alert', className: 'kca-error'}, error),
      h('label', {className: 'kca-search'}, 'Rechercher un compte', h('input', {type:'search',value:query,onChange:e=>setQuery(e.target.value),placeholder:'Nom, prénom, email ou téléphone…'})),
      h('div', {className: 'kca-table-wrap'}, h('table', null,
        h('thead', null, h('tr', null, ...['Utilisateur','Coordonnées','Inscription','Utilisation','Actions'].map(x=>h('th',{key:x,scope:'col'},x)))),
        h('tbody', null, ...filtered.map(r=>h('tr',{key:r.id},
          h('td',null,h('strong',null,r.first+' '+r.last),h('span',{className:'kca-badge'}, r.status==='active'?'Activé':r.status==='pending'?'À confirmer':r.status==='expired'?'Lien expiré':'Suppression à terminer')),
          h('td',null,h('div',null,r.email),h('small',null,r.phone||'Téléphone non renseigné')),
          h('td',null,r.created ? new Date(r.created*1000).toLocaleDateString('fr-FR') : 'En attente de validation'),
          h('td',null,h('div',null,r.conversations+' conversation'+(r.conversations===1?'':'s')),h('small',null,(r.bytes/1000000).toFixed(1)+' / 500 Mo')),
          h('td',{className:'kca-actions'},r.status==='active'&&h('button',{onClick:()=>choose('reset',r),disabled:busy},'Réinitialiser le mot de passe'),h('button',{className:'kca-danger',onClick:()=>choose('delete',r),disabled:busy},r.status==='deleting'?'Terminer la suppression':'Supprimer'))
        ))))),
      !loading&&!filtered.length&&h('p',{className:'kca-empty'},'Aucun compte ne correspond à cette recherche.'),
      h('p',{className:'kca-footnote'},'La suppression efface les données actives du compte. Les sauvegardes existantes suivent leur durée de conservation ; les messages déjà reçus par email ou WhatsApp restent chez leurs destinataires.'),
      action&&h('div',{className:'kca-overlay'},h('form',{className:'kca-dialog',role:'dialog','aria-modal':'true','aria-labelledby':'kca-title',onSubmit:submit},
        h('h2',{id:'kca-title'},action.kind==='delete'?'Supprimer ce compte ?':'Réinitialiser le mot de passe'),
        h('p',null,action.row.first+' '+action.row.last+' · '+action.row.email),
        action.kind==='delete'?h('div',null,h('p',null,'Cette action est définitive : profil, conversations, fichiers, index OCR/RAG, site personnel et connexions seront supprimés.'),h('label',null,'Recopie l’adresse email pour confirmer',h('input',{type:'email',autoFocus:true,required:true,value:confirmation,onChange:e=>setConfirmation(e.target.value),autoComplete:'off'}))):h('p',null,'Un lien valable 10 minutes sera envoyé à cette adresse. La personne choisira son nouveau mot de passe ; ses connexions seront fermées lorsqu’elle le modifiera.'),
        error&&h('p',{role:'alert',className:'kca-error'},error),
        h('div',{className:'kca-dialog-actions'},h('button',{type:'button',onClick:()=>setAction(null),disabled:busy},'Annuler'),h('button',{type:'submit',className:action.kind==='delete'?'kca-danger':'',disabled:busy||(action.kind==='delete'&&confirmation!==action.row.email)},busy?'En cours…':action.kind==='delete'?'Supprimer définitivement':'Envoyer le lien'))
      ))
    );
  }
  window.__HERMES_PLUGINS__.register('kchat-admin', Page);
})();
