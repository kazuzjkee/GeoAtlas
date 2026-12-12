(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const esc = s => String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
  const faq = [
    ['Как сравнить население двух районов?', 'Для одного года откройте сравнение территорий в аналитике. Для динамики используйте временные ряды и единую шкалу.', 'analytics timeline'],
    ['Почему есть серые участки?', 'Сверьте легенду. Нет данных означает отсутствие валидного значения. У спутникового пилота покрыта только часть территории.', 'remote studio'],
    ['Почему не вижу задание?', 'Войдите под нужным аккаунтом, проверьте группу и уточните у преподавателя, опубликована ли работа.', 'education account'],
    ['Почему пропал начальный ноль ОКТМО?', 'Откройте CSV через импорт таблицы и задайте текстовый формат столбца с кодом.', 'export passport'],
    ['Чем отличаются высота и уклон?', 'Высота — отметка поверхности в метрах, уклон — крутизна в градусах. Высокое плато может быть почти плоским.', 'topo terrain']
  ];
  const studies = [
    ['Население Азовского района', 'По среднегодовой численности за 2022 и 2024 годы рассчитайте разность и процент к 2022 году. Проверьте код 60601000 и современную границу.', 'timeline'],
    ['Поверхность у Геленджика', 'Постройте профиль между точками 44,60° с. ш., 38,05° в. д. и 44,65° с. ш., 38,10° в. д. Сравните размах высот на линии и в прямоугольнике с этой диагональю.', 'topo'],
    ['Сезонный контраст NDVI', 'Для ростовского участка вычтите сцену 4 мая из сцены 19 августа 2025 года. Сравните только общие валидные пиксели. Причина различий требует дополнительных наблюдений.', 'remote']
  ];
  const paths = {
    'Студент': 'maps practice education lab export',
    'Исследователь': 'passport analytics lab timeline studio export',
    'Преподаватель': 'teaching atlases studio education',
    'Администратор': 'manager data admin'
  };
  const quick = ['home','maps','passport','analytics','timeline','studio','education'];
  const tour = [
    ['start','Выберите регион и пройдите семь шагов в удобном темпе.'],
    ['tasks','Выберите задачу, чтобы получить рекомендацию.'],
    ['tools','Откройте карточку инструмента. Снимки можно увеличивать.'],
    ['works','Найдите работу с критериями оценки.'],
    ['studies','Сверьте методику и ограничения своего исследования.']
  ];
  const normalize = text => text.toLowerCase().replaceAll('ё','е')
    .replace(/тайм\s*атлас/g,'time atlas').replace(/м[эеа]п\s*студи[оя]/g,'map studio')
    .replace(/ндви/g,'ndvi').replace(/дзз/g,'зондирование').replace(/рельефа?/g,'рельеф')
    .replace(/населени[а-я]+|жител[а-я]+/g,'населен').replace(/сравн[а-я]+|сопостав[а-я]+/g,'сравн')
    .replace(/высот[а-я]+/g,'высот').replace(/трехмерн[а-я]+/g,'3d').replace(/[^a-zа-я0-9]+/g,' ').trim();
  let guides, index, works, authenticated, position=-1;
  const related = keys => keys.filter(k=>index[k]).map(k=>'<a href="#'+k+'">'+esc(index[k].title)+'</a>').join(' · ');
  const cards = items => '<div class="help-grid">'+items.map(g=>'<a href="#'+g.id+'"><b>'+esc(g.title)+'</b><small>'+esc(g.task)+'</small></a>').join('')+'</div>';
  const method = g => '<a href="/methodology#'+g.method+'">Методика и источники ↗</a>';
  const details = (name,body) => '<details><summary>'+esc(name)+'</summary>'+body+'</details>';
  const work = w => details(w.title, '<b>'+esc(w.goal)+'</b><p>'+esc(w.instruction)+'</p><p>'+esc(w.questions.join(' '))+'</p><p>'+esc(w.report)+'</p><p>'+esc(w.rubric)+'</p>'+related([w.guide])+' · '+method(index[w.guide]));
  const question = f => details(f[0],'<p>'+esc(f[1])+'</p>'+related(f[2].split(' ')));
  function catalogue(){
    $('content').innerHTML='<section id="start"><h2>Быстрый старт</h2><ol>'+quick.map(k=>'<li>'+related([k])+' — '+esc(index[k].task.toLowerCase())+'</li>').join('')+
      '</ol><h3>Маршруты по ролям</h3>'+Object.entries(paths).filter(([,s])=>index[s.split(' ')[0]]).map(([role,s])=>details(role,related(s.split(' ')))).join('')+
      '</section><section id="tasks"><h2><label for="task">Что я хочу сделать?</label></h2><select id="task">'+guides.map(g=>'<option value="'+g.id+'">'+esc(g.task)+'</option>').join('')+
      '</select><div id="choice" aria-live="polite"></div></section><section id="tools"><h2>Каталог инструментов</h2>'+cards(guides)+
      '</section><section id="works"><h2>Практические работы</h2><p>Шаблоны доступны преподавателю в Education. Раскройте работу, чтобы увидеть шаги и критерии.</p>'+works.map(work).join('')+
      '</section><section id="studies"><h2>Исследовательские примеры</h2>'+studies.map(([title,task,k])=>details(title,'<p>'+esc(task)+'</p>'+related([k])+' · '+method(index[k]))).join('')+
      '</section><section id="faq"><h2>Частые вопросы</h2>'+faq.map(question).join('')+'</section>';
    $('task').value='maps';
    $('task').onchange=()=>{
      const g=index[$('task').value];
      $('choice').innerHTML=related([g.id])+'<p>'+esc(g.purpose)+'</p>';
    };
    $('task').onchange();
  }
  function showGuide(g){
    const href=authenticated||['account','home','dictionary'].includes(g.id)?g.url:'/login?next='+encodeURIComponent(g.url);
    $('content').innerHTML='<article id="guide"><a href="#tools">← Каталог инструментов</a><h2 tabindex="-1">'+esc(g.title)+'</h2><p>'+esc(g.purpose)+'</p>'+
      '<p><b>Задача</b> · '+esc(g.task)+'</p><p><b>Данные</b> · '+esc(g.data)+'</p>'+
      '<a class="ga-btn ga-btn-primary" id="open-tool" href="'+esc(href)+'">'+(href.startsWith('/login?')?'Войти и открыть инструмент':'Открыть инструмент')+' ↗</a>'+
      '<h3>Как пользоваться</h3><ol>'+g.steps.map(s=>'<li>'+esc(s)+'</li>').join('')+'</ol>'+
      (authenticated && g.picture?'<button class="preview" type="button"><img loading="lazy" src="/api/help/image/'+g.picture+'.jpg" alt="'+esc(g.title)+' — элементы управления">Увеличить снимок ↗</button>':'')+
      '<h3>Попробуйте</h3><p>'+esc(g.example)+'</p><h3>Как читать результат</h3><p>'+esc(g.interpretation)+'</p>'+
      '<aside><b>На что обратить внимание</b><br>'+esc(g.warning)+'</aside>'+method(g)+'<h3>Связанные руководства</h3>'+related(g.related)+'</article>';
    const preview=document.querySelector('.preview');
    if(preview)preview.onclick=()=>{
      $('large').src=preview.firstChild.src;$('large').alt=preview.firstChild.alt;$('zoom').showModal();
    };
  }
  function search(){
    stopTour();
    if(location.hash)history.replaceState(null,'','/help');
    const words=normalize($('query').value).split(' ').filter(Boolean);
    if(!words.length){catalogue();$('count').textContent='';return;}
    const matches=x=>{const text=normalize(JSON.stringify(x));return words.every(w=>text.includes(w));};
    const results=guides.filter(matches), questions=faq.filter(matches), lessons=works.filter(matches);
    $('count').textContent='Руководств — '+results.length+' · работ — '+lessons.length+' · вопросов — '+questions.length;
    $('content').innerHTML='<section id="results"><h2>Результаты поиска</h2>'+cards(results)+questions.map(question).join('')+lessons.map(work).join('')+
      (results.length+questions.length+lessons.length?'':'<p>Совпадений нет. Попробуйте одно слово или откройте <a href="#tools">каталог</a>.</p>')+'</section>';
  }
  function scrollToElement(el){
    if(!el)return;
    el.tabIndex=-1;
    el.focus({preventScroll:true});
    el.scrollIntoView({block:'start'});
  }
  function stopTour(){
    position=-1;$('tour').hidden=true;
    document.querySelector('.tour-target')?.classList.remove('tour-target');
  }
  function route(){
    stopTour();
    $('query').value='';$('count').textContent='';
    const key=location.hash.slice(1);
    document.querySelectorAll('.help-nav a').forEach(a=>a.hash && a.hash===location.hash?a.setAttribute('aria-current','location'):a.removeAttribute('aria-current'));
    if(Object.hasOwn(index,key)){showGuide(index[key]);scrollToElement($('guide'));}
    else{catalogue();if(key)scrollToElement($('content').contains($(key))?$(key):$('start'));}
  }
  function step(n){
    stopTour();
    if(n<0||n>=tour.length){$('tour-start').focus();return;}
    position=n;
    const target=$(tour[n][0]);
    target.classList.add('tour-target');
    $('tour').hidden=false;$('tour-text').textContent=(n+1)+' / '+tour.length+' · '+tour[n][1];
    $('prev').disabled=n===0;$('next').textContent=n===tour.length-1?'Завершить':'Далее';
    target.scrollIntoView({block:'start'});$('next').focus({preventScroll:true});
  }
  fetch('/api/help',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error();return r.json();}).then(data=>{
    ({guides,works,authenticated}=data);index=Object.fromEntries(guides.map(g=>[g.id,g]));
    $('layout').hidden=false;
    $('query').oninput=search;$('lookup').onsubmit=e=>{e.preventDefault();search();};
    $('lookup').onreset=()=>{history.replaceState(null,'','/help');route();$('query').focus();};
    $('tour-start').onclick=()=>{history.replaceState(null,'','/help');route();step(0);};
    $('prev').onclick=()=>step(position-1);$('next').onclick=()=>step(position+1);$('skip').onclick=()=>step(-1);
    window.addEventListener('resize',()=>{if(position>=0)$(tour[position][0]).scrollIntoView({block:'start'});});
    window.addEventListener('keydown',e=>{if(e.key==='Escape'&&position>=0)step(-1);});
    window.addEventListener('hashchange',route);
    $('layout').onclick=e=>{const link=e.target.closest('a');if(link?.hash===location.hash&&link.pathname==='/help')route();};
    route();
  }).catch(()=>{$('count').textContent='Не удалось загрузить справочник. Обновите страницу.';});
})();
