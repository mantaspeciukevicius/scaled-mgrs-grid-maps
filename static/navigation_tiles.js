'use strict';

function createNavigationTiles(view, viewImage, creditLabel) {
    let tilePreload;
    // Keep recently decoded local OSM tiles for short pans and reversals.
    const cache = new Map();

    async function paint(settings, signal, loadLayout) {
        tilePreload?.abort();
        const layout = await loadLayout(settings);
        const {zone, level, width, height, x, y, tilePixels, credit, revision} = layout;
        const columns = width / tilePixels;
        const rows = height / tilePixels;
        const visible = [];
        const surrounding = [];
        const canvas = document.createElement('canvas');
        canvas.width = width * 2;
        canvas.height = height * 2;
        const originX = x - columns / 2;
        const originY = y - rows / 2;

        for (let row = Math.floor(originY); row < Math.ceil(y + rows * 1.5); row++) {
            for (let col = Math.floor(originX); col < Math.ceil(x + columns * 1.5); col++) {
                const inside = col + 1 > x && col < x + columns && row + 1 > y && row < y + rows;
                (inside ? visible : surrounding).push([col, row]);
            }
        }

        async function drawTile(context, [col, row], abortSignal) {
            const url = `/navigation/tile/${zone}/${level}/${col}/${row}?v=${encodeURIComponent(revision)}`;
            abortSignal.throwIfAborted();
            let entry = cache.get(url);
            if (!entry || entry.expires <= performance.now()) {
                const response = await fetch(url,
                    {signal: AbortSignal.any([abortSignal, AbortSignal.timeout(12000)])});
                if (!response.ok) throw Error(`Navigation tile returned HTTP ${response.status}`);
                const bitmap = await createImageBitmap(await response.blob());
                if (abortSignal.aborted) {
                    bitmap.close();
                    abortSignal.throwIfAborted();
                }
                cache.get(url)?.bitmap.close();
                entry = {bitmap, expires: performance.now() + 300000};
            }
            cache.delete(url);
            cache.set(url, entry);
            if (cache.size > 32) {
                const oldest = cache.keys().next().value;
                cache.get(oldest).bitmap.close();
                cache.delete(oldest);
            }
            const left = Math.round((col - originX) * tilePixels);
            const top = Math.round((row - originY) * tilePixels);
            const right = Math.round((col + 1 - originX) * tilePixels);
            const bottom = Math.round((row + 1 - originY) * tilePixels);
            context.drawImage(entry.bitmap, left, top, right - left, bottom - top);
        }

        await Promise.all(visible.map(tile => drawTile(canvas.getContext('2d'), tile, signal)));
        signal.throwIfAborted();
        viewImage.width = canvas.width;
        viewImage.height = canvas.height;
        const context = viewImage.getContext('2d');
        context.drawImage(canvas, 0, 0);
        view.style.aspectRatio = `${width} / ${height}`;
        view.classList.add('tiled-navigation');
        viewImage.hidden = false;
        creditLabel.textContent = credit;

        const distance = ([col, row]) =>
            Math.hypot(col + 0.5 - x - columns / 2, row + 0.5 - y - rows / 2);
        surrounding.sort((first, second) => distance(first) - distance(second));
        const controller = new AbortController();
        tilePreload = controller;
        const preload = async () => {
            while (surrounding.length) {
                const tile = surrounding.shift();
                if (controller.signal.aborted) break;
                await drawTile(context, tile, controller.signal).catch(() => {});
            }
        };
        void preload();
        void preload();
    }

    return {paint, stopPreload: () => tilePreload?.abort()};
}
