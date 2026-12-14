(function () {
    'use strict';

    const legends = new WeakMap();

    window.setGeoAtlasMapLegend = function (map, items, { title = 'Легенда карты', action } = {}) {
        let legend = legends.get(map);
        if (items === null) {
            if (legend) legend.details.hidden = true;
            return;
        }
        if (!legend) {
            const details = L.DomUtil.create('details', 'geoatlas-map-legend');
            const summary = L.DomUtil.create('summary', '', details);
            const list = L.DomUtil.create('ul', 'geoatlas-map-legend-items', details);
            const button = L.DomUtil.create('button', '', details);
            button.type = 'button';
            L.DomEvent.disableClickPropagation(details);
            L.DomEvent.disableScrollPropagation(details);

            const container = map.getContainer();
            const compact = () => window.innerWidth < 1024 || container.clientWidth < 420;
            const resize = () => {
                const maxHeight = compact() ? 96 : 225;
                details.style.setProperty('--legend-max-height', `${Math.max(52, Math.min(maxHeight, container.clientHeight - 185))}px`);
            };
            details.open = !compact() && items.length <= 6;
            resize();
            const control = L.control({ position: 'topleft' });
            control.onAdd = () => details;
            control.addTo(map);
            if (map.zoomControl) map.zoomControl.addTo(map);
            map.on('resize', resize);

            legend = { details, summary, list, button };
            legends.set(map, legend);
        }

        legend.details.hidden = false;
        legend.summary.textContent = title;
        legend.list.replaceChildren(...items.map(({ color, label, symbol }) => {
            const item = L.DomUtil.create('li');
            const swatch = L.DomUtil.create('span', 'legend-swatch', item);
            swatch.setAttribute('aria-hidden', 'true');
            if (symbol === 'star') {
                swatch.classList.add('legend-swatch-star');
                swatch.style.color = color;
                swatch.textContent = '★';
            } else {
                if (symbol === 'line') swatch.classList.add('legend-swatch-line');
                swatch.style.backgroundColor = color;
            }
            const text = L.DomUtil.create('span', '', item);
            text.textContent = label;
            return item;
        }));
        legend.button.hidden = !action;
        legend.button.textContent = action?.label || '';
        legend.button.onclick = action?.onClick || null;
    };
})();
