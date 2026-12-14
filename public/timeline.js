(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const palettes = { blue: ['#dbeafe','#93c5fd','#3b82f6','#1d4ed8','#172554'],
    green: ['#dcfce7','#86efac','#22c55e','#15803d','#14532d'],
    orange: ['#ffedd5','#fdba74','#f97316','#c2410c','#7c2d12'] };
  const diverging = ['#b91c1c','#fca5a5','#f8fafc','#93c5fd','#1d4ed8'];
  const signed = new Set(['natural_growth','migration_growth']);
  const compatibleFlow = new Set(['births','deaths','natural_growth','migration_growth']);
  const compatible = (a,b) => a===b || (compatibleFlow.has(a)&&compatibleFlow.has(b));
  const state = { region:'rostov', indicator:'population_avg', indicatorB:'population_avg', year:null, yearB:null,
    catalog:null, data:null, dataB:null, geometry:null, mapA:null, mapB:null, compare:false, playing:null,
    selected:[], chart:null, abort:null, request:0, compareAbort:null, compareRequest:0,
    catalogCache:new Map(), seriesCache:new Map(),
    assignment:null, returnUrl:null, syncLock:false, mobileMap:'a' };
  let active = false;
  let initialized = false;
  let params = new URLSearchParams(location.search);
  state.returnUrl = params.get('return') || null;
  const pageAbort = new AbortController();
  let themeObserver = null;
  const validRegion = (v) => ['rostov','krasnodar'].includes(v);
  const finite = (v) => typeof v === 'number' && Number.isFinite(v) ? v : null;
  const fmt = (v) => finite(v) === null ? 'Нет данных' : new Intl.NumberFormat('ru-RU', {maximumFractionDigits:state.data?.metadata?.precision??2}).format(v);
  const municipalityWord = (n) => n%10===1&&n%100!==11?'муниципалитет':n%10>=2&&n%10<=4&&(n%100<12||n%100>14)?'муниципалитета':'муниципалитетов';
  const note = (text, error=false) => { $('tl-status').textContent=text; $('tl-status').classList.toggle('error',error); };
  const url = (path, values) => `${path}?${new URLSearchParams(values)}`;
  async function fetchJson(path, signal) { const r=await fetch(path,{signal,credentials:'same-origin'}); if(!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); }
  function stop() { if(state.playing) clearInterval(state.playing); state.playing=null; $('tl-play').textContent='▶'; }
  function years(data) { return data?.years || []; }
  function validYear(data, candidate) { const list=years(data); return list.includes(Number(candidate)) ? Number(candidate) : list.at(-1); }
  function optionList(select, values, current, labels) { select.replaceChildren(); values.forEach(v=>select.add(new Option(labels?.[v] || String(v),String(v)))); if(current!=null) select.value=String(current); }
  function change(a,b,key) { if(finite(a)===null||finite(b)===null) return {absolute:null,relative:null};
    return {absolute:b-a,relative:a>0&&!signed.has(key)?100*(b-a)/a:null}; }
  function breaks(values,method) { const x=values.filter(v=>finite(v)!==null).sort((a,b)=>a-b); if(!x.length)return [];
    if(x[0]===x.at(-1))return [x[0],x[0]];
    if(method==='equal')return Array.from({length:6},(_,i)=>x[0]+(x.at(-1)-x[0])*i/5);
    return Array.from({length:6},(_,i)=>{const p=(x.length-1)*i/5,j=Math.floor(p),w=p-j;return x[j]*(1-w)+x[Math.min(j+1,x.length-1)]*w;}); }
  function classification(data,year,mode) { const key=data.indicator, values=data.territories.map(t=>metric(t,data,year,mode));
    if(signed.has(key)||mode!=='value') { const m=Math.max(1,...values.filter(v=>finite(v)!==null).map(Math.abs));return {signed:true,limits:[-m,-m/2,0,m/2,m],colors:diverging}; }
    const pooled=$('tl-scale').value==='fixed' ? data.territories.flatMap(t=>data.years.map(y=>t.series[String(y)])) : values;
    return {signed:false,limits:breaks(pooled,$('tl-method').value),colors:palettes[$('tl-palette').value]}; }
  function metric(t,data,year,mode) { if(mode==='value')return t.series[String(year)]??null;
    const a=t.series[$('tl-year-a').value],b=t.series[$('tl-year-end').value];return change(a,b,data.indicator)[mode]; }
  function bucket(v,c) { if(finite(v)===null)return -2;if(v===0)return -1;
    if(c.signed){const m=Math.max(Math.abs(c.limits[0]),Math.abs(c.limits.at(-1)));return v<0?(v< -m/2?0:1):(v<m/2?3:4);}
    if(c.limits.length<2)return -2;return Math.min(4,c.limits.findIndex((edge,i)=>i>0&&v<=edge)-1<0?4:c.limits.findIndex((edge,i)=>i>0&&v<=edge)-1); }
  function style() { const dark=document.documentElement.dataset.theme==='dark';
    const source=(theme)=>({type:'raster',tiles:[`https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/${theme}/MapServer/tile/{z}/{y}/{x}`],tileSize:256,
      attribution:'© <a href="https://www.esri.com/">Esri</a> · геометрия © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'});
    return {version:8,sources:{light:source('World_Light_Gray_Base'),dark:source('World_Dark_Gray_Base')},
      layers:[{id:'base-light',type:'raster',source:'light',layout:{visibility:dark?'none':'visible'}},
        {id:'base-dark',type:'raster',source:'dark',layout:{visibility:dark?'visible':'none'}}]}; }
  function featureCollection() { return {type:'FeatureCollection',features:state.geometry.features.filter(f=>!f.geometry_error&&f.oktmo&&f.geojson)
    .map(f=>({type:'Feature',id:f.oktmo,properties:{oktmo:f.oktmo,name:f.name},geometry:f.geojson}))}; }
  function createMap(which) { const id=which==='a'?'tl-map-a':'tl-map-b'; const map=new maplibregl.Map({container:id,style:style(),center:[40,47],zoom:6,
    preserveDrawingBuffer:true,attributionControl:true}); map.addControl(new maplibregl.NavigationControl(),'top-right');
    map.on('load',()=>{map.addSource('municipal',{type:'geojson',data:featureCollection(),promoteId:'oktmo'});
      map.addLayer({id:'municipal-fill',type:'fill',source:'municipal',paint:{'fill-color':['match',['feature-state','bucket'],
        -2,'#9ca3af',-1,'#facc15',0,'#b91c1c',1,'#fca5a5',2,'#f8fafc',3,'#93c5fd',4,'#1d4ed8','#9ca3af'],
        'fill-opacity':0.75}});
      map.addLayer({id:'municipal-line',type:'line',source:'municipal',paint:{'line-color':'#334155','line-width':0.6}});
      map.on('click','municipal-fill',e=>{const oktmo=e.features?.[0]?.properties?.oktmo;if(oktmo)selectTerritory(oktmo);});
      map.on('mouseenter','municipal-fill',()=>map.getCanvas().style.cursor='pointer');
      map.on('mouseleave','municipal-fill',()=>map.getCanvas().style.cursor='');
      const b=state.geometry.bounds; if(b?.length===2)map.fitBounds([[b[0][1],b[0][0]],[b[1][1],b[1][0]]],{padding:25,duration:0});
      renderMap(which);
    });
    map.on('move',()=>{if(!state.compare||!$('tl-sync').checked||state.syncLock)return;
      const peer=which==='a'?state.mapB:state.mapA;if(!peer)return;state.syncLock=true;
      peer.jumpTo({center:map.getCenter(),zoom:map.getZoom(),bearing:map.getBearing(),pitch:map.getPitch()});state.syncLock=false;});
    map.on('moveend',()=>{const center=map.getCenter();$(id).dataset.center=`${center.lng.toFixed(5)},${center.lat.toFixed(5)},${map.getZoom().toFixed(3)}`;});
    return map; }
  function paintFor(c) { return ['match',['feature-state','bucket'],-2,'#9ca3af',-1,'#facc15',
    0,c.colors[0],1,c.colors[1],2,c.colors[2],3,c.colors[3],4,c.colors[4],'#9ca3af']; }
  function renderMap(which) { const map=which==='a'?state.mapA:state.mapB, data=which==='a'?state.data:state.dataB;
    const year=which==='a'?state.year:state.yearB;if(!map?.getSource('municipal')||!data||!year)return;
    const mode=which==='a'?$('tl-view').value:'value', c=classification(data,year,mode);
    map.setPaintProperty('municipal-fill','fill-color',paintFor(c));
    data.territories.forEach(t=>map.setFeatureState({source:'municipal',id:t.oktmo},{bucket:bucket(metric(t,data,year,mode),c)}));
    if(which==='a'){drawLegend(c,data,mode);$('tl-label-a').textContent=`${year} · ${data.metadata.unit||''}`;}
    else $('tl-label-b').textContent=`${year} · ${data.metadata.unit||''}`;
  }
  function drawLegend(c,data,mode) { const box=$('tl-legend');box.replaceChildren();const title=document.createElement('strong');
    title.textContent=`${data.metadata.name} · ${mode==='relative'?'%':data.metadata.unit||''}`;box.append(title);
    c.colors.forEach((color,i)=>{if(c.signed&&i===2)return;const row=document.createElement('div'),sw=document.createElement('span');sw.className='tl-swatch';sw.style.background=color;
      const label=c.signed ? ['Сильное снижение','Снижение','Ноль','Рост','Сильный рост'][i] :
        `${fmt(c.limits[i]??null)} — ${fmt(c.limits[i+1]??null)}`;row.append(sw,document.createTextNode(label));box.append(row);});
    for(const [color,label] of [['#facc15','Ровно 0'],['#9ca3af','Нет данных']]){const row=document.createElement('div'),sw=document.createElement('span');sw.className='tl-swatch';sw.style.background=color;row.append(sw,document.createTextNode(label));box.append(row);}
    const p=document.createElement('p');p.textContent=`${$('tl-method').selectedOptions[0].textContent}; ${$('tl-scale').selectedOptions[0].textContent}. Современные границы.`;box.append(p); }
  function selectedData() { return state.data?.territories.filter(t=>state.selected.includes(t.oktmo))||[]; }
  function selectTerritory(oktmo) { const idx=state.selected.indexOf(oktmo);if(idx>=0)state.selected.splice(idx,1);else if(state.selected.length<5)state.selected.push(oktmo);
    else {note('Можно сравнить не более пяти муниципалитетов.',true);return;}renderAnalysis();updateUrl(); }
  function renderAnalysis() { if(!state.data)return;const data=state.data, mode=$('tl-view').value, y=state.year;
    const field=$('tl-rank').value;
    const current=data.territories.filter(t=>finite(metric(t,data,y,field))!==null);
    current.sort((a,b)=>metric(b,data,y,field)-metric(a,data,y,field));
    $('tl-ranking').replaceChildren(...current.slice(0,10).map(t=>{const li=document.createElement('li');li.textContent=`${t.name}: ${fmt(metric(t,data,y,field))}`;return li;}));
    $('tl-coverage').textContent=`${data.coverage[String(y)]??0} из ${data.total} МО · ${y} · ${data.metadata.unit||''}${data.metadata.is_nominal?' · номинальные значения':''}`;
    const chosen=selectedData();$('tl-selection').textContent=chosen.length?chosen.map(t=>t.name).join(' · '):'Выберите до пяти муниципалитетов на карте.';
    const list=$('tl-selected-list');list.replaceChildren(...chosen.map(t=>{const b=document.createElement('button');b.textContent=`${t.name} ×`;b.onclick=()=>selectTerritory(t.oktmo);return b;}));
    const first=chosen[0];$('tl-passport').hidden=!first;if(first)$('tl-passport').href=`/map/${state.region}?passport=${encodeURIComponent(first.oktmo)}`;
    const wsCtx=window.GeoAtlasWorkspace?.context;
    if(wsCtx){
      const ctxObj={version:params.get('version')||(data.metadata.imported ? data.metadata.dataset_version : null),region:state.region,indicator:state.indicator,year:state.year,oktmo:first?.oktmo||''};
      const stHref=wsCtx.buildUrl('/studio',{...ctxObj,source:'history'});
      const anHref=wsCtx.buildUrl('/analytics',{...ctxObj,tab:'historical'});
      const labHref=wsCtx.buildUrl('/laboratory',{...ctxObj,layer:'stats'});
      if($('tl-studio'))$('tl-studio').href=stHref;
      if($('tl-top-studio'))$('tl-top-studio').href=stHref;
      if($('tl-analytics'))$('tl-analytics').href=anHref;
      if($('tl-top-analytics'))$('tl-top-analytics').href=anHref;
      if($('tl-laboratory'))$('tl-laboratory').href=labHref;
      if($('tl-top-laboratory'))$('tl-top-laboratory').href=labHref;
    }
    const table=$('tl-change-table').querySelector('tbody');table.replaceChildren();
    (chosen.length?chosen:current.slice(0,10)).forEach(t=>{const a=t.series[$('tl-year-a').value],b=t.series[$('tl-year-end').value],delta=change(a,b,data.indicator);
      const row=document.createElement('tr');for(const value of [t.name,fmt(a),fmt(b),fmt(delta.absolute),fmt(delta.relative)]){
        const cell=document.createElement('td');cell.textContent=value;row.append(cell);}table.append(row);});
    $('tl-metrics').textContent=first?`${first.name} · ОКТМО ${first.oktmo} · ${y}: ${fmt(first.series[String(y)])} ${data.metadata.unit||''}. Минимум: ${fmt(Math.min(...Object.values(first.series).filter(v=>finite(v)!==null)))}; максимум: ${fmt(Math.max(...Object.values(first.series).filter(v=>finite(v)!==null)))}. Изменение ${$('tl-year-a').value}–${$('tl-year-end').value}: ${fmt(change(first.series[$('tl-year-a').value],first.series[$('tl-year-end').value],data.indicator).absolute)}.`:'';
    $('tl-source').textContent=`Источник: ${data.metadata.imported?data.metadata.attribution+' · № '+data.metadata.dataset_version+' · ':''}${data.metadata.source_url||data.dataset.catalog_url||'БДМО Росстата'}. Полнота выбранного ряда: ${first?Object.values(first.series).filter(v=>finite(v)!==null).length+'/'+data.years.length:'—'}. ${data.quality_note||''}`;
    if(state.chart)state.chart.destroy();
    const chartDatasets = chosen.map((t,i)=>({label:t.name,data:data.years.map(y=>t.series[String(y)]),borderColor:['#2563eb','#dc2626','#16a34a','#9333ea','#d97706'][i],spanGaps:false,tension:0.15}));
    state.chart=new Chart($('tl-chart'),{type:'line',data:{labels:data.years,
      datasets:chartDatasets},
      options:{responsive:true,maintainAspectRatio:false,animation:false,plugins:{legend:{display:chosen.length>0}},scales:{y:{title:{display:true,text:data.metadata.unit||''}}}}});
    window.GeoAtlasWorkspace?.attachChartDataTable(
      $('tl-chart'),
      `Исторический ряд: ${data.metadata.name}${data.metadata.unit ? ` (${data.metadata.unit})` : ''}`,
      data.years,
      chosen.map(t=>({label:t.name,data:data.years.map(y=>t.series[String(y)] ?? null)})),
      {labelHeader:'Год'}
    ); }
  function updateUrl() { if (!active) return; const p=new URLSearchParams({region:state.region,indicator:state.indicator,year:String(state.year),
    year_a:$('tl-year-a').value,year_end:$('tl-year-end').value});
    if(params.has('version'))p.set('version',params.get('version'));
    if(state.selected[0])p.set('oktmo',state.selected[0]);if(state.compare){p.set('compare','1');p.set('indicator_b',state.indicatorB);p.set('year_b',String(state.yearB));}
    if(state.assignment)p.set('assignment',state.assignment.id);if(state.returnUrl)p.set('return',state.returnUrl);params=p;
    const path = location.pathname === '/timeline' ? '/timeline' : '/analytics';
    if(path === '/analytics') p.set('tab','timeline');
    history.replaceState(null,'',path+'?'+p);
    if(window.GeoAtlasWorkspace){
      window.GeoAtlasWorkspace.state.save('timeline',{region:state.region,indicator:state.indicator});
      if(!state.assignment && !params.has('version') && window.GeoAtlasWorkspace.context){
        const first=selectedData()[0];
        window.GeoAtlasWorkspace.context.save({
          region:state.region,indicator:state.indicator,year:state.year,oktmo:first?.oktmo||'',
          module:'timeline',label:first?.name||state.data?.metadata?.name||'',path:`/timeline?${p}`
        });
      }
    } }
  function updateYear(year) {state.year=validYear(state.data,year);$('tl-year').value=String(state.year);$('tl-year-range').value=String(state.data.years.indexOf(state.year));
    renderMap('a');renderAnalysis();updateUrl();}
  function step(direction) {const list=years(state.data),i=list.indexOf(state.year),next=i+direction;
    if(next>=list.length){if($('tl-repeat').checked)updateYear(list[0]);else stop();}else if(next<0)updateYear(list[0]);else updateYear(list[next]);}
  function play() {if(state.playing){stop();return;}if(!state.data)return;$('tl-play').textContent='⏸';state.playing=setInterval(()=>step(1),Number($('tl-speed').value));}
  const pinned = () => params.has('version') ? {version:params.get('version')} : {};
  async function loadSeries(indicator,signal) {const key=`${state.region}:${indicator}:${params.get('version')||''}`;if(!state.seriesCache.has(key))state.seriesCache.set(key,await fetchJson(url('/api/timeline/series',{region:state.region,indicator,...pinned()}),signal));return state.seriesCache.get(key);}
  async function load(region, indicator) {stop();state.abort?.abort();const controller=new AbortController();state.abort=controller;const token=++state.request;
    state.region=region;state.indicator=indicator;note('Загрузка рядов и геометрии…');try{
      const catalog=state.catalogCache.has(region)?state.catalogCache.get(region):await fetchJson(url('/api/timeline/catalog',{region,...pinned()}),controller.signal);
      if(token!==state.request)return;state.catalogCache.set(region,catalog);state.catalog=catalog;
      for(const i of catalog.indicators) if(i.id.startsWith('stat_')) {
        if(i.signed) signed.add(i.id); else signed.delete(i.id);
      }
      if(!catalog.indicators.some(i=>i.id===indicator)){
        if(params.has('version'))throw Error('Эта версия показателя недоступна на текущих границах');
        indicator=state.indicator='population_avg';
      }
      optionList($('tl-indicator'),catalog.indicators.map(i=>i.id),indicator,Object.fromEntries(catalog.indicators.map(i=>[i.id,i.name])));
      const comparable=catalog.indicators.filter(i=>compatible(indicator,i.id));
      if(!comparable.some(i=>i.id===state.indicatorB))state.indicatorB=indicator;
      optionList($('tl-indicator-b'),comparable.map(i=>i.id),state.indicatorB,Object.fromEntries(comparable.map(i=>[i.id,i.name])));
      const [data,geometry]=await Promise.all([loadSeries(indicator,controller.signal),window.territoryGeometry(region)]);
      if(token!==state.request)return;state.data=data;state.geometry=geometry;
      window.GeoAtlasTelemetry?.open(`timeline:${region}`);
      state.year=validYear(data,params.get('year')||state.year);optionList($('tl-year'),data.years,state.year);
      for(const id of ['tl-view','tl-rank']){const option=$(id).querySelector('option[value="relative"]');option.disabled=signed.has(indicator);
        if(option.disabled&&$(id).value==='relative')$(id).value='value';}
      optionList($('tl-year-a'),data.years,params.has('year_a')?validYear(data,params.get('year_a')):data.years[0]);
      optionList($('tl-year-end'),data.years,params.has('year_end')?validYear(data,params.get('year_end')):data.years.at(-1));$('tl-year-range').max=String(data.years.length-1);
      state.selected=params.get('oktmo')&&data.territories.some(t=>t.oktmo===params.get('oktmo'))?[params.get('oktmo')]:[];
      state.mapA?.remove();state.mapB?.remove();state.mapB=null;state.mapA=createMap('a');
      updateYear(state.year);if(state.compare)await showComparison();note(`${data.total} ${municipalityWord(data.total)} · ${data.years.length} доступных лет.`);
    }catch(error){if(error.name!=='AbortError')note(`Не удалось загрузить данные: ${error.message}`,true);}}
  async function showComparison() {if(!state.compare)return;const indicator=$('tl-indicator-b').value||state.indicator;state.indicatorB=indicator;
    state.compareAbort?.abort();const controller=new AbortController();state.compareAbort=controller;const token=++state.compareRequest;
    try{state.dataB=await loadSeries(indicator,controller.signal);if(token!==state.compareRequest)return;
      state.yearB=validYear(state.dataB,params.get('year_b')||state.yearB);
      optionList($('tl-year-b'),state.dataB.years,state.yearB);$('tl-secondary').hidden=false;$('tl-compare-controls').hidden=false;
      $('tl-maps').classList.add('compare');$('tl-maps').classList.toggle('swipe',$('tl-layout').value==='swipe');
      $('tl-swipe-divider').hidden=$('tl-layout').value!=='swipe';$('tl-map-a').parentElement.classList.toggle('mobile-active',state.mobileMap==='a');
      $('tl-map-b').parentElement.classList.toggle('mobile-active',state.mobileMap==='b');
      if(!state.mapB)state.mapB=createMap('b');else renderMap('b');setTimeout(()=>{state.mapA?.resize();state.mapB?.resize();},60);updateUrl();
    }catch(error){if(error.name!=='AbortError')note(error.message,true);}}
  function hideComparison(){state.compare=false;state.mapB?.remove();state.mapB=null;$('tl-secondary').hidden=true;$('tl-compare-controls').hidden=true;
    $('tl-maps').classList.remove('compare','swipe');$('tl-swipe-divider').hidden=true;state.mapA?.resize();updateUrl();}
  async function educationContext(){const id=params.get('assignment');if(!id)return;try{const result=await fetchJson(`/api/education/assignments/${encodeURIComponent(id)}`);
    const assignment=result.assignment,spec=assignment.specification,context=spec.initial_settings?.timeline;if(!context)return;
    if(context.datasetVersion)params.set('version',context.datasetVersion);
    state.assignment={id,title:spec.title};params.set('region',spec.region);params.set('indicator',context.indicator||'population_avg');
    $('tl-save').textContent='Сохранить и отправить исследование';note(`Учебное задание: ${spec.title}`);
  }catch(error){note(`Контекст задания недоступен: ${error.message}`,true);
    window.GeoAtlasWorkspace?.showContextBanner($('tl-ctx-banner'),{code:'assignment_unavailable',severity:'error',title:'Контекст учебного задания недоступен',message:error.message,actions:[{label:'← Вернуться в кабинет',href:'/education'}]});}}
  async function saveResearch(){if(!state.data)return;const data=state.data;
    const start=$('tl-year-a').value,end=$('tl-year-end').value;
    const observations=data.territories.map(t=>({oktmo:t.oktmo,name:t.name,value:t.series[String(state.year)]??null,
      start:t.series[start]??null,end:t.series[end]??null,...change(t.series[start],t.series[end],data.indicator)}));
    const snapshot={region:state.region,center:state.mapA?[state.mapA.getCenter().lng,state.mapA.getCenter().lat]:null,
      zoom:state.mapA?.getZoom()||6,layers:[],objects:[],timelineAnalysis:{indicator:state.indicator,year:state.year,
      year_a:Number(start),year_b:Number(end),selected:state.selected,unit:data.metadata.unit,
      method:$('tl-method').value,scale:$('tl-scale').value,palette:$('tl-palette').value,
      classification:classification(data,state.year,$('tl-view').value).limits,
      comparison:state.compare?{indicator:state.indicatorB,year:state.yearB}:null,
      coverage:data.coverage[String(state.year)],total:data.total,results:observations,
      datasetVersion:data.metadata.dataset_version,source:data.metadata.source_url,methodology:data.methodology_note,quality_note:data.quality_note||null}};
    try{const r=await fetch('/api/laboratory/projects',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({title:`${state.assignment?.title||data.metadata.name} · ${state.year}`,description:'Исследование Time Atlas',region:state.region,state:snapshot})});
      if(!r.ok)throw new Error(`Сохранение: HTTP ${r.status}`);const project=(await r.json()).project;
      if(state.assignment){const s=await fetch(`/api/education/assignments/${encodeURIComponent(state.assignment.id)}/submissions`,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({project_id:project.id,description:'Пространственно-временное исследование; значения и выводы требуют проверки преподавателя.'})});
        if(!s.ok)throw new Error(`Отправка: HTTP ${s.status}`);note('Исследование сохранено и отправлено преподавателю.');}
      else note('Исследование сохранено в личных проектах лаборатории.');
    }catch(error){note(error.message,true);}}
  function downloadPng(){const canvas=state.mapA?.getCanvas();if(!canvas)return;const out=document.createElement('canvas');out.width=canvas.width;out.height=canvas.height+250;
    const ctx=out.getContext('2d');ctx.fillStyle='#fff';ctx.fillRect(0,0,out.width,out.height);ctx.drawImage(canvas,0,80);
    ctx.fillStyle='#0f172a';ctx.font='bold 22px sans-serif';ctx.fillText(`${state.data.metadata.name} · ${state.year}`,18,32);
    ctx.font='14px sans-serif';ctx.fillText(`${state.data.metadata.unit||''} · ${$('tl-scale').selectedOptions[0].textContent} · современные границы`,18,58);
    ctx.font='12px sans-serif';[...$('tl-legend').querySelectorAll('div')].forEach((row,i)=>{const y=canvas.height+100+i*19;
      ctx.fillStyle=row.querySelector('.tl-swatch')?.style.backgroundColor||'#fff';ctx.fillRect(18,y-11,14,12);
      ctx.fillStyle='#0f172a';ctx.fillText(row.textContent.slice(0,45),40,y);});
    ctx.fillText('© Esri · геометрия © OpenStreetMap · '+(state.data.metadata.attribution || 'БДМО Росстата'),18,out.height-12,out.width-36);
    const a=document.createElement('a');a.href=out.toDataURL('image/png');a.download=`geoatlas-timeline-${state.region}-${state.year}.png`;a.click();}
  function bind(){ $('tl-region').onchange=e=>load(e.target.value,state.indicator);
    $('tl-indicator').onchange=e=>load(state.region,e.target.value);$('tl-year').onchange=e=>updateYear(e.target.value);
    $('tl-year-range').oninput=e=>updateYear(state.data.years[Number(e.target.value)]);
    $('tl-prev').onclick=()=>step(-1);$('tl-next').onclick=()=>step(1);$('tl-play').onclick=play;
    $('tl-speed').onchange=()=>{if(state.playing){stop();play();}};
    for(const id of ['tl-method','tl-palette','tl-scale','tl-year-a','tl-year-end','tl-view'])$(id).onchange=()=>{renderMap('a');renderMap('b');renderAnalysis();updateUrl();};
    $('tl-rank').onchange=renderAnalysis;$('tl-compare-toggle').onclick=async()=>{state.compare=!state.compare;
      $('tl-compare-toggle').textContent=state.compare?'Закрыть сравнение':'Сравнить две карты';if(state.compare)await showComparison();else hideComparison();};
    $('tl-indicator-b').onchange=showComparison;$('tl-year-b').onchange=e=>{state.yearB=Number(e.target.value);renderMap('b');updateUrl();};
    $('tl-layout').onchange=showComparison;$('tl-sync').onchange=()=>{};
    for(const which of ['a','b'])$(`tl-show-${which}`).onclick=()=>{state.mobileMap=which;
      for(const other of ['a','b'])$(`tl-map-${other}`).parentElement.classList.toggle('mobile-active',other===which);
      state.mapA?.resize();state.mapB?.resize();};
    const divider=$('tl-swipe-divider');divider.onpointerdown=e=>{divider.setPointerCapture(e.pointerId);};
    divider.onpointermove=e=>{if(!divider.hasPointerCapture(e.pointerId))return;const rect=$('tl-maps').getBoundingClientRect();
      $('tl-maps').style.setProperty('--swipe',`${Math.max(10,Math.min(90,100*(e.clientX-rect.left)/rect.width))}%`);};
    $('tl-panel-toggle').onclick=()=>{const hidden=$('tl-analysis').classList.toggle('collapsed');$('tl-panel-toggle').setAttribute('aria-expanded',String(!hidden));};
    const tlCsvHandler=()=>location.href=url('/api/timeline/export.csv',{region:state.region,indicator:state.indicator,
      ...(state.data?.metadata.imported?{version:state.data.metadata.dataset_version}:{}),
      ...(state.selected.length===1?{oktmo:state.selected[0]}:state.selected.length>1?{items:state.selected.join(',')}:{})});
    $('tl-csv').onclick=tlCsvHandler;
    $('tl-png').onclick=downloadPng;$('tl-pdf').onclick=()=>window.print();$('tl-save').onclick=saveResearch;
    const ws=window.GeoAtlasWorkspace;
    if(ws){
      ws.bindFullscreen($('tl-fullscreen'),$('tl-workspace'),{
        getMap:()=>state.mapA,
        labelIdle:'Полный экран',
        labelActive:'Выйти из полного экрана',
        onChange:()=>{state.mapA?.resize();state.mapB?.resize();}
      });
      ws.mountSearch($('tl-ws-search'),{
        getRegion:()=>state.region||'rostov',
        placeholder:'Поиск муниципалитета / центра…',
        onSelect:async(item)=>{
          if(item.region&&validRegion(item.region)&&item.region!==state.region){
            $('tl-region').value=item.region;
            await load(item.region,state.indicator);
          }
          if(state.mapA)ws.adaptMap(state.mapA).focus(item);
          ws.showObjectCard($('tl-object-card'),item,{
            capabilities:{passport:Boolean(item.oktmo),laboratory:true,analytics:Boolean(item.oktmo),terrain3d:Boolean(item.oktmo),studio:true},
            indicator:state.indicator,year:state.year,source:'history',
            onClose:()=>ws.showObjectCard($('tl-object-card'),null)
          });
        }
      });
      ws.mountExportMenu($('tl-ws-export'),[
        {id:'csv',label:'CSV рядов',onClick:tlCsvHandler},
        {id:'png',label:'PNG карты',onClick:downloadPng},
        {id:'pdf',label:'Печать / PDF отчёта',onClick:()=>window.print()}
      ],{label:'Экспорт'});
      if($('tl-ws-reset-extent'))$('tl-ws-reset-extent').onclick=()=>{
        const b=state.geometry?.bounds;
        if(b?.length===2&&state.mapA)state.mapA.fitBounds([[b[0][1],b[0][0]],[b[1][1],b[1][0]]],{padding:25,duration:300});
      };
      if($('tl-ws-reset-state'))$('tl-ws-reset-state').onclick=()=>{
        ws.state.reset('timeline');
        ws.showObjectCard($('tl-object-card'),null);
        $('tl-region').value='rostov';
        load('rostov','population_avg');
      };
    }else{
      $('tl-fullscreen').onclick=()=>document.fullscreenElement?document.exitFullscreen():$('tl-workspace').requestFullscreen();
      document.addEventListener('fullscreenchange',()=>setTimeout(()=>{state.mapA?.resize();state.mapB?.resize();},100),{signal:pageAbort.signal});
    }
    ws?.mountAssignmentBackLink(document.querySelector('.tl-links'),{id:'tl-assignment-back',className:'ga-assignment-back',position:'prepend'});
    document.addEventListener('keydown',e=>{if(['INPUT','SELECT','TEXTAREA'].includes(document.activeElement?.tagName))return;
      if(e.key==='ArrowLeft'){step(-1);e.preventDefault();}if(e.key==='ArrowRight'){step(1);e.preventDefault();}if(e.key===' '){play();e.preventDefault();}},{signal:pageAbort.signal});
    themeObserver=new MutationObserver(()=>{const dark=document.documentElement.dataset.theme==='dark';for(const map of [state.mapA,state.mapB])if(map?.getLayer('base-light')){
      map.setLayoutProperty('base-light','visibility',dark?'none':'visible');map.setLayoutProperty('base-dark','visibility',dark?'visible':'none');}});
    themeObserver.observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']});
    window.addEventListener('pagehide',()=>{stop();state.abort?.abort();state.compareAbort?.abort();pageAbort.abort();themeObserver?.disconnect();
      if(state.chart){try{state.chart.destroy();}catch(_){}state.chart=null;}
      ws?.detachChartDataTable('tl-chart');
      try{state.mapA?.remove();state.mapB?.remove();}catch(_){}state.mapA=state.mapB=null;},{once:true});
  }
  async function init(){bind();
    const narrow = matchMedia('(max-width: 768px)');
    const toggle = $('tl-legend-toggle');
    const resetLegend = () => toggle.setAttribute('aria-expanded', String(!narrow.matches));
    toggle.onclick = () => toggle.setAttribute('aria-expanded', String(toggle.getAttribute('aria-expanded') !== 'true'));
    narrow.addEventListener('change', resetLegend);
    resetLegend();
    await educationContext();
    const ws=window.GeoAtlasWorkspace;
    const isPinned=Boolean(state.assignment||params.has('version'));
    const ctxRes=ws?.context
      ? ws.context.resolve('timeline',{defaults:{region:'rostov',indicator:'population_avg'},pinned:isPinned,search:params.toString()})
      : {context:{region:validRegion(params.get('region'))?params.get('region'):'rostov',indicator:params.get('indicator')||'population_avg'},notice:null};
    if(ws && ctxRes.notice && !isPinned){
      ws.showContextBanner($('tl-ctx-banner'),ctxRes.notice);
    }
    const overrides={};
    if(validRegion(ctxRes.context.region))overrides.region=ctxRes.context.region;
    if(ctxRes.context.indicator)overrides.indicator=ctxRes.context.indicator;
    if(!isPinned && ctxRes.context.oktmo && !params.get('oktmo'))params.set('oktmo',ctxRes.context.oktmo);
    if(!isPinned && ctxRes.context.year && !params.get('year'))params.set('year',String(ctxRes.context.year));
    const restored=(ws && !isPinned)?ws.state.load('timeline',{region:'rostov',indicator:'population_avg'},overrides):{region:'rostov',indicator:'population_avg',...overrides};
    state.region=validRegion(restored.region)?restored.region:'rostov';
    state.indicator=restored.indicator||'population_avg';state.indicatorB=params.get('indicator_b')||state.indicator;
    ws?.watchStatistics?.(() => {
      if(params.has('version'))return;
      state.catalogCache.clear();
      state.seriesCache.clear();
      return load(state.region,state.indicator);
    });
    state.compare=params.get('compare')==='1';$('tl-region').value=state.region;await load(state.region,state.indicator);}
  window.timeAtlas = {
    async open(query) {
      active = true;
      params = new URLSearchParams(query);
      if (!initialized) {
        initialized = true;
        await init();
      } else {
        const region = params.get('region') || state.region;
        const indicator = params.get('indicator') || state.indicator;
        $('tl-region').value = region;
        if (!state.data || state.data.region !== region || state.data.indicator !== indicator) {
          await load(region, indicator);
        } else {
          const code = params.get('oktmo');
          if (code !== state.selected[0]) state.selected = state.data.territories.some(t=>t.oktmo===code) ? [code] : [];
          updateYear(params.get('year') || state.year);
        }
      }
      state.mapA?.resize();
      state.mapB?.resize();
    },
    leave() {
      active = false;
      stop();
      state.request++;
      state.compareRequest++;
      state.abort?.abort();
      state.compareAbort?.abort();
      return new URLSearchParams(params);
    }
  };
})();
