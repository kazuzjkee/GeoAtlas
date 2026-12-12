(() => {
  'use strict';
  const $ = id => document.getElementById('stat-' + id);
  const esc = value => escapeHtml(String(value ?? ''));
  const api = '/api/admin/statistics';
  const request = (path, options) => mmRequest(api + path, options);
  const labels = {draft:'Черновик', checked:'Проверен', published:'Опубликован', archived:'Архивирован', error:'Ошибка'};
  const steps = ['Загрузка файла','Структура таблицы','Показатели и источник','Сопоставление территорий','Проверка качества','Предпросмотр карты','Публикация'];
  const date = t => new Date(t * 1000).toLocaleString('ru');
  const input = (id, name, value='', props='') => `<label>${name}<input id="stat-${id}" value="${esc(value)}" ${props}></label>`;
  const checkbox = (id,name,on) => `<label><input id="stat-${id}" type="checkbox" ${on?'checked':''}> ${name}</label>`;
  const options = (data,value) => Object.entries(data).map(([k,v]) =>
    `<option value="${esc(k)}" ${[value].flat().includes(k)?'selected':''}>${esc(v)}</option>`).join('');
  const select = (id,name,data,value,extra='') => `<label>${name}<select id="stat-${id}" ${extra}>${options(data,value)}</select></label>`;
  const table = (heads,rows) => '<div class="stat-scroll"><table><thead><tr>'+heads.map(h=>'<th>'+esc(h)+'</th>').join('')+
    '</tr></thead><tbody>'+rows.map(r=>'<tr>'+r.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
  const grid = content => '<div class="stat-grid">'+content+'</div>';
  const templates = ['Длинный','Широкий'].map((name,i)=>name+' формат '+['csv','xlsx'].map(ext=>
    `<a href="${api}/template/${ext}?wide=${!!i}" download="statistics_template.${ext}">${ext.toUpperCase()}</a>`).join(' · ')).join(' &nbsp; ');
  const sources = {name:'Источник', author:'Организация или автор', url:'Ссылка HTTP(S)', dataset:'Название исходного набора',
    received:'Дата получения', period:'Отчётный период',version:'Версия источника (если есть)',terms:'Условия использования',
    license:'Лицензия',limitations:'Методологические ограничения'};
  let offset=0, registry, regions, step, file, opts, cfg, info, directory, result, map, busy=false, sampleKeys, mapToken=0;
  function message(msg='') { $('error').textContent=msg; $('error').hidden=!msg; if(msg) $('error').scrollIntoView({block:'center'}); }
  async function act(fn) {
    if (busy) return;
    busy=true; message();
    try { await fn(); } catch(e) { message(e.message); }
    finally { busy=false; }
  }
  function drawList() {
    if (!registry) return;
    const rows=registry.versions, view=$('view').value;
    const version=v=>'№ '+v.id+' · '+labels[v.state]+'<br>'+date(v.created);
    const title=v=>esc(v.title)+'<br>'+esc(regions[v.region]||'Карта снята с публикации');
    const history=v=>'<button data-details="'+v.id+'">История</button>';
    let content;
    if(view==='sources'){
      content=table(['Источник','Набор и регион','Период','Лицензия и условия','Публикация'],rows.map(v=>[
        esc(v.source.name)+'<br>'+esc(v.source.author)+'<br>'+esc(v.source.url),
        title(v)+'<br>'+esc(v.source.dataset),esc(v.source.period)+'<br>'+esc(v.source.received),
        esc(v.source.license)+'<br>'+esc(v.source.terms),version(v)+'<br>'+history(v)]));
    }else if(view==='indicators'){
      content=table(['Код и показатель','Категория','Ед.','Покрытие по годам','Набор и версия'],
        rows.flatMap(v=>v.report.stats.map(s=>[
          esc(s.name)+'<br>'+esc('stat_'+v.dataset+'_'+s.code),esc(s.category),esc(s.unit),
          coverage(s,v.report.total),title(v)+'<br>'+version(v)+'<br>'+history(v)])));
    }else{
      content=table(['Набор и регион','Версия','Показатели и годы','Источник','Качество','Действия'],rows.map(v=>[
        title(v),version(v),v.report.stats.map(s=>esc(s.name)+' ('+esc(s.unit)+')<br>'+coverage(s,v.report.total)).join('<br>'),
        esc(v.source.name),v.report.errors+' ош. · '+v.report.warnings+' пред.',
        history(v)+'<button data-update="'+v.id+'">'+(v.state==='published'?'Обновить':'На основе версии')+'</button>']));
    }
    const builtin=registry.regions.filter(r=>r.builtin?.length).map(r=>
      '<details><summary>'+esc(r.title)+' · Встроенные показатели Росстата / БДМО</summary><p>'+
      esc(r.attribution)+' · '+esc(r.license)+' · '+esc(r.version)+'</p>'+
      table(['Код','Показатель','Категория','Ед.','Периоды'],r.builtin.map(i=>[esc(i.code),esc(i.name),esc(i.category),esc(i.unit),i.years.join(', ')]))+'</details>').join('');
    $('registry').innerHTML=(rows.length?content:'<p>Нет подходящих импортированных версий.</p>')+builtin;
    $('prev').hidden=!offset; $('more').hidden=!registry.more;
  }
  function coverage(s,total){return Object.entries(s.coverage).map(([y,n])=>y+' — '+n+'/'+total).join(', ');}
  let listToken=0, searchTimer;
  async function refresh(){
    const token=++listToken;
    const params=new URLSearchParams({offset,q:$('search').value.trim(),region:$('filter').value,
      category:$('category').value,state:$('state').value,order:$('sort').value});
    if($('filter-year').value) params.set('year',$('filter-year').value);
    const next=await request('?'+params);
    if(token!==listToken)return;
    registry=next;
    regions=Object.fromEntries(registry.regions.map(r=>[r.id,r.title]));
    const fill=(id,label,items)=>{
      const el=$(id), value=el.value;
      el.replaceChildren(new Option(label,''));
      for(const [key,text] of items) el.add(new Option(text,key));
      if(value)el.value=value;
    };
    fill('filter','Все регионы',Object.entries(regions));
    fill('state','Все статусы',Object.entries(labels));
    fill('category','Все категории',registry.categories.map(c=>[c,c]));
    fill('filter-year','Все годы',registry.years.slice().reverse().map(y=>[y,y]));
    drawList();
  }
  window.loadStatistics=()=>act(refresh);
  function filterList(){
    clearTimeout(searchTimer);
    offset=0;
    $('history').replaceChildren();
    refresh().catch(e=>message(e.message));
  }
  $('view').onchange=drawList;
  $('search').oninput=()=>{clearTimeout(searchTimer);searchTimer=setTimeout(filterList,250);};
  for(const id of ['filter','category','state','filter-year','sort']) $(id).onchange=filterList;
  $('prev').onclick=()=>act(()=>{offset=Math.max(0,offset-50);return refresh();});
  $('more').onclick=()=>act(()=>{offset+=50;return refresh();});
  $('list').insertAdjacentHTML('afterbegin','<p>Шаблоны с синтетическими примерами · '+templates+'</p>');
  function diffHtml(diff){
    if(!diff)return '';
    return `<h4>Сравнение версий</h4>Добавлено ${diff.added} · изменено ${diff.changed} · удалено ${diff.removed}`+
      diff.versions.map(v=>'<p>'+esc(v.source.name)+' · '+esc(v.source.author)+' · '+esc(v.source.url)+' · '+esc(v.source.version)+'<br>'+
        v.stats.map(s=>esc(s.code)+' ('+esc(s.unit)+') — '+Object.entries(s.coverage).map(([y,n])=>y+': '+n).join(', ')).join('<br>')+'</p>').join('');
  }
  function showReport(r,id){
    return `<div id="stat-report"><p>Строк ${r.rows} · наблюдений ${r.observations} · территорий ${r.territories} из ${r.total} · показателей ${r.stats.length}</p>`+
      table(['Показатель','Покрытие по годам','Мин.','Макс.','Пропуски'],r.stats.map(s=>[esc(s.name)+' · '+esc(s.unit),coverage(s,r.total),s.minimum??'—',s.maximum??'—',s.missing]))+
      `<b>Ошибок ${r.errors} · предупреждений ${r.warnings}</b> · <a href="${api}/${id}/report.csv">Отчёт CSV (до 5000 замечаний)</a>`+
      (r.issues.length?table(['Строка','Уровень','Описание'],r.issues.map(row=>row.map(esc))):'')+'</div>';
  }
  async function history(id,against=''){
    const v=await request('/'+id+'/details'+(against?'?against='+encodeURIComponent(against):''));
    const box=$('history');
    box.innerHTML='<h3>'+esc(v.config.title)+' · № '+id+' · '+labels[v.state]+'</h3>'+
      '<p>'+Object.entries(sources).map(([key,title])=>title+' — '+esc(v.config.source[key])).join(' · ')+'</p>'+
      showReport(v.report,id)+ '<p>Публикации</p>'+v.events.map(e=>'№ '+e.version+' · '+date(e.at)).join('<br>')+
      grid(input('against','Сравнить с версией №',against||v.active||id,'type="number" min="1"'))+
      '<button id="stat-compare">Сравнить</button>'+(against?diffHtml(v.diff):'')+
      (['archived','checked'].includes(v.state)?'<p><button id="stat-restore">'+(v.state==='archived'?'Вернуться к версии':'Опубликовать проверенную версию')+'</button></p>':'');
    $('compare').onclick=()=>act(()=>history(id,$('against').value));
    if($('restore')) $('restore').onclick=()=>act(async()=>{
      if(v.active && Number(against)!==v.active) return history(id,v.active);
      if(confirm('Сделать актуальной версию № '+id+'? Предыдущая сохранится в архиве.')) await publish(id,v.config.revision,true);
    });
    box.scrollIntoView({block:'start'});
  }
  $('registry').onclick=e=>act(async()=>{
    const {details,update}=e.target.dataset;
    if(details) return history(details);
    if(update) begin((await request('/'+update+'/details')).config);
  });
  function begin(data){
    cfg=data||{region:'rostov',source:{},indicators:[],manual:{},revision:0};
    cfg.source.rights=false;
    file=null; opts={header:1}; info=null; result=null;
    $('list').hidden=true; $('wizard').hidden=false; $('new').hidden=true;
    show(1);
  }
  $('new').onclick=()=>act(async()=>{if(!registry) await refresh(); begin();});
  function cleanup(){mapToken++;map?.remove();map=null;}
  function close(){
    cleanup();message();$('wizard').hidden=true;$('new').hidden=false;$('list').hidden=false;
    $('content').replaceChildren();$('history').replaceChildren();file=null;
  }
  $('cancel').onclick=()=>act(async()=>{close();await refresh();});
  async function upload(mode='',field='',keys=false){
    const body=new FormData();
    body.append('file',file);body.append('options',JSON.stringify(opts));body.append('field',field);
    if(keys){body.append('key_col',cfg.id_col);body.append('name_col',cfg.name_col);}
    if(mode){body.append('config',JSON.stringify(cfg));body.append('draft',String(mode==='draft'));}
    return request('/import',{method:'POST',body});
  }
  function structure(){
    if(!info.columns) return select('sheet','Выберите лист с таблицей',
      {'':'—',...Object.fromEntries(info.sheets.map(s=>[s,s]))},'');
    const columns=Object.fromEntries(info.columns.map(k=>[k,k])), blank={'':'—',...columns};
    const pick=(key,guess)=>cfg[key]??(columns[guess]||'');
    return '<p>'+esc(info.sheet||info.encoding+(info.bom?' BOM':'')+' · '+(info.separator==='\t'?'табуляция':info.separator))+
      ' · строк '+info.rows+'</p>'+table(info.columns,info.sample.map(row=>info.columns.map(key=>esc(row[key]))))+
      grid((info.sheets?select('sheet','Лист',Object.fromEntries(info.sheets.map(s=>[s,s])),info.sheet):'')+
        select('id','ОКТМО или ID',blank,pick('id_col','oktmo'))+select('name','Название территории',blank,pick('name_col','name'))+
        select('year','Год',blank,pick('year_col','year'))+input('fixed','Или фиксированный год',cfg.year,'type="number"')+
        select('unit-col','Столбец единицы (если есть)',blank,pick('unit_col','unit'))+
        select('indicator','Длинный формат · показатель',blank,pick('indicator_col','indicator'))+
        select('value','Длинный формат · значение',blank,pick('value_col','value'))+
        select('field','Широкий формат · показатели (Ctrl для нескольких)',columns,cfg.indicators.map(i=>i.field),'multiple size="5"'));
  }
  function definitions(){
    return grid(input('title','Название набора',cfg.title,cfg.dataset?'readonly':'maxlength="65"')+
      Object.entries(sources).map(([k,n])=>input('source-'+k,n,cfg.source[k],k==='received'?'type="date"':'')).join(''))+
      checkbox('rights','Подтверждаю право публикации и отсутствие персональных данных',false)+
      '<datalist id="stat-categories">'+['Население','Демография','Экономика','Сельское хозяйство','Социальная сфера','Инфраструктура','Природные условия','Экология','Другое'].map(c=>'<option>'+c+'</option>').join('')+'</datalist>'+
      cfg.indicators.map((i,n)=>'<fieldset><legend>'+esc(i.field)+'</legend>'+grid(
        input('code-'+n,'Код (латиница, цифры и _)',i.code)+input('name-'+n,'Название',i.name)+input('short-'+n,'Краткое название',i.short)+
        input('description-'+n,'Описание',i.description)+input('category-'+n,'Категория',i.category||'Другое','list="stat-categories"')+
        input('unit-'+n,'Единица измерения',i.unit)+select('kind-'+n,'Вид числового показателя',{absolute:'Абсолютный',relative:'Относительный',percent:'Процентный',specific:'Удельный'},i.kind)+
        input('minimum-'+n,'Мин. при обосновании',i.minimum,'type="number" step="any"')+input('maximum-'+n,'Макс. при обосновании',i.maximum,'type="number" step="any"')+
        input('precision-'+n,'Знаков после запятой',i.precision??2,'type="number" min="0" max="8"')+input('method-'+n,'Методика',i.methodology)+
        select('aggregation-'+n,'Региональный итог',{none:'Не агрегировать',sum:'Сумма при полном покрытии'},i.aggregation)+
        checkbox('signed-'+n,'Знаковый ряд',i.signed)+checkbox('comparable-'+n,'Годы сопоставимы по методике, границам и единицам',i.comparable))+
        '<small>Источник общий для набора. Картограмма, знаки для неотрицательных величин, диаграммы для совместимых единиц.</small></fieldset>').join('');
  }
  let matchPage=0;
  function matching(){
    const choices={'':'Выберите территорию',...Object.fromEntries(Object.entries(directory.names).map(([k,v])=>[k,k+' · '+v]))};
    return '<p>Главный ключ — точный код. Исторические значения показываются на современных границах. Ручная привязка требует подтверждения по источнику.</p>'+
      table(['Исходная территория','Территория справочника'],sampleKeys.slice(matchPage,matchPage+50).map((k,n)=>{
        const id=cfg.id_col && (Object.hasOwn(directory.names,k)?k:Object.hasOwn(directory.aliases,k)?directory.aliases[k]:null);
        return [esc(k),id?esc(id+' · '+directory.names[id])+(id!==k?' (исторический код)':''):
          `<select class="stat-manual" aria-label="Сопоставить ${esc(k)}" data-index="${n+matchPage}">${options(choices,Object.hasOwn(cfg.manual,k)?cfg.manual[k]:'')}</select>`];
      }))+'<div class="stat-actions"><button id="stat-earlier" '+(matchPage?'':'disabled')+'>Назад по списку</button><button id="stat-later" '+(matchPage+50>=sampleKeys.length?'disabled':'')+'>Далее по списку</button></div><p>До 1000 уникальных кодов для ручной проверки. Все строки проходят проверку. При выборе только названия однозначные совпадения определяются автоматически.</p>';
  }
  async function preview(){
    const ticket=++mapToken;
    const stat=result.stats.find(s=>s.code===$('metric').value);
    const year=$('period').value;
    const {values}=await request('/'+result.version+'/details?'+new URLSearchParams({code:stat.code,year}));
    const builtin=!!registry.regions.find(r=>r.id===cfg.region)?.builtin;
    const geo=await mmRequest(builtin?'/api/analytics/geometry?region='+cfg.region:'/api/user-maps/'+cfg.region+'/geometry');
    if(ticket!==mapToken)return;
    const features=builtin?geo.features.filter(f=>f.oktmo&&!f.geometry_error).map(f=>({type:'Feature',
      properties:{id:f.oktmo,name:f.name},geometry:f.geojson.geometry||f.geojson})):geo.features;
    const nums=Object.values(values).filter(Number.isFinite),min=Math.min(...nums),max=Math.max(...nums);
    const colors=['#dbeafe','#93c5fd','#3b82f6','#1d4ed8','#172554'];
    const color=v=>Number.isFinite(v)?colors[max===min?2:Math.min(4,Math.floor(5*(v-min)/(max-min))) ]:'#94a3b8';
    map?.remove();
    map=L.map($('map'),{scrollWheelZoom:false});
    map.attributionControl.addAttribution(builtin?'© OpenStreetMap contributors':esc(regions[cfg.region]));
    const layer=L.geoJSON(features,{style:f=>({color:'#334155',weight:1,fillOpacity:.9,fillColor:color(values[f.properties.id])}),
      onEachFeature(f,l){const tip=document.createElement('span');tip.textContent=f.properties.name+' · '+(values[f.properties.id]??'Нет данных')+' '+stat.unit;l.bindTooltip(tip);}
    }).addTo(map);
    map.fitBounds(layer.getBounds(),{padding:[8,8]});
    $('legend').innerHTML=(nums.length?min===max?'<i style="background:'+colors[2]+'"></i>'+min+' '+esc(stat.unit):colors.map((_,i)=>min+i*(max-min)/5).map((v,i)=>
      '<i style="background:'+colors[min===max?2:i]+'"></i>от '+esc(v.toLocaleString('ru'))).join(' ')+' до '+max+' '+esc(stat.unit):'')+
      '<i style="background:#94a3b8"></i>Нет данных';
    $('absent').textContent='Без данных — '+Object.entries(directory.names).filter(([id])=>!Number.isFinite(values[id])).map(([,name])=>name).join(', ');
  }
  function years(){
    const s=result.stats.find(i=>i.code===$('metric').value);
    $('period').innerHTML=options(Object.fromEntries(Object.keys(s.coverage).map(y=>[y,y])),Object.keys(s.coverage).at(-1));
    return preview();
  }
  async function show(n){
    cleanup();step=n;
    $('step').textContent=n+' из 7 · '+steps[n-1];
    $('back').hidden=n===1;$('next').hidden=n===7;$('draft').hidden=n!==4;$('publish').hidden=n!==7;
    $('next').disabled=n===5&&!!result.errors;
    $('next').textContent=n===4?'Проверить':n===6?'К публикации':'Далее';
    const box=$('content');
    if(n===1){
      box.innerHTML='<details id="stat-guide"><summary>Как подготовить данные и обновить набор</summary><p>Любое название файла с расширением CSV или XLSX. Сохраните коды ОКТМО как текст со всеми ведущими нулями. Для своей карты сначала опубликуйте регион в разделе «Управление картами». Выберите его в мастере и сопоставьте текстовый столбец ID с идентификатором объектов карты. ОКТМО для такой карты не требуется. После смены геометрии проверьте привязки заново. Год — четыре цифры, общий год можно указать отдельно.</p><p>Удалите из таблицы Росстата шапку, итоги, сноски и персональные данные. Формулы замените значениями. Пропуски оставьте пустыми, ноль запишите 0. Единицу и методику возьмите из источника. Проверьте права публикации.</p><p>В длинной таблице выберите показатель и значение, в широкой — один или несколько числовых столбцов. При нечитаемом тексте смените кодировку и проверьте разделитель. Для следующей версии нажмите «Обновить» в реестре и загрузите полный набор с теми же кодами. Предыдущая версия останется в архиве.</p>'+templates+'</details>'+
        grid(select('region','Регион',regions,cfg.region,cfg.dataset?'disabled':'')+input('file','CSV или XLSX до 5 МиБ','','type="file" accept=".csv,.xlsx"')+
        input('header','Номер строки заголовков',opts.header,'type="number" min="1" max="10"')+
        select('encoding','Кодировка CSV',{'':'Авто','utf-8-sig':'UTF-8 / BOM',cp1251:'Windows-1251'},opts.encoding)+
        select('separator','Разделитель CSV',{'':'Авто',';':'Точка с запятой',',':'Запятая','\t':'Табуляция'},opts.separator))+
        '<p>До 50 000 строк, 64 столбцов и 100 000 наблюдений. Только агрегированные данные.</p>';
      if(file) box.append(document.createTextNode('Выбран файл '+file.name));
      $('file').onchange=()=>{file=$('file').files[0];opts.sheet='';};
    } else if(n===2){
      box.innerHTML=structure();
      $('next').disabled=!info.columns;
      if($('sheet'))$('sheet').onchange=()=>act(async()=>{
        opts.sheet=$('sheet').value;
        $('next').disabled=true;
        info=await upload();await show(2);
      });
    } else if(n===3) box.innerHTML=definitions();
    else if(n===4){
      box.innerHTML=matching();
      $('earlier').onclick=()=>{manual();matchPage-=50;show(4);};
      $('later').onclick=()=>{manual();matchPage+=50;show(4);};
    }
    else if(n===5){
      const detail=await request('/'+result.version+'/details');
      box.innerHTML=showReport(result,result.version)+table(['Исходный ID','Целевой ID','Метод (первые 50)'],detail.mappings.map(m=>[esc(m.original),esc(m.territory),esc(m.method)]))+
        (result.errors?'<p>Вернитесь назад для исправления. При ошибках в файле загрузите исправленную таблицу на первом шаге.</p>':'');
    } else if(n===6){
      box.innerHTML=grid(select('metric','Показатель',Object.fromEntries(result.stats.map(s=>[s.code,s.name])))+select('period','Год',{}))+
        '<div id="stat-map"></div><p id="stat-legend"></p><details><summary>Покрытие территорий</summary><p id="stat-absent"></p></details>';
      $('metric').onchange=()=>act(years);$('period').onchange=()=>act(preview);await years();
    } else {
      const current=await request('/'+result.version+'/details');
      const diff=current.active?(await request('/'+result.version+'/details?against='+current.active)).diff:null;
      box.innerHTML='<h4>'+esc(cfg.title)+' · № '+result.version+'</h4><p>'+esc(cfg.source.name)+' · '+esc(cfg.source.license)+'</p>'+
        diffHtml(diff)+(diff?checkbox('confirm','Сравнение проверено. Заменить весь опубликованный набор, сохранив предыдущую версию в архиве.',false):'')+
        '<p>Показатели будут доступны в совместимых инструментах. Встроенные данные сохраняются.</p>';
    }
    $('wizard').scrollIntoView({block:'start'});
  }
  function collect(){
    cfg.title=$('title').value;
    for(const k in sources)cfg.source[k]=$('source-'+k).value;
    cfg.source.rights=$('rights').checked;
    cfg.indicators.forEach((i,n)=>{
      for(const k of ['code','name','short','category','description','unit','kind','aggregation'])i[k]=$(k+'-'+n).value;
      i.precision=Number($('precision-'+n).value);i.methodology=$('method-'+n).value;
      for(const k of ['maximum','minimum'])i[k]=$(k+'-'+n).value||null;
      for(const k of ['comparable','signed'])i[k]=$(k+'-'+n).checked;
    });
  }
  function manual(){
    for(const el of document.querySelectorAll('.stat-manual')){
      const key=sampleKeys[Number(el.dataset.index)];
      if(el.value)Object.defineProperty(cfg.manual,key,{value:el.value,enumerable:true,configurable:true});
      else delete cfg.manual[key];
    }
  }
  $('back').onclick=()=>act(async()=>{
    if(step===3)collect();if(step===4)manual();
    await show(step-1);
  });
  async function save(draft){
    manual();result=await upload(draft?'draft':'check');cfg.dataset=result.dataset;
    if(draft){close();offset=0;await refresh();}else await show(5);
  }
  $('draft').onclick=()=>act(()=>save(true));
  $('next').onclick=()=>act(async()=>{
    if(step===1){
      if(!file)throw Error('Выберите таблицу');
      cfg.region=$('region').value;
      Object.assign(opts,{header:Number($('header').value),encoding:$('encoding').value,separator:$('separator').value});
      info=await upload();
    } else if(step===2){
      Object.assign(cfg,{id_col:$('id').value,name_col:$('name').value,year_col:$('year').value,year:Number($('fixed').value)||null,
        indicator_col:$('indicator').value,value_col:$('value').value,unit_col:$('unit-col').value});
      const fields=cfg.indicator_col?(await upload('',cfg.indicator_col)).codes:[...$('field').selectedOptions].map(o=>o.value);
      if(!fields.length||(!cfg.id_col&&!cfg.name_col)||(!cfg.year_col&&!cfg.year)||!!cfg.indicator_col!==!!cfg.value_col)
        throw Error('Укажите территорию, год и столбцы показателей');
      cfg.indicators=fields.map(field=>cfg.indicators.find(i=>i.field===field)||{field,code:/^[a-z][a-z0-9_]*$/.test(field)?field:'',name:field});
    } else if(step===3){
      collect();
      directory=await request('/regions/'+cfg.region);
      matchPage=0;sampleKeys=(await upload('', '', true)).keys;
    } else if(step===4)return save(false);
    await show(step+1);
  });
  async function publish(id,revision,confirm){
    await request('/'+id+'/publish?revision='+revision+'&confirm='+confirm,{method:'POST'});
    close();offset=0;
    for (const id of ['search','filter','category','state','filter-year']) $(id).value='';
    $('view').value='sets';$('sort').value='id';await refresh();
  }
  $('publish').onclick=()=>act(()=>publish(result.version,cfg.revision,!!$('confirm')?.checked));
  if($('list').closest('.admin-tab-pane').style.display!=='none')window.loadStatistics();
})();
