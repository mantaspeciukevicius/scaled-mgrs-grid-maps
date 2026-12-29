'use strict';
const styles = {
    street: {base:'osm', overlays:{}},
    topographic: {base:'topo', overlays:{}},
    forest: {base:'osm', overlays:{contours:.85}},
    orienteering: {base:'blank', overlays:{forest:.7,water:1,tracks:1,roads:1,contours:.85,names:1}},
    aerial: {base:'aerial', overlays:{}},
    hybrid: {base:'aerial', overlays:{roads:.85,tracks:.9,names:1}},
};

$('style').onchange=()=>{
    const style=styles[$('style').value];
    if(!style)return;
    if($('base').value!==style.base)return;
    for(const input of document.querySelectorAll('#overlays input[type=checkbox]')){
        const opacity=style.overlays[input.value];
        input.checked=!input.disabled && opacity!==undefined;
        if(input.checked)$(input.value+'-opacity').value=opacity*100;
    }
    $('contours').checked=!!contourOverlayControl()?.checked;
    syncContourInterval();
    clearExportLinks();
};

$('base').onchange=()=>{
    updateImageryDate();
    $('style').value='';
    last=null;
    clearPrintImage();
    $('summary').textContent='Choose a print style for this source.';
    syncOverlayCompatibility();
    updateStyles();
    syncContourInterval();
    syncPreviewAction();
};

async function checkSources() {
    const list=$('sourcechecklist');
    const status=$('sourcecheckstatus');
    const p=payload();
    const signal=operationController.signal;
    const rows=baseCatalog.map(base=>{
        const row=document.createElement('li');
        const label=sourceLabels[base.id];
        row.textContent=`${label}: ${base.available?'Waiting':'Disabled'}`;
        return {base,row,label};
    });
    list.replaceChildren(...rows.map(item=>item.row));
    status.textContent=`Checking at ${p.lat.toFixed(5)}, ${p.lon.toFixed(5)}…`;
    let passed=0,failed=0;
    for(const {base,row,label} of rows){
        if(signal.aborted)break;
        if(!base.available)continue;
        row.textContent=`${label}: Checking…`;
        try {
            const {blob,job}=await renderMap('viewport',{...p,base:base.id,overlays:{},width:320,zoom:.5},25000);
            const image=await createImageBitmap(blob);
            image.close();
            row.textContent=`${label}: Rendered [map job ${job}]`;
            passed++;
        }catch(error){
            if(signal.aborted){row.textContent=`${label}: Stopped`;break;}
            showError(row,error); if(!error.technical)row.prepend(label+" · ");
            failed++;
        }
    }
    status.textContent=`${signal.aborted?'Stopped. ':''}${passed} rendered, ${failed} failed at ${p.lat.toFixed(5)}, ${p.lon.toFixed(5)}`;
}

$('checksources').onclick=()=>task(checkSources);

const startup=$('startup-map');
const startupReady=startup?paint(viewImage,new Blob(
    [decodeBytes(JSON.parse(startup.textContent))],{type:'image/jpeg'}
)).then(()=>{
    const p={...payload(),base:'osm',overlays:{},grid:false};
    viewLast={p,zoom:viewZoom};
    $('printrect').hidden=false;
    setPrintRectangle(viewZoom);
    $('viewstatus').textContent='';
    $('summary').textContent='Select Update preview to render the print sheet.';
}).catch(()=>{
    console.warn('MGRS Maps LT generator: startup image could not be decoded');
}):Promise.resolve();

function updateStyles(){
    for(const option of $('style').options){
        const style=styles[option.value];
        if(!style)continue;
        const base=[...$('base').options].find(option=>option.value===style.base);
        option.disabled=!base || base.disabled || style.base!==$('base').value || Object.keys(style.overlays).some(layer=>{
            const control=$(layer+'-opacity');
            return !control || control.disabled;
        });
    }
}

Promise.all([healthReady,sourcesReady,startupReady]).then(()=>{
    restoreSharedSettings();
    updateImageryDate();
    syncOverlayCompatibility();
    updateStyles();
    syncContourInterval();
    syncPreviewAction();
    return task(async()=>{
        if(!forceRaster || !viewLast || JSON.stringify(viewLast.p)!==JSON.stringify(navigationSettings(payload()))){
            await workspace();
        }
    });
}).catch(error=>{ showError($('status'),error); });
