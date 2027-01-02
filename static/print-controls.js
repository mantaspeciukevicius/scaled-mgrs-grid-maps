'use strict';
function previewIsCurrent() {
    return last!==null && !$('preview').hidden && JSON.stringify(last)===JSON.stringify(payload());
}

function syncPreviewAction() {
    if(!busy)updateCoverage();
    const form=$('settings');
    const button=$('updatepreview');
    const prompt=$('previewprompt');
    const valid=form.matches(':valid')&&!$('base').selectedOptions[0]?.disabled
        &&!$('style').selectedOptions[0]?.disabled;
    const current=valid&&previewIsCurrent();
    button.disabled=busy||!valid;
    button.classList.toggle('preview-next',valid&&!busy&&!current);
    button.textContent=last?'1. Update preview':'1. Generate preview';
    prompt.hidden=busy||current;
    prompt.textContent=valid?'Select button 1 to see your map.':'Choose a map source and print style in step 2.';
    const prepare = $('preparefiles');
    prepare.hidden=busy||!current||!$('download').hidden||!$('exportprogress').hidden;
    prepare.classList.toggle('preview-next', !prepare.hidden && !busy);
}

let expiryTimer;

function clearExportLinks() {
    clearTimeout(expiryTimer);
    $('fileexpiry').hidden=true;
    $('pdfhint').hidden=true;
    for(const id of ['fullimage','directpdf','download','gpsmap']){
        $(id).hidden=true;
        $(id).removeAttribute('href');
    }
    syncPreviewAction();
}

function contourOverlayControl() {
    return document.querySelector('#overlays input[type=checkbox][value=contours]');
}

function syncContourInterval() {
    const builtIn = baseHasContours();
    const custom = contourOverlayControl();
    $('contour-row').hidden = builtIn;
    if (custom) custom.closest('label').hidden = builtIn;
    if (builtIn) {
        $('contours').checked = false;
        if (custom) custom.checked = false;
    }
    $('contour-interval').hidden = builtIn || !$('contours').checked;
}

$('settings').addEventListener('change',event=>{
    const overlay=contourOverlayControl();
    if(event.target.id==='contours'){
        if(overlay&&!$('contours').checked)overlay.checked=false;
        syncContourInterval();
    }else if(event.target===overlay){
        $('contours').checked=overlay.checked;
        syncContourInterval();
    }
    if(event.target.matches('#lat,#lon,#paper,#orientation,#scale,#contours,#grid,#interval,#base,#style,#overlays input')){
        $('retrywithoutterrain').hidden=true;
        $('retrylocal').hidden=true;
        clearExportLinks();
    }
    if(event.target.matches('#lat,#lon,#mode'))updateImageryDate();
    if(viewLast&&event.target.matches('#paper,#orientation,#scale')){
        refreshPrintViewport();
    }
});

// Store the exact exported PNG separately from the active navigation map.
$('gpsmap').addEventListener('click', async event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return;
    const link = $('gpsmap');
    const destination = link.href;
    const job = new URL(destination).hash.slice(1).split('/')[0];
    if (!/^[a-f0-9]{12}$/.test(job)) return;
    event.preventDefault();
    if (link.dataset.transferring) return;
    link.dataset.transferring = 'yes';
    const original = link.textContent;
    link.textContent = 'Opening GPS map…';
    let db;
    try {
        const response = await fetch($('fullimage').href, {signal: AbortSignal.timeout(60000)});
        if (!response.ok || response.headers.get('content-type')?.split(';')[0] !== 'image/png')
            throw Error('Map unavailable');
        const blob = await response.blob();
        if (blob.size > 64 * 1024 * 1024) throw Error('Map too large');
        await new Promise((resolve, reject) => {
            const timer = setTimeout(() => reject(Error('Storage timed out')), 10000);
            const request = indexedDB.open('mgrs-gps', 1);
            request.onupgradeneeded = () => request.result.createObjectStore('maps');
            request.onerror = request.onblocked = () => { clearTimeout(timer); reject(Error('Storage unavailable')); };
            request.onsuccess = () => {
                db = request.result;
                const tx = db.transaction('maps', 'readwrite');
                tx.objectStore('maps').put({job, blob}, 'generated');
                tx.oncomplete = () => { clearTimeout(timer); resolve(); };
                tx.onabort = tx.onerror = () => { clearTimeout(timer); reject(Error('Storage unavailable')); };
            };
        });
    } catch { /* The viewer retains its authenticated export fallback. */ }
    finally {
        db?.close();
        delete link.dataset.transferring;
        link.textContent = original;
        location.assign(destination);
    }
});

function exportFilename(settings, job, town) {
    const name = town && Number(settings.lat) === town.lat && Number(settings.lon) === town.lon
        ? town.name.normalize('NFKD').replace(/\p{M}/gu,'').replace(/[^a-zA-Z0-9]+/g,'_').replace(/^_+|_+$/g,'').slice(0,60) : '';
    return ['map',name,Number(settings.lat).toFixed(6),Number(settings.lon).toFixed(6),job].filter(Boolean).join('_');
}

let exportController;
let exportJob;

$('stopexport').onclick = () => {
    exportController?.abort();
    cancelRender(exportJob);
};

$('preparefiles').onclick = async () => {
    if (busy || exportController || !previewIsCurrent()) return;
    const settings = payload();
    const town = selectedTown;
    const controller = new AbortController();
    const {signal} = controller;
    exportController = controller;
    exportJob = undefined;
    clearExportLinks();
    $('exportstatus').textContent = '';
    $('exportprogress').hidden = false;
    $('exportstage').textContent = 'Preparing print files…';
    syncPreviewAction();
    try {
        const response = await startRender('exports', settings, '/pdf', undefined, signal);
        const started = await response.json();
        const job = rememberRender(started, false);
        const downloadAuth={'X-Map-Download-Token':started.download_token};
        const downloadQuery=new URLSearchParams({token:started.download_token});
        exportJob = job;
        const deadline = Date.now() + printWaitMs;
        let poll = 0;
        let blocked = 0;
        while (Date.now() < deadline) {
            signal.throwIfAborted();
            let result;
            try {
                const status = await request(`/map-render/result/${job}/poll/${++poll}`, undefined,
                    'application/json', '/pdf', sourceLabels[settings.base || settings.mode], undefined, job, signal, downloadAuth);
                result = await status.json();
                blocked = 0;
            } catch (error) {
                if (!(error.gatewayBlocked || error.transient) || ++blocked > 3) throw error;
            }
            if (result?.state === 'ready') {
                if (JSON.stringify(payload()) !== JSON.stringify(settings)) {
                    cancelRender(job);
                    $('exportstatus').textContent = 'Map changed. Update the preview and prepare new files.';
                    return;
                }
                const filename = exportFilename(settings, job, town);
                downloadQuery.set('name', filename);
                $('download').download = filename + '.pdf';
                $('download').href = $('directpdf').href = `/print-file/${job}/map.pdf?${downloadQuery}`;
                $('fullimage').href = `/print-file/${job}/map.png?${downloadQuery}`;
                $('gpsmap').href = `/gps/?from=generator#${job}/${started.download_token}`;
                for (const id of ['download','directpdf','fullimage','gpsmap','pdfhint']) $(id).hidden = false;
                const seconds = result.expires_in ?? 900;
                const expires = new Date(Date.now() + seconds * 1000);
                $('fileexpiry').textContent = `Download links expire by ${expires.toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'})}.`;
                $('fileexpiry').hidden = false;
                expiryTimer = setTimeout(() => {
                    clearExportLinks();
                    $('exportstatus').textContent = 'Download links expired. Prepare the files again.';
                }, seconds * 1000);
                return;
            }
            if (result?.state === 'pending') showPrintProgress($('exportstage'), result);
            await waitForPrintPoll(result, signal, deadline);
        }
        throw Error('Print file preparation timed out. Try again.');
    } catch (error) {
        cancelRender(exportJob);
        if(signal.aborted) $('exportstatus').textContent ='File preparation stopped.';
        else showError($('exportstatus'),error);
        if (!signal.aborted && !error.reported) reportClientError('ui');
        if (!signal.aborted && error.providerFailure) offerLocalMap();
        if (!signal.aborted && error.terrainCoverage) $('retrywithoutterrain').hidden=false;
    } finally {
        exportController = undefined;
        exportJob = undefined;
        $('exportprogress').hidden = true;
        syncPreviewAction();
    }
};

