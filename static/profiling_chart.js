(() => {
  'use strict';
  const words = {
    fr: {legend:'Comment lire le graphique',point:'Un point représente un type de noyau GPU, avec ses appels regroupés.',all:'En mode ALL, le même noyau apparaît jusqu’à quatre fois, une fois par niveau mémoire.',axes:'X : opérations par octet transféré. Y : débit de calcul pour la précision sélectionnée. Les axes sont logarithmiques.',lines:'Les lignes sont les plafonds de référence mesurés ; les couleurs identifient les niveaux mémoire.',help:'Survole un point pour le détail. Clique pour garder la fiche ouverte ; Échap ou × pour fermer. Les points sont aussi accessibles avec Tab et Entrée.',scope:'Temps cumulés instrumentés, moyennés sur les trois passes. Seules les opérations de la précision choisie sont comptées.',kernel:'Noyau',total:'Temps cumulé',mean:'Temps moyen / appel',calls:'Appels regroupés',rate:'Débit de calcul',traffic:'Trafic mémoire cumulé',bandwidth:'Débit mémoire',intensity:'Intensité arithmétique',operations:'Opérations comptées',bytes:'octets',memory:'Mémoire',close:'Fermer la fiche',pin:'Cliquer pour garder ouvert',pinned:'Fiche figée',loading:'Chargement du graphique…',error:'Le graphique ne peut pas être affiché.'},
    en: {legend:'How to read the chart',point:'Each point represents one GPU kernel type, aggregating its calls.',all:'In ALL mode, the same kernel appears up to four times, once per memory level.',axes:'X: operations per transferred byte. Y: compute throughput for the selected precision. Axes are logarithmic.',lines:'Lines show measured reference ceilings; colors identify memory levels.',help:'Hover over a point for details. Click to keep the card open; Escape or × closes it. Tab and Enter also work.',scope:'Instrumented cumulative times, averaged across three passes. Only operations of the selected precision are counted.',kernel:'Kernel',total:'Cumulative time',mean:'Mean time / call',calls:'Aggregated calls',rate:'Compute throughput',traffic:'Total memory traffic',bandwidth:'Memory throughput',intensity:'Arithmetic intensity',operations:'Counted operations',bytes:'bytes',memory:'Memory',close:'Close details',pin:'Click to keep open',pinned:'Pinned details',loading:'Loading chart…',error:'The chart could not be displayed.'},
    es: {legend:'Cómo leer el gráfico',point:'Cada punto representa un tipo de kernel GPU, agrupando sus llamadas.',all:'En ALL, el mismo kernel aparece hasta cuatro veces, una por nivel de memoria.',axes:'X: operaciones por byte transferido. Y: rendimiento de cálculo de la precisión elegida. Ejes logarítmicos.',lines:'Las líneas muestran los límites de referencia medidos; los colores indican los niveles de memoria.',help:'Pasa el ratón para ver el detalle. Haz clic para fijarlo; Escape o × lo cierra. También funcionan Tab y Entrar.',scope:'Tiempos acumulados instrumentados, promediados entre tres pasadas. Solo se cuentan operaciones de la precisión elegida.',kernel:'Kernel',total:'Tiempo acumulado',mean:'Tiempo medio / llamada',calls:'Llamadas agrupadas',rate:'Rendimiento de cálculo',traffic:'Tráfico de memoria total',bandwidth:'Rendimiento de memoria',intensity:'Intensidad aritmética',operations:'Operaciones contadas',bytes:'bytes',memory:'Memoria',close:'Cerrar detalle',pin:'Clic para fijar',pinned:'Detalle fijado',loading:'Cargando gráfico…',error:'No se puede mostrar el gráfico.'},
    de: {legend:'Diagramm lesen',point:'Jeder Punkt steht für einen GPU-Kerneltyp mit zusammengefassten Aufrufen.',all:'Bei ALL erscheint derselbe Kernel bis zu viermal, einmal je Speicherebene.',axes:'X: Operationen je übertragenem Byte. Y: Rechendurchsatz der gewählten Präzision. Logarithmische Achsen.',lines:'Die Linien zeigen gemessene Referenzgrenzen; Farben kennzeichnen Speicherebenen.',help:'Für Details über einen Punkt fahren. Klicken hält die Karte offen; Escape oder × schließt sie. Tab und Enter funktionieren ebenfalls.',scope:'Instrumentierte Gesamtzeiten, über drei Durchläufe gemittelt. Nur Operationen der gewählten Präzision werden gezählt.',kernel:'Kernel',total:'Gesamtzeit',mean:'Mittlere Zeit / Aufruf',calls:'Zusammengefasste Aufrufe',rate:'Rechendurchsatz',traffic:'Gesamter Speicherverkehr',bandwidth:'Speicherdurchsatz',intensity:'Arithmetische Intensität',operations:'Gezählte Operationen',bytes:'Bytes',memory:'Speicher',close:'Details schließen',pin:'Zum Fixieren klicken',pinned:'Fixierte Details',loading:'Diagramm wird geladen…',error:'Das Diagramm kann nicht angezeigt werden.'}
  };
  const levels = ['HBM','L2','L1','LDS'];
  const precision = ['BF16','FP16','FP32','FP64','I8'];
  const svgNS = 'http://www.w3.org/2000/svg';
  const tags = new Set(['svg','rect','g','text','path','polyline','circle','title']);
  const attrs = new Set(['xmlns','width','height','viewBox','role','aria-label','fill','font-family','font-size','x','y','d','stroke','stroke-width','points','cx','cy','r','class','data-point-index','data-memory','tabindex']);
  let serial = 0;
  const language = () => words[document.documentElement.lang] ? document.documentElement.lang : 'fr';
  const t = key => words[language()][key];
  const element = (tag, text, cls) => {const node=document.createElement(tag);if(text!=null)node.textContent=text;if(cls)node.className=cls;return node;};
  const number = (value, digits=3) => new Intl.NumberFormat(language(), {maximumFractionDigits:digits}).format(value);

  function safeSVG(text) {
    if (/<!DOCTYPE/i.test(text)) throw Error('Unexpected SVG document');
    const doc = new DOMParser().parseFromString(text, 'image/svg+xml');
    const root = doc.documentElement;
    if (root.localName!=='svg' || doc.querySelector('parsererror')) throw Error('Invalid SVG');
    // Only the server renderer's geometric/text vocabulary is allowed into the page.
    for (const node of [root, ...root.querySelectorAll('*')]) {
      if (node.namespaceURI!==svgNS || !tags.has(node.localName)) throw Error('Unexpected SVG element');
      for (const attr of node.attributes) {
        if (!attrs.has(attr.name) || (attr.namespaceURI && attr.name!=='xmlns')) throw Error('Unexpected SVG attribute');
      }
    }
    const svg = document.importNode(root, true);
    svg.querySelectorAll('title').forEach(node=>node.remove());
    svg.setAttribute('role','group');svg.classList.add('gpu-chart-svg');
    return svg;
  }

  function mount(host, report, job) {
    const legend=element('section',null,'gpu-chart-legend');
    const slot=element('div',null,'gpu-chart-canvas');
    const tip=element('div',null,'gpu-roof-tooltip');
    tip.id='gpu-roof-tooltip-'+(++serial);tip.setAttribute('role','tooltip');tip.hidden=true;
    host.classList.add('gpu-roofline-widget');host.replaceChildren(legend,slot,tip);
    let selection={gpu:0,dtype:'BF16',memory:'ALL'}, selected=null, pinned=false, hideTimer, controller, revision=0;
    const dialog=host.closest('dialog');
    function drawLegend() {
      legend.replaceChildren(element('strong',t('legend')),element('p',t('point')+' '+(selection.memory==='ALL'?t('all'):'')));
      const colors=element('div',null,'gpu-memory-legend');
      for(const level of selection.memory==='ALL'?levels:[selection.memory]) {
        const item=element('span',null,'gpu-memory-item');
        item.append(element('span',null,'gpu-memory-mark gpu-color-'+level.toLowerCase()),document.createTextNode(level));colors.append(item);
      }
      legend.append(colors,element('p',t('lines')),element('p',t('axes')),element('p',t('help')),element('p',t('scope'),'field-help'));
    }
    function hide() {
      clearTimeout(hideTimer);pinned=false;selected=null;tip.hidden=true;tip.classList.remove('is-pinned');
      slot.querySelectorAll('.is-selected').forEach(node=>{node.classList.remove('is-selected');node.removeAttribute('aria-describedby');});
    }
    function laterHide() {if(!pinned)hideTimer=setTimeout(hide,180);}
    function position(clientX,clientY) {
      const rect=host.getBoundingClientRect(), bounds=dialog?.getBoundingClientRect()||{left:0,top:0,right:innerWidth,bottom:innerHeight};
      const width=tip.offsetWidth,height=tip.offsetHeight;
      const minX=Math.max(rect.left+8,bounds.left+8,8),maxX=Math.max(minX,Math.min(rect.right,bounds.right,innerWidth)-width-8);
      const bottom=Math.min(bounds.bottom,innerHeight)-8,minY=Math.max(bounds.top+8,8),maxY=Math.max(minY,bottom-height);
      let top=clientY+16;if(top+height>bottom)top=clientY-height-16;
      tip.style.left=(Math.max(minX,Math.min(clientX+16,maxX))-rect.left)+'px';
      tip.style.top=(Math.max(minY,Math.min(top,maxY))-rect.top)+'px';
    }
    function show(node,event,pin=false) {
      if(pinned&&!pin)return;
      const index=Number(node.dataset.pointIndex),level=node.dataset.memory,p=report.full_roofline.points[index];
      if(!Number.isInteger(index)||!p||p.gpu!==Number(selection.gpu)||!levels.includes(level))return;
      const duration=p.duration_ns,count=p.ops[selection.dtype],traffic=p.traffic[level];
      if(![duration,count,traffic,p.calls].every(Number.isFinite)||duration<=0||traffic<=0||p.calls<=0)return;
      clearTimeout(hideTimer);selected={index,level};pinned=pin;
      slot.querySelectorAll('.is-selected').forEach(point=>{point.classList.remove('is-selected');point.removeAttribute('aria-describedby');});
      slot.querySelectorAll('[data-point-index="'+index+'"]').forEach(point=>point.classList.add('is-selected'));
      node.setAttribute('aria-describedby',tip.id);tip.classList.toggle('is-pinned',pinned);
      const heading=element('div',null,'gpu-tooltip-heading');heading.append(element('strong',t('kernel')));
      const close=element('button','×','icon-button');close.type='button';close.setAttribute('aria-label',t('close'));close.onclick=hide;heading.append(close);
      const code=element('code',p.name,'gpu-kernel-name');
      const meta=element('p',`GPU ${selection.gpu} · ${selection.dtype} · ${t('memory')} ${level}`,'gpu-tooltip-meta');
      const dl=element('dl'), integer=selection.dtype==='I8',op=integer?'Op':'FLOP';
      const rows=[['total_ms','total',duration/1e6,'ms',3],['mean_us','mean',duration/p.calls/1e3,'µs',3],['calls','calls',p.calls,'',0],['gops','rate',count/duration,'G'+op+'/s',3],['ops','operations',count,op,0],['bytes','traffic',traffic,t('bytes'),0],['bandwidth','bandwidth',traffic/duration,'GB/s',3],['intensity','intensity',count/traffic,op+'/'+t('bytes'),3]];
      for(const [metric,label,value,unit,digits] of rows){const term=element('dt',t(label)),valueNode=element('dd',number(value,digits)+(unit?' '+unit:''));valueNode.dataset.metric=metric;dl.append(term,valueNode);}
      tip.replaceChildren(heading,code,meta,dl,element('p',t(pinned?'pinned':'pin'),'field-help'),element('p',t('scope'),'field-help'));tip.hidden=false;
      const bounds=node.getBoundingClientRect();position(event?.clientX??bounds.left+bounds.width/2,event?.clientY??bounds.top+bounds.height/2);
    }
    function bind(svg) {
      for(const node of svg.querySelectorAll('circle[data-point-index]')) {
        node.addEventListener('pointerenter',event=>show(node,event));
        node.addEventListener('pointermove',event=>{if(!pinned&&tip.hidden)show(node,event);});
        node.addEventListener('pointerleave',laterHide);
        node.addEventListener('focus',()=>show(node));
        node.addEventListener('blur',laterHide);
        node.addEventListener('click',event=>{if(pinned&&selected?.index===Number(node.dataset.pointIndex)&&selected.level===node.dataset.memory)hide();else show(node,event,true);});
        node.addEventListener('keydown',event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();show(node,null,true);}else if(event.key==='Escape')hide();});
      }
    }
    tip.addEventListener('pointerenter',()=>clearTimeout(hideTimer));tip.addEventListener('pointerleave',laterHide);
    const escape=event=>{if(event.key==='Escape'&&!tip.hidden){event.preventDefault();event.stopPropagation();hide();}};
    host.addEventListener('keydown',escape,true);
    const scroll=event=>{if(tip.contains(event.target)||tip.hidden||!selected)return;const node=slot.querySelector('[data-point-index="'+selected.index+'"][data-memory="'+selected.level+'"]');if(node){const rect=node.getBoundingClientRect();position(rect.left+rect.width/2,rect.top+rect.height/2);}};dialog?.addEventListener('scroll',scroll,true);window.addEventListener('resize',hide);
    return {
      async render(gpu,dtype,memory) {
        selection={gpu:Number(gpu),dtype,memory};hide();drawLegend();controller?.abort();controller=new AbortController();const current=++revision;
        if(![0,1].includes(selection.gpu)||!precision.includes(dtype)||!['ALL',...levels].includes(memory))return;
        slot.replaceChildren(element('p',t('loading')));
        try {
          const response=await fetch(`/api/profiling/jobs/${encodeURIComponent(job)}/roofline?gpu=${selection.gpu}&dtype=${dtype}&memory=${memory}`,{credentials:'same-origin',signal:controller.signal});
          if(!response.ok)throw Error('Chart unavailable');const svg=safeSVG(await response.text());
          if(current!==revision||!host.isConnected)return;slot.replaceChildren(svg);bind(svg);
        }catch(error){if(error.name!=='AbortError'&&current===revision)slot.replaceChildren(element('p',t('error'),'gpu-error'));}
      },
      relabel(){hide();drawLegend();},hide,
      destroy(){hide();controller?.abort();revision++;dialog?.removeEventListener('scroll',scroll,true);window.removeEventListener('resize',hide);}
    };
  }
  window.KChatRoofline={mount};
})();
