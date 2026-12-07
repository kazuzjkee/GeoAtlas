// Published user regions appear alongside the two bundled regional cards.
document.addEventListener('DOMContentLoaded', async () => {
    const grid = document.getElementById('regionsGrid');
    if (!grid) return;
    try {
        const response = await fetch('/api/user-maps', {cache:'no-store'});
        if (!response.ok) return;
        const data = await response.json();
        const before = grid.querySelector('.region-card-soon');
        for (const region of data.regions || []) {
            if (!/^map-[0-9a-f]{32}$/.test(region.slug)) continue;
            const card = document.createElement('a');
            card.className = 'region-card'; card.href = `/map/${region.slug}`;
            card.dataset.name = region.title.toLowerCase();
            card.dataset.tags = `${region.source || ''} пользовательская карта`;
            const icon = document.createElement('div'); icon.className='region-icon'; icon.textContent='🗺️';
            const info = document.createElement('div'); info.className='region-info';
            const title = document.createElement('h3'); title.textContent=region.title;
            const description = document.createElement('p');
            description.textContent = region.description || `${region.object_count} географических объектов`;
            const meta = document.createElement('div'); meta.className='region-meta';
            const pill = document.createElement('span'); pill.className='meta-pill';
            pill.textContent=`${region.object_count} объектов · Практикум: ${region.capabilities.practicum ? 'доступен' : 'нет'}`;
            meta.append(pill); info.append(title,description,meta);
            const arrow=document.createElement('div');arrow.className='region-arrow';arrow.textContent='→';
            card.append(icon,info,arrow);grid.insertBefore(card,before);
        }
    } catch (_) { /* Bundled regions remain usable if the catalog is unavailable. */ }
});
