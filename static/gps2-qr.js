/* Local QR reader; no network, camera, or georeferencing side effects. */
(function () {
    function scan(image, x, y, width, height, maxSide) {
        const ratio = Math.min(1, maxSide / Math.max(width, height));
        const canvas = document.createElement('canvas');
        canvas.width = Math.max(1, Math.round(width * ratio));
        canvas.height = Math.max(1, Math.round(height * ratio));
        const ctx = canvas.getContext('2d', {willReadFrequently: true});
        ctx.drawImage(image, x, y, width, height, 0, 0, canvas.width, canvas.height);
        const pixels = ctx.getImageData(0, 0, canvas.width, canvas.height);
        const result = jsQR(pixels.data, pixels.width, pixels.height, {inversionAttempts: 'dontInvert'});
        if (!result) return null;
        const corners = {};
        for (const key of ['topLeftCorner','topRightCorner','bottomLeftCorner','bottomRightCorner']) {
            const point = result.location[key];
            corners[key] = {x: x + point.x * width / canvas.width, y: y + point.y * height / canvas.height};
        }
        return {payload: result.data, corners};
    }
    window.decodeMapQR = function (result, width, height) {
        const invalid = () => { throw Error('Invalid map QR or altered map dimensions. Use an uncropped map.'); };
        let payload = result.payload;
        if (typeof payload === 'string' && /^2[0-7][0-9]{24}$/.test(payload)) {
            const code = Number(payload[1]);
            const [pw,ph] = [[210,297],[297,210],[297,420],[420,297]][Math.floor(code/2)];
            const ppm = 300/25.4, w = Math.ceil(pw*ppm), h = Math.ceil(ph*ppm);
            const [west,south,east,north] = payload.slice(2).match(/.{6}/g).map(Number);
            payload = ['M1',34+code%2,west,south+5700000,east,north+5700000,
                Math.round(10*ppm/w*10000),Math.round(10*ppm/h*10000),
                Math.round((pw-10)*ppm/w*10000),Math.round((ph-20)*ppm/h*10000)].join(',');
        }
        if (typeof payload !== 'string' || payload.length >= 60 ||
            !/^M1,(34|35)(,[0-9]{1,7}){8}$/.test(payload)) invalid();
        const [zone, west, south, east, north, left, top, right, bottom] = payload.split(',').slice(1).map(Number);
        if (!(width > 0 && height > 0 && width <= 6000 && height <= 6000 && width*height <= 30000000 &&
            west >= 100000 && west < east && east <= 900000 && south >= 5700000 && south < north && north <= 6500000 &&
            left >= 0 && left < right && right <= 10000 && top >= 0 && top < bottom && bottom <= 10000)) invalid();
        // The printed frame starts 10 mm from each edge; infer original paper geometry.
        const pw = 100000 / left, ph = 100000 / top;
        const paper = [[210,297],[297,210],[297,420],[420,297]].find(([w,h]) => Math.abs(w-pw)<1 && Math.abs(h-ph)<1);
        if (!paper || Math.abs(width/height/(paper[0]/paper[1])-1) > .005 ||
            Math.abs(right/10000-(1-10/paper[0])) > .001 ||
            Math.abs(bottom/10000-(1-20/paper[1])) > .001) invalid();
        // QR location is fixed in the footer. Check its centre and square shape.
        const points = Object.values(result.corners || {});
        if (points.length !== 4 || points.some(p => !Number.isFinite(p.x) || !Number.isFinite(p.y))) invalid();
        const cx = points.reduce((a,p)=>a+p.x,0)/4, cy = points.reduce((a,p)=>a+p.y,0)/4;
        if (![8,9].some(offset => Math.abs(cx/width-(1-offset/paper[0])) <= 2/paper[0] &&
            Math.abs(cy/height-(1-offset/paper[1])) <= 2/paper[1])) invalid();
        return {version:1, epsg:32600+zone, bounds:[west,south,east,north],
            frame:[left*width/10000,top*height/10000,(right-left)*width/10000,(bottom-top)*height/10000]};
    };
    window.readMapQR = function (image) {
        const w = image.naturalWidth || image.width, h = image.naturalHeight || image.height;
        if (!Number.isInteger(w) || !Number.isInteger(h) || w < 1 || h < 1 ||
            w > 6000 || h > 6000 || w*h > 30000000) throw Error('Invalid map image dimensions.');
        const x = Math.floor(w * .90), y = Math.floor(h * .90);
        return scan(image, x, y, w-x, h-y, 600) || scan(image, 0, 0, w, h, 3000);
    };
})();
