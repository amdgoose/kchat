(()=>{
  const get=id=>document.getElementById(id);let skills=[];
  function renderSkills(){
    const query=get('capabilities-search').value.toLocaleLowerCase();const area=get('capabilities-skills');area.replaceChildren();
    const selected=skills.filter(skill=>(skill.name+' '+skill.description+' '+skill.category).toLocaleLowerCase().includes(query));
    for(const skill of selected){const item=document.createElement('article');item.className='capability-card';const title=document.createElement('strong');title.textContent=skill.name;const source=document.createElement('small');source.textContent=skill.source==='optional'?'Optionnelle officielle':'Intégrée';const body=document.createElement('p');body.textContent=skill.description;item.append(title,source,body);area.append(item);}
    if(!selected.length){const text=document.createElement('p');text.textContent='Aucune compétence ne correspond à cette recherche.';area.append(text);}
  }
  get('capabilities-open').onclick=async()=>{
    get('capabilities-dialog').showModal();get('capabilities-summary').textContent='Chargement du catalogue…';
    try{const response=await fetch('/api/capabilities',{credentials:'same-origin'});const data=await response.json();if(!response.ok)throw new Error('Le catalogue est indisponible.');
      skills=data.skills;get('capabilities-summary').textContent=data.total+' skills officielles · '+data.model+' · espace privé du compte';
      const area=get('capabilities-features');area.replaceChildren();
      for(const feature of data.features){const item=document.createElement('article');item.className='capability-card';const title=document.createElement('strong');title.textContent=feature.name;const state=document.createElement('small');state.textContent=feature.status;const body=document.createElement('p');body.textContent=feature.detail;item.append(title,state,body);area.append(item);}renderSkills();
    }catch(error){get('capabilities-summary').textContent=error.message;}
  };
  get('capabilities-close').onclick=()=>get('capabilities-dialog').close();get('capabilities-search').oninput=renderSkills;
})();
