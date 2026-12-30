'use strict';
const cancelButtons=[...document.querySelectorAll('.cancel-operation')];
for(const button of cancelButtons){
    button.onclick=()=>{
        operationController?.abort();
        cancelRender(activeRenderJob);
    };
}

async function task(fn) {
    if(busy)return;
    if(zoomTimer&&fn!==finishZoom){
        clearTimeout(zoomTimer);
        zoomTimer=null;
        viewZoom=viewLast.zoom;
        resetViewTransform();
    }
    busy=true;
    const controller=new AbortController();
    operationController=controller;
    activeRenderJob=undefined;
    const buttons=[...document.querySelectorAll('button:not(.cancel-operation)')];
    for(const button of buttons)button.disabled=true;
    for(const button of cancelButtons)button.hidden=false;
    $('retrywithoutterrain').hidden=true;
    $('retrylocal').hidden=true;
    $('status').textContent='Working…';
    $('status').classList.add('loading-dots');
    syncPreviewAction();
    try {
        await fn();
        $('status').textContent=controller.signal.aborted?'Stopped.':'';
    }catch(error){
        if(controller.signal.aborted) $('status').textContent='Stopped.';
        else showError($('status'),error);
        if (!controller.signal.aborted && !error.reported) reportClientError('ui');
        if (!controller.signal.aborted && error.providerFailure) offerLocalMap();
        if (!controller.signal.aborted && error.terrainCoverage) $('retrywithoutterrain').hidden=false;
    }finally{
        operationController=null;
        $('status').classList.remove('loading-dots');
        busy=false;
        for(const button of cancelButtons)button.hidden=true;
        for(const button of buttons)button.disabled=false;
        syncPreviewAction();
        if(printViewportPending)queueMicrotask(refreshPrintViewport);
    }
}
function clearPrintImage() {
    $('retrywithoutterrain').hidden=true;
    $('retrylocal').hidden=true;
    printContext?.bitmap?.close();
    printContext=null;
    dragCanvas.hidden=true;
    $('preview').hidden=true;
    clearExportLinks();
    $('directpreview').hidden=true;
    $('directpreview').removeAttribute('href');
}

async function preview(p=payload(), loadingMessage='Rendering preview…') {
    if(p.overlays?.contours){
        $('contours').checked=true;
        p={...p,contours:true};
    }
    syncContourInterval();
    if(!$('base').value)throw Error('Choose a map source in step 2.');
    if(!$('style').value)throw Error('Choose a print style in step 2.');
    $('printpanel').hidden=false;
    $('previewloading').textContent=loadingMessage;
    $('previewloading').hidden = false;
    let s;
    try {
        s=await paintMap($('preview'),'preview',p);
    } finally {
        $('previewloading').hidden = true;
    }
    showCentre(p.lat,p.lon);
    last=p;
    clearExportLinks();
    preparePrintDrag(s);
    $('summary').textContent=`${s.map_mm.join(' × ')} mm | ${s.grid_mm} mm grid`;
    $('coords').textContent=s.center_mgrs_10m;
    if (p.grid && s.grid_zones?.length === 2) {
        $('coords').textContent += ' · Red dashed line at 24°E. Use zone 34 west of it and zone 35 east of it.';
    }
}
$('settings').addEventListener('submit',e=>{e.preventDefault();task(()=>preview());});
$('retrywithoutterrain').onclick = () => task(() => {
    $('contours').checked = false;
    for (const layer of ['contours', 'hillshade']) {
        const input = document.querySelector(`#overlays input[type=checkbox][value="${layer}"]`);
        if (input) input.checked = false;
    }
    $('style').value = 'custom';
    return preview();
});


function offerLocalMap() {
    $('retrylocal').hidden = !baseCatalog.some(base => base.id==='osm' && base.available);
}

$('retrylocal').onclick = () => {
    $('base').value='osm';
    $('base').dispatchEvent(new Event('change', {bubbles:true}));
    $('style').value='custom';
    $('exportstatus').textContent='';
    task(() => preview());
};

const expandedPreview=$('expanded-preview');
const expandedImage=$('expanded-image');
let expandedZoom=1;
function zoomExpandedPreview(factor) {
    expandedZoom=Math.max(1,Math.min(4,expandedZoom*factor));
    expandedImage.style.width=expandedZoom*100+'%';
    $('preview-zoom-out').disabled=expandedZoom===1;
    $('preview-zoom-in').disabled=expandedZoom===4;
}
$('expand-preview').onclick=()=>{
    if($('preview').hidden)return;
    expandedImage.src=$('preview').toDataURL('image/png');
    expandedZoom=1;
    zoomExpandedPreview(1);
    expandedPreview.showModal();
    $('expanded-scroll').scrollTo(0,0);
};
$('preview-zoom-in').onclick=()=>zoomExpandedPreview(1.5);
$('preview-zoom-out').onclick=()=>zoomExpandedPreview(1/1.5);
$('close-expanded-preview').onclick=()=>expandedPreview.close();
expandedPreview.addEventListener('close',()=>expandedImage.removeAttribute('src'));
