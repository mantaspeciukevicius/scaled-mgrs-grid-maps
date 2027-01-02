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
    window.readMapQR = function (image) {
        const w = image.naturalWidth || image.width, h = image.naturalHeight || image.height;
        if (!Number.isInteger(w) || !Number.isInteger(h) || w < 1 || h < 1 ||
            w > 6000 || h > 6000 || w*h > 30000000) throw Error('Invalid map image dimensions.');
        const x = Math.floor(w * .85), y = Math.floor(h * .85);
        return scan(image, x, y, w-x, h-y, 1200) || scan(image, 0, 0, w, h, 3000);
    };
})();
