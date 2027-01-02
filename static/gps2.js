(() => {
    const el = id => document.getElementById(id);
    const viewer = el('viewer');
    const maxBytes = 64 * 1024 * 1024;
    const points = new Map();
    let map, project, imageUrl, fix, watch, watchGeneration = 0, tracking = false;
    let scale = 1, fit = 1, left = 0, top = 0;
    let storeTimer, lastLayout;
    let compassActive = false, compassHeading = null, compassListener = null;
    let lastCompassUpdate = -Infinity, compassTimer, lastOrientation, permissionGeneration = 0;
    let compassStats = {absolute: 0, relative: 0, valid: 0, empty: 0};
    const compassButton = el('compass');
    const compassArrow = el('compass-arrow');
    // UTM sheets are aligned to grid north, which differs slightly from true north.
    function gridConvergence(longitude, latitude) {
        if (!map || !Number.isFinite(longitude) || !Number.isFinite(latitude)) return 0;
        const centralMeridian = (map.ref.epsg - 32600) * 6 - 183;
        const radians = Math.PI / 180;
        return Math.atan(Math.tan((longitude - centralMeridian) * radians) *
            Math.sin(latitude * radians)) / radians;
    }
    function screenAngle() {
        return Number.isFinite(screen.orientation?.angle) ? screen.orientation.angle :
            (Number.isFinite(window.orientation) ? window.orientation : 0);
    }
    function sensorHeading(event) {
        const angle = screenAngle();
        if (Number.isFinite(event.webkitCompassHeading) &&
            (event.webkitCompassAccuracy === undefined || event.webkitCompassAccuracy >= 0))
            return (event.webkitCompassHeading + angle + 360) % 360;
        if (event.absolute !== true || ![event.alpha,event.beta,event.gamma].every(Number.isFinite)) return null;
        const rad = Math.PI / 180;
        const [a,b,g,t] = [event.alpha,event.beta,event.gamma,angle].map(v => v * rad);
        const east = (Math.cos(a)*Math.cos(g)-Math.sin(a)*Math.sin(b)*Math.sin(g))*Math.sin(t)
            - Math.cos(b)*Math.sin(a)*Math.cos(t);
        const north = (Math.sin(a)*Math.cos(g)+Math.cos(a)*Math.sin(b)*Math.sin(g))*Math.sin(t)
            + Math.cos(a)*Math.cos(b)*Math.cos(t);
        if (Math.hypot(east,north) < 0.1) return null;
        return (Math.atan2(east,north)/rad + 360) % 360;
    }
    function drawCompass() {
        const shown = compassActive && compassHeading !== null && fix &&
            !el('position').hidden && Number.isFinite(fix.latitude) && Number.isFinite(fix.longitude);
        compassArrow.hidden = !shown;
        if (!shown) return;
        const bearing = (compassHeading - gridConvergence(fix.longitude, fix.latitude) + 360) % 360;
        compassArrow.style.transform = `translateX(-50%) rotate(${bearing}deg)`;
    }
    function onCompassOrientation(event) {
        if (!compassActive || document.hidden) return;
        if (event.type === 'deviceorientationabsolute' || event.absolute === true) compassStats.absolute++;
        else compassStats.relative++;
        if (![event.alpha,event.beta,event.gamma].every(Number.isFinite)) compassStats.empty++;
        const bearing = sensorHeading(event);
        if (bearing === null) return;
        compassStats.valid++;
        lastOrientation = event;
        const now = performance.now();
        if (now - lastCompassUpdate < 100) return;
        lastCompassUpdate = now;
        compassHeading = bearing;
        clearTimeout(compassTimer);
        drawCompass();
        el('compass-status').textContent = `Facing ${Math.round(bearing)}° (device)`;
    }
    function compassUnavailable() {
        compassHeading = null;
        lastOrientation = null;
        drawCompass();
        el('compass-status').textContent = 'Compass unavailable. Try another browser.';
    }
    function stopCompassListener() {
        clearTimeout(compassTimer);
        lastOrientation = null;
        lastCompassUpdate = -Infinity;
        if (compassListener) for (const type of compassListener) window.removeEventListener(type, onCompassOrientation);
        compassListener = null;
        compassHeading = null;
        drawCompass();
    }
    function startCompassListener() {
        if (!compassActive || document.hidden || !tracking || !map) return;
        stopCompassListener();
        compassStats = {absolute: 0, relative: 0, valid: 0, empty: 0};
        compassListener = ['deviceorientationabsolute', 'deviceorientation'];
        for (const type of compassListener) window.addEventListener(type, onCompassOrientation, {passive: true});
        el('compass-status').textContent = 'Waiting for an absolute compass reading…';
        compassTimer = setTimeout(compassUnavailable, 10000);
    }
    function setCompass(next) {
        permissionGeneration++;
        compassActive = next;
        compassButton.setAttribute('aria-pressed', String(next));
        compassButton.textContent = next ? 'Compass on' : 'Compass off';
        if (next) startCompassListener();
        else { stopCompassListener(); el('compass-status').textContent = ''; }
    }
    compassButton.onclick = async () => {
        if (compassActive) { setCompass(false); return; }
        if (!window.isSecureContext || !tracking || !map ||
            !('DeviceOrientationEvent' in window)) {
            el('compass-status').textContent = 'Compass unavailable. Try another browser.';
            return;
        }
        const generation = ++permissionGeneration;
        if (typeof DeviceOrientationEvent.requestPermission === 'function') {
            try {
                const permission = await DeviceOrientationEvent.requestPermission(true);
                if (permission !== 'granted' && !/Android/i.test(navigator.userAgent)) throw Error('denied');
            } catch {
                if (!/Android/i.test(navigator.userAgent)) {
                    el('compass-status').textContent = 'Compass unavailable. Try another browser.';
                    return;
                }
            }
        }
        if (generation === permissionGeneration && tracking) setCompass(true);
    };
    function refreshCompassOrientation() {
        if (!lastOrientation) return;
        lastCompassUpdate = -Infinity;
        onCompassOrientation(lastOrientation);
    }
    window.addEventListener('orientationchange', refreshCompassOrientation);
    screen.orientation?.addEventListener?.('change', refreshCompassOrientation);

    // Both exported and imported files go through the same bounds and dimension checks.
    async function readMetadata(blob) {
        if (blob.size > maxBytes) throw Error('This PNG is too large to open.');
        const bytes = await blob.slice(0, 8192).arrayBuffer();
        const view = new DataView(bytes);
        if (view.byteLength < 33 || view.getUint32(0) !== 0x89504e47 ||
            view.getUint32(4) !== 0x0d0a1a0a || view.getUint32(12) !== 0x49484452)
            throw Error('Choose a PNG exported by MGRS Maps LT.');
        const width = view.getUint32(16), height = view.getUint32(20);
        for (let i = 8; i + 12 <= view.byteLength;) {
            const size = view.getUint32(i);
            if (size > view.byteLength - i - 12) break;
            if (view.getUint32(i + 4) === 0x74455874) {
                const value = new TextDecoder().decode(bytes.slice(i + 8, i + 8 + size));
                if (value.startsWith('MGRS-Map\0')) {
                    let ref;
                    try { ref = JSON.parse(value.slice(9)); }
                    catch { throw Error('This PNG has invalid map coordinates.'); }
                    const valid = seq => Array.isArray(seq) && seq.length === 4 && seq.every(Number.isFinite);
                    if (ref?.version !== 1 || ![32634, 32635].includes(ref.epsg) ||
                        !valid(ref.frame) || !valid(ref.bounds) || width > 6000 || height > 6000 || width * height > 30_000_000)
                        throw Error('This PNG has invalid map coordinates.');
                    const [x,y,w,h] = ref.frame;
                    const [west,south,east,north] = ref.bounds;
                    if (!(width && height && x >= 0 && y >= 0 && w > 0 && h > 0 &&
                        x + w <= width && y + h <= height &&
                        west >= 100000 && east <= 900000 && east > west &&
                        south >= 5700000 && north <= 6500000 && north > south))
                        throw Error('This PNG has invalid map bounds.');
                    return {blob, ref, width, height};
                }
            }
            i += size + 12;
        }
        throw Error('This PNG has no map coordinates. Generate a new PNG in the map tool.');
    }

    async function readMap(blob) {
        if (blob.size > maxBytes) throw Error('This image is too large to open.');
        const header = new Uint8Array(await blob.slice(0,12).arrayBuffer());
        const png = header[0]===137 && header[1]===80 && header[2]===78 && header[3]===71;
        const jpeg = header[0]===255 && header[1]===216 && header[2]===255;
        const webp = String.fromCharCode(...header.slice(0,4))==='RIFF' &&
            String.fromCharCode(...header.slice(8,12))==='WEBP';
        if (!png && !jpeg && !webp) throw Error('Choose a PNG, JPEG or WebP map.');
        if (png) {
            try { return await readMetadata(blob); } catch {}
        }
        const url = URL.createObjectURL(blob);
        try {
            const image = new Image();
            image.src = url;
            await bounded(image.decode(), 'Image decoding timed out.', 20000);
            const width = image.naturalWidth, height = image.naturalHeight;
            const result = window.readMapQR(image);
            if (!result) throw Error('No map coordinates found. Use an original or uncropped generated map.');
            const ref = window.decodeMapQR(result, width, height);
            return {blob, ref, width, height};
        } finally { URL.revokeObjectURL(url); }
    }

    function bounded(promise, message, ms = 10000) {
        let timer;
        return Promise.race([promise, new Promise((_, reject) => {
            timer = setTimeout(() => reject(Error(message)), ms);
        })]).finally(() => clearTimeout(timer));
    }

    const database = new Promise((resolve, reject) => {
        const request = indexedDB.open('mgrs-gps2', 1);
        request.onupgradeneeded = () => request.result.createObjectStore('maps');
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
        request.onblocked = () => reject(Error('Map storage is blocked by another tab.'));
    });
    database.catch(() => {}); // The viewer still works if browser storage is unavailable.
    async function savedMap(next, key = 'latest') {
        const db = await bounded(database, 'Map storage did not open.');
        return bounded(new Promise((resolve, reject) => {
            const transaction = db.transaction('maps', next ? 'readwrite' : 'readonly');
            const store = transaction.objectStore('maps');
            const request = next ? store.put(next, key) : store.get(key);
            transaction.oncomplete = () => resolve(request.result);
            transaction.onabort = () => reject(transaction.error);
            transaction.onerror = () => reject(transaction.error);
        }), 'Map storage did not respond.');
    }

    const offline = 'serviceWorker' in navigator ? (async () => {
        if (!navigator.serviceWorker.controller) {
            await navigator.serviceWorker.register('/gps2/sw.js');
            await navigator.serviceWorker.ready;
        } else {
            // An offline launch must not wait for a network update check.
            navigator.serviceWorker.register('/gps2/sw.js').catch(() => {});
        }
        const assets = ['/gps2/', '/static/gps2.js', '/static/gps2.css', '/static/gps-projection.js', '/static/gps2-qr-library.js', '/static/gps2-qr.js'];
        for (const name of (await caches.keys()).filter(key => key.startsWith('mgrs-gps2-'))) {
            const cache = await caches.open(name);
            if ((await Promise.all(assets.map(path => cache.match(path === '/gps2/' ? path : document.querySelector(`[src^="${path}"], [href^="${path}"]`)?.getAttribute('src') || document.querySelector(`[href^="${path}"]`)?.getAttribute('href') || path)))).every(Boolean)) return true;
        }
        return false;
    })().catch(() => false) : Promise.resolve(false);

    function currentView() {
        return {
            zoom: scale / fit,
            x: (viewer.clientWidth / 2 - left) / scale / map.width,
            y: (viewer.clientHeight / 2 - top) / scale / map.height,
        };
    }

    function saveView() {
        lastLayout = currentView();
        clearTimeout(storeTimer);
        storeTimer = setTimeout(() => {
            try {
                localStorage.setItem('mgrs-gps2-view', JSON.stringify(lastLayout));
            } catch {}
        }, 120);
    }

    function draw(save = true) {
        const bound = (offset, full, shown) => shown <= full ? (full - shown) / 2 : Math.max(full - shown, Math.min(0, offset));
        left = bound(left, viewer.clientWidth, map.width * scale);
        top = bound(top, viewer.clientHeight, map.height * scale);
        el('sheet').style.transform = `translate(${left}px,${top}px) scale(${scale})`;
        el('dot').style.transform = `translate(-50%, -50%) scale(${1 / scale})`;
        if (save) saveView();
    }

    function zoom(factor, x, y, previousX = x, previousY = y) {
        if (!map || !Number.isFinite(factor) || factor <= 0) return;
        const next = Math.max(fit, Math.min(3, scale * factor));
        left = x - (previousX - left) * next / scale;
        top = y - (previousY - top) * next / scale;
        scale = next;
        draw();
    }

    function layout(view = {}) {
        fit = Math.min(viewer.clientWidth / map.width, viewer.clientHeight / map.height);
        const finite = (value, fallback) => Number.isFinite(value) ? value : fallback;
        scale = Math.max(fit, Math.min(3, fit * finite(view.zoom, 1)));
        left = viewer.clientWidth / 2 - map.width * scale * finite(view.x, .5);
        top = viewer.clientHeight / 2 - map.height * scale * finite(view.y, .5);
        draw(false);
        lastLayout = currentView();
    }

    async function display(next, restore = false) {
        const url = URL.createObjectURL(next.blob);
        const decoder = new Image();
        decoder.src = url;
        try { await bounded(decoder.decode(), 'Image decoding timed out.', 20000); }
        catch { URL.revokeObjectURL(url); throw Error('This image could not be decoded.'); }
        clearTimeout(storeTimer);
        if (imageUrl) URL.revokeObjectURL(imageUrl);
        imageUrl = url;
        map = next;
        project = proj4('EPSG:4326', `+proj=utm +zone=${map.ref.epsg - 32600} +datum=WGS84 +units=m`);
        el('image').src = url;
        el('image').width = map.width;
        el('image').height = map.height;
        viewer.hidden = false;
        document.body.dataset.mapReady = 'yes';
        el('locate').disabled = false;
        let view;
        try { if (restore) view = JSON.parse(localStorage.getItem('mgrs-gps2-view')); } catch {}
        layout(view || {});
        if (!restore) saveView();
        drawPosition();
        compassButton.disabled = !tracking;
        if (compassActive) startCompassListener();
    }

    async function ready(available) {
        el('status').textContent = 'Map ready.';
        const installed = await Promise.race([offline, new Promise(resolve => setTimeout(() => resolve(false), 6000))]);
        el('status').textContent = available && installed ? 'Available offline' : 'Map ready. Offline saving is unavailable.';
    }

    async function open(blob) {
        const next = await readMap(blob);
        await display(next);
        let available = false;
        try { await savedMap(next); available = true; } catch {}
        await ready(available);
    }

    function drawPosition() {
        if (!map || !fix) { drawCompass(); return; }
        const {longitude, latitude, accuracy} = fix;
        const [easting, northing] = project.forward([longitude, latitude]);
        const [west, south, east, north] = map.ref.bounds;
        const [x,y,width,height] = map.ref.frame;
        const inside = easting >= west && easting <= east && northing >= south && northing <= north;
        el('position').hidden = !inside;
        el('centre').disabled = !inside;
        el('location').textContent = inside ? `Location accuracy ±${Math.round(accuracy)} m` : 'You are outside this map.';
        if (!inside) { drawCompass(); return; }
        const px = x + (easting - west) / (east - west) * width;
        const py = y + (north - northing) / (north - south) * height;
        for (const id of ['dot', 'accuracy']) {
            el(id).style.left = px + 'px';
            el(id).style.top = py + 'px';
        }
        el('accuracy').style.width = Math.min(width * 2, 2 * accuracy * width / (east - west)) + 'px';
        el('accuracy').style.height = Math.min(height * 2, 2 * accuracy * height / (north - south)) + 'px';
        drawCompass();
    }

    function stopWatch() {
        watchGeneration++;
        if (watch !== undefined) navigator.geolocation.clearWatch(watch);
        watch = undefined;
    }

    function startWatch() {
        stopWatch();
        if (!navigator.geolocation || !window.isSecureContext) {
            setTracking(false);
            el('location').textContent = 'Location needs a secure browser connection.';
            return;
        }
        const generation = watchGeneration;
        fix = undefined;
        el('position').hidden = true;
        el('centre').disabled = true;
        el('location').textContent = 'Finding your location…';
        watch = navigator.geolocation.watchPosition(({coords}) => {
            if (generation !== watchGeneration) return;
            if (![coords.longitude, coords.latitude, coords.accuracy].every(Number.isFinite) ||
                coords.accuracy < 0 || Math.abs(coords.latitude) > 90 || Math.abs(coords.longitude) > 180) return;
            fix = coords;
            drawPosition();
        }, error => {
            if (generation !== watchGeneration) return;
            fix = undefined;
            el('position').hidden = true;
            el('centre').disabled = true;
            el('location').textContent = error.code === 1 ?
                'Location is blocked. Allow it in your browser and try again.' : 'Waiting for a location fix…';
            if (error.code === 1) setTracking(false);
        }, {enableHighAccuracy: true, maximumAge: 0, timeout: 15000});
    }

    function setTracking(next) {
        tracking = next;
        compassButton.disabled = !next;
        if (!next) setCompass(false);
        el('locate').textContent = next ? 'Stop location' : 'Use my location';
        el('locate').setAttribute('aria-pressed', String(next));
        try { localStorage.setItem('mgrs-gps2-active', next ? 'yes' : 'no'); } catch {}
        if (next) { if (!document.hidden) startWatch(); }
        else {
            stopWatch();
            fix = undefined;
            el('position').hidden = true;
            el('centre').disabled = true;
            drawCompass();
        }
    }

    el('locate').onclick = () => {
        el('location').textContent = '';
        setTracking(!tracking);
    };
    document.addEventListener('visibilitychange', () => {
        if (!tracking) return;
        if (document.hidden) { stopWatch(); stopCompassListener(); }
        else { startWatch(); if (compassActive) startCompassListener(); }
    });
    window.addEventListener('pageshow', event => {
        if (event.persisted && tracking) { startWatch(); if (compassActive) startCompassListener(); }
    });
    function persistView() {
        if (!map || !lastLayout) return;
        clearTimeout(storeTimer);
        try { localStorage.setItem('mgrs-gps2-view', JSON.stringify(lastLayout)); } catch {}
    }
    document.addEventListener('visibilitychange', () => {
        if (document.hidden) persistView();
    });
    window.addEventListener('pagehide', () => {
        stopWatch();
        stopCompassListener();
        persistView();
    });
    el('centre').onclick = () => {
        left = viewer.clientWidth / 2 - parseFloat(el('dot').style.left) * scale;
        top = viewer.clientHeight / 2 - parseFloat(el('dot').style.top) * scale;
        draw();
    };
    new ResizeObserver(() => {
        if (!map || !viewer.clientWidth || !viewer.clientHeight) return;
        layout(lastLayout || {});
    }).observe(viewer);

    const centerZoom = factor => zoom(factor, viewer.clientWidth / 2, viewer.clientHeight / 2);
    el('in').onclick = () => centerZoom(1.4);
    el('out').onclick = () => centerZoom(1 / 1.4);
    viewer.addEventListener('wheel', event => {
        if (event.target.closest('button')) return;
        event.preventDefault();
        const rect = viewer.getBoundingClientRect();
        zoom(event.deltaY < 0 ? 1.15 : 1 / 1.15, event.clientX - rect.x, event.clientY - rect.y);
    }, {passive: false});

    viewer.onpointerdown = event => {
        if (event.target.closest('button') || points.size >= 2 || event.button !== 0) return;
        viewer.setPointerCapture(event.pointerId);
        points.set(event.pointerId, [event.clientX, event.clientY]);
    };
    viewer.onpointermove = event => {
        if (!points.has(event.pointerId)) return;
        const before = points.get(event.pointerId);
        const after = [event.clientX, event.clientY];
        points.set(event.pointerId, after);
        const other = [...points].find(([id]) => id !== event.pointerId)?.[1];
        if (!other) {
            left += after[0] - before[0];
            top += after[1] - before[1];
            draw();
            return;
        }
        const rect = viewer.getBoundingClientRect();
        const distance = point => Math.hypot(point[0] - other[0], point[1] - other[1]);
        zoom(distance(after) / distance(before),
             (after[0] + other[0]) / 2 - rect.x, (after[1] + other[1]) / 2 - rect.y,
             (before[0] + other[0]) / 2 - rect.x, (before[1] + other[1]) / 2 - rect.y);
    };
    viewer.onpointerup = viewer.onpointercancel = viewer.onlostpointercapture = event => points.delete(event.pointerId);

    function showUploadChoice(message = '') {
        el('upload-choice').hidden = false;
        document.body.dataset.uploadChoice = 'yes';
        el('upload-error').textContent = message;
    }
    function hideUploadChoice() {
        el('upload-choice').hidden = true;
        delete document.body.dataset.uploadChoice;
    }
    el('upload-start').onclick = el('open').onclick = () => el('file').click();
    el('file').onchange = async () => {
        const [file] = el('file').files;
        el('file').value = '';
        if (!file) return;
        el('open').disabled = el('upload-start').disabled = true;
        try { await open(file); hideUploadChoice(); }
        catch (error) {
            el('status').textContent = error.message;
            if (!map) showUploadChoice(error.message);
        }
        finally { el('open').disabled = el('upload-start').disabled = false; }
    };

    async function chooseGenerated(blob) {
        await readMap(blob);
        const thumbnail = URL.createObjectURL(blob);
        el('generated-thumbnail').src = thumbnail;
        el('generated-choice').hidden = false;
        document.body.dataset.choosingMap = 'yes';
        return new Promise(resolve => {
            const finish = file => {
                el('generated-choice').hidden = true;
                delete document.body.dataset.choosingMap;
                URL.revokeObjectURL(thumbnail);
                el('generated-thumbnail').removeAttribute('src');
                el('file').removeEventListener('change', select);
                el('file').removeEventListener('cancel', cancel);
                resolve(file);
            };
            const select = event => {
                event.stopImmediatePropagation();
                const file = el('file').files[0];
                el('file').value = '';
                if (file) finish(file);
            };
            const cancel = () => { el('use-generated').focus(); };
            el('file').addEventListener('change', select, true);
            el('file').addEventListener('cancel', cancel);
            el('use-generated').onclick = () => finish(blob);
            el('upload-another').onclick = () => el('file').click();
        });
    }

    (async () => {
        el('open').disabled = true;
        let failure;
        const exported = /^#([a-f0-9]{12})\/([A-Za-z0-9_-]{20,128})$/.exec(location.hash);
        // Explicit entry marker; legacy export links remain generator entries.
        const fromGenerator = new URLSearchParams(location.search).get('from') === 'generator' || Boolean(exported);
        document.body.dataset.entrySource = fromGenerator ? 'generator' : 'direct';
        document.body.dataset.entryExport = exported ? 'available' : 'none';
        if (exported) {
            try {
                const generated = await savedMap(undefined, 'generated').catch(() => null);
                if (generated?.job === exported[1] && generated.blob instanceof Blob) {
                    await open(await chooseGenerated(generated.blob));
                } else {
                    const response = await fetch(`/print-file/${exported[1]}/map.png?token=${exported[2]}`, {
                        signal: AbortSignal.timeout(60000),
                    });
                    if (!response.ok || response.headers.get('content-type')?.split(';')[0] !== 'image/png')
                        throw Error('The new map is unavailable or has expired.');
                    const blob = await response.blob();
                    await readMap(blob);
                    await savedMap({job: exported[1], blob}, 'generated').catch(() => {});
                    await open(await chooseGenerated(blob));
                }
            } catch { failure = 'The new map could not be opened.'; }
            finally {
                // Keep the token through an interrupted load, then remove it from this history entry.
                history.replaceState(null, '', location.pathname);
            }
        }
        if (!map) {
            try {
                const stored = await savedMap();
                if (stored) {
                    await display(await readMap(stored.blob), true);
                    await ready(true);
                    if (failure) el('status').textContent = failure + ' Showing the saved map.';
                } else showUploadChoice(failure);
            } catch { showUploadChoice('The saved map could not be opened.'); }
        }
        el('open').disabled = false;
        try {
            if (map && (localStorage.getItem('mgrs-gps2-active') ?? sessionStorage.getItem('mgrs-gps2-active')) === 'yes' &&
                (await navigator.permissions.query({name:'geolocation'})).state === 'granted')
                setTracking(true);
        } catch {}
    })();
})();
