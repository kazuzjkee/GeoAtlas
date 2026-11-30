/* Shared deferred GeoJSON loader for Folium overlay layers. */
(function () {
    function statusElement(map) {
        const container = map.getContainer();
        let element = container.querySelector('.geoatlas-layer-status');
        if (!element) {
            element = document.createElement('div');
            element.className = 'geoatlas-layer-status';
            element.setAttribute('role', 'status');
            element.setAttribute('aria-live', 'polite');
            element.hidden = true;
            container.appendChild(element);
        }
        return element;
    }

    function deferLayer(map, layer, addData, url, label) {
        const state = { loaded: false, pending: null };
        const status = statusElement(map);
        function load() {
            if (state.loaded || state.pending) return state.pending;
            status.hidden = false;
            status.textContent = `Загрузка слоя «${label}»…`;
            state.pending = fetch(url, { credentials: 'same-origin', cache: 'force-cache' })
                .then(response => {
                    if (!response.ok) throw new Error(`HTTP ${response.status}`);
                    return response.json();
                })
                .then(data => {
                    layer.clearLayers();
                    addData(data);
                    state.loaded = true;
                    status.hidden = true;
                })
                .catch(error => {
                    state.pending = null;
                    status.textContent = `Не удалось загрузить слой «${label}». `;
                    const retry = document.createElement('button');
                    retry.type = 'button';
                    retry.textContent = 'Повторить';
                    retry.addEventListener('click', load, { once: true });
                    status.appendChild(retry);
                    console.error('GeoAtlas layer loading failed', label, error);
                });
            return state.pending;
        }
        map.on('overlayadd', event => {
            if (event.layer === layer) load();
        });
        if (map.hasLayer(layer)) load();
    }

    window.GeoAtlasResources = { deferLayer };
})();
