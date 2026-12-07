(function(){
  'use strict';
  const $=id=>document.getElementById(id);
  const slug=location.pathname.split('/').pop();
  const status=message=>{ $('um-status').textContent=message; };
  if(!/^map-[0-9a-f]{32}$/.test(slug)){status('Карта не найдена');return;}
  const map=L.map('um-map',{zoomControl:true});
  const osm=L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{
    attribution:'&copy; OpenStreetMap contributors',maxZoom:19}).addTo(map);
  const carto=L.tileLayer('/tiles/carto/voyager/{z}/{x}/{y}.png',{
    attribution:'&copy; OpenStreetMap contributors · &copy; CARTO',maxZoom:19});
  const esri=L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}',{
    attribution:'Tiles &copy; Esri',maxZoom:19});
  L.control.layers({'OpenStreetMap':osm,'CARTO Voyager':carto,'Esri World Street Map':esri},null,{position:'topright'}).addTo(map);
  L.control.scale({position:'bottomright'}).addTo(map);
  map.setView([47,40],6);
  let shapes, target=null, order=[];
  const label=(feature)=>String(feature.properties?.name||'Объект');
  function startPracticum(){
    if(!order.length)return;
    target=order[Math.floor(Math.random()*order.length)];
    $('um-target').textContent=`Найдите на карте: ${label(target.feature)}`;
    status('Выберите соответствующий полигон на карте.');
  }
  $('um-practicum').addEventListener('click',startPracticum);
  $('um-fullscreen').addEventListener('click',()=>{
    if(document.fullscreenElement)document.exitFullscreen();
    else $('um-map-wrap').requestFullscreen();
  });
  document.addEventListener('fullscreenchange',()=>setTimeout(()=>map.invalidateSize(),100));
  Promise.all([
    fetch(`/api/user-maps/${slug}`,{credentials:'same-origin',cache:'no-store'}).then(r=>{if(!r.ok)throw Error(`HTTP ${r.status}`);return r.json();}),
    fetch(`/api/user-maps/${slug}/geometry`,{credentials:'same-origin'}).then(r=>{if(!r.ok)throw Error(`HTTP ${r.status}`);return r.json();})
  ]).then(([meta,data])=>{
    document.title=`${meta.title} — GeoAtlas`;
    $('um-title').textContent=meta.title;$('um-description').textContent=meta.description||'';
    $('um-count').textContent=String(meta.object_count);$('um-source').textContent=meta.source;
    $('um-license').textContent=meta.license;$('um-version').textContent=String(meta.current_version);
    shapes=L.geoJSON(data,{style:{color:'#2563eb',weight:1.5,fillColor:'#60a5fa',fillOpacity:.28},
      onEachFeature:(feature,layer)=>{
        const safe=document.createElement('span');safe.textContent=label(feature);layer.bindTooltip(safe);
        order.push(layer);
        layer.on('click',()=>{
          if(!target){status(`${label(feature)} · ID: ${feature.properties.id}`);return;}
          if(feature.properties.id===target.feature.properties.id){status('Верно! Можно выбрать следующий объект.');target=null;$('um-target').textContent='';}
          else status('Попробуйте ещё раз.');
        });
      }}).addTo(map);
    if(shapes.getBounds().isValid())map.fitBounds(shapes.getBounds(),{padding:[20,20]});
    $('um-practicum').hidden=!meta.capabilities.practicum;
    status(`Загружено объектов: ${order.length}.`);
  }).catch(error=>{status(`Не удалось открыть карту: ${error.message}`);});
})();
