'use strict';
const $=id=>document.getElementById(id);let busy=false,last=null,start=null,baseCatalog=[],operationController=null;
function baseHasContours() {
    const source = $('base').value;
    if (source === 'legacy') return $('mode').value === 'topo';
    return baseCatalog.some(base => base.id === source && base.includes_contours);
}
const payload=()=>({lat:Number($('lat').value),lon:Number($('lon').value),paper:$('paper').value,landscape:$('orientation').value==='landscape',scale:Number($('scale').value),mode:$('mode').value,grid:$('grid').checked,contours:!baseHasContours()&&$('contours').checked,interval:Number($('interval').value),...(!$('base').value||$('base').value==='legacy'?{}:{base:$('base').value,overlays:Object.fromEntries([...document.querySelectorAll('#overlays input[type=checkbox]:checked')].filter(e=>e.value!=='contours'||!baseHasContours()).map(e=>[e.value,Number($(e.value+'-opacity').value)/100]))})});
const routeLabels={
    '/health':'Service status','/sources':'Map sources','/sheet':'Print settings',
    '/preview':'Print preview','/viewport':'Navigation map','/pdf':'PDF download',
    '/png':'Full-size PNG','/coordinates/places':'Town search','/move':'Move map','/coordinates/decode':'MGRS search','/coordinates/plus-code':'Plus Code search',
};
const sourceLabels={
    blank:'Blank', aerial:'ORT10LT', aerial2:'ORT2LT', topo:'TOP50LKS',
    detail:'GRPK (Geoportal)', osm:'OpenStreetMap', grpk_local:'GRPK (local)',
    local:'Local vectors', hybrid:'ORT10LT hybrid', calibration:'Calibration',
};

function requestUrl(path,data) {
    return data===undefined?path:`${path}?${new URLSearchParams({settings:JSON.stringify(data)})}`;
}

function reportClientError(category, response, job) {
    const validId = id => /^[a-f0-9]{12}$/.test(id || '') ? id : null;
    const event = {category, status: response?.status || null,
        request_id: validId(response?.headers.get('X-Request-ID')), job_id: validId(job)};
    navigator.sendBeacon('/client-error', new Blob([JSON.stringify(event)], {type:'application/json'}));
}

window.addEventListener('error', () => reportClientError('script'));
window.addEventListener('unhandledrejection', () => reportClientError('script'));

function diagnostic(path,type,response,detail,source,job) {
    const id=response?.headers.get('X-Request-ID');
    console.error('MGRS Maps LT generator', {path,type,source,status:response?.status,requestId:id,job});
    const status=response? ` (HTTP ${response.status}${id?`, request ${id}`:''})`:'';
    const error=new Error(`${routeLabels[path]||path}${source?` for ${source}`:''}${status}${job?` [map job ${job}]`:''}: ${detail}`);
    reportClientError(type, response, job);
    if (response?.status === 422 && detail.startsWith('Sheet crosses UTM zone boundary')) {
        error.message = 'This print area crosses the 24°E grid boundary. Try 1:25,000, a smaller sheet, portrait orientation, or move the print area to one side.';
    }
    error.reported=true;
    error.gatewayBlocked=response?.status===403&&!id;
    error.terrainCoverage=response?.status===422 &&
        /^(No elevation data for this area|Elevation data covers only part of this area)/.test(detail);
    return error;
}

const newAttempt=()=>Array.from(crypto.getRandomValues(new Uint32Array(2)),n=>n.toString(16)).join('-');

async function request(path,data,expected='application/json',operation=path,source,query,job,operationSignal=operationController?.signal) {
    const timeout=AbortSignal.timeout(12000);
    const signal=operationSignal?AbortSignal.any([operationSignal,timeout]):timeout;
    let response;
    try {
        response=await fetch(requestUrl(path,data)+(query||''),{cache:'no-store',signal});
    } catch(error) {
        if(operationSignal?.aborted)throw error;
        if(timeout.aborted)throw diagnostic(operation,'timeout',null,'The connection did not respond within 12 seconds.',source,job);
        throw diagnostic(operation,'network',null,'Could not reach the service through this preview.',source,job);
    }
    const type=response.headers.get('Content-Type')||'';
    if(!response.ok){
        const body=type.includes('application/json')?await response.json().catch(()=>null):null;
        const reason=response.status===403&&!body?.detail
            ?'Access was blocked. Reload the preview or reopen the server connection.'
            :body?.detail||response.statusText||'Request failed.';
        throw diagnostic(operation,'http',response,typeof reason==='string'?reason:JSON.stringify(reason),source||sourceLabels[data?.base||data?.mode],job);
    }
    if(!type.includes(expected)){
        throw diagnostic(operation,'content-type',response,`Expected ${expected}, received ${type||'an unspecified content type'}.`,source,job);
    }
    return response;
}

function decodeBytes(encoded) {
    return Uint8Array.from(atob(encoded),character=>character.charCodeAt(0));
}

async function receivePrint(get,size,operation,source,job,signal) {
    const data=[];
    let offset=0;
    let chunkSize=24*1024;
    let retries=0;
    while(offset<size){
        signal?.throwIfAborted();
        const length=Math.min(chunkSize,size-offset);
        try {
            const result=await get(`/slice/${offset}/${length}/${newAttempt()}`);
            const chunk=decodeBytes(result.data);
            if(result.offset!==offset||chunk.length!==length){
                throw diagnostic(operation,'wrong-slice',null,'The preview sent an invalid file segment.',source,job);
            }
            data.push(chunk);
            offset+=length;
            retries=0;
            $('status').textContent=`Receiving ${routeLabels[operation].toLowerCase()} for ${source}… ${Math.floor(100*offset/size)}%`;
        }catch(error){
            if(signal?.aborted || !error.gatewayBlocked)throw error;
            if(chunkSize>4*1024){
                chunkSize=Math.max(4*1024,Math.floor(chunkSize/3));
            }else if(++retries>2){
                throw diagnostic(operation,'delivery-blocked',null,
                    'The file was rendered on LarkBox, but this preview blocked the transfer.',source,job);
            }
            await new Promise(resolve=>setTimeout(resolve,300));
        }
    }
    return data;
}

const cleanupTokens=new Map();

let activeRenderJob;

function cancelRender(job) {
    const token = cleanupTokens.get(job);
    if (!token) return;
    if (navigator.sendBeacon('/map-render/cleanup', new Blob(
        [JSON.stringify({tokens: {[job]: token}})], {type: 'application/json'}
    ))) cleanupTokens.delete(job);
}

function rememberRender({job,cleanup_token}, foreground=true) {
    if(cleanup_token){
        cleanupTokens.set(job,cleanup_token);
        if(cleanupTokens.size>64)cleanupTokens.delete(cleanupTokens.keys().next().value);
    }
    if (foreground) {
        activeRenderJob = job;
        if (operationController?.signal.aborted) cancelRender(job);
    }
    return job;
}

window.addEventListener('pagehide',event=>{
    if(event.persisted||!cleanupTokens.size)return;
    const body=new Blob([JSON.stringify({tokens:Object.fromEntries(cleanupTokens)})],{type:'application/json'});
    navigator.sendBeacon('/map-render/cleanup',body);
});

const printWaitMs = 600000;

function showPrintProgress(element, result) {
    const message = result.queue_position
        ? `Waiting in line · #${result.queue_position}`
        : `${result.stage || 'Rendering map'}…`;
    if (element.textContent !== message) element.textContent = message;
}

async function renderMap(kind,settings,timeout=kind==='viewport'?45000:printWaitMs) {
    const operation=`/${kind}`;
    const source=sourceLabels[settings.base||settings.mode];
    const startRequest=()=>request(`/map-render/start/${kind}/${newAttempt()}`,settings,'application/json',operation,source);
    let start;
    try {
        start=await startRequest();
    }catch(error){
        if(!error.gatewayBlocked || kind==='viewport')throw error;
        start=await startRequest();
    }
    const job=rememberRender(await start.json());
    const path=`/map-render/result/${job}`;
    const get=async (suffix='',query)=>(await request(path+suffix,undefined,'application/json',operation,source,query,job)).json();
    const deadline=Date.now()+timeout;
    const signal=operationController?.signal;
    let poll=0;
    let blockedPolls=0;
    while(Date.now()<deadline){
        signal?.throwIfAborted();
        let result;
        try {
            result=await get(`/poll/${++poll}`);
            blockedPolls=0;
        }catch(error){
            if(!error.gatewayBlocked || kind==='viewport' || ++blockedPolls>3)throw error;
            await new Promise(resolve=>setTimeout(resolve,300));
            continue;
        }
        if(result.state==='ready'){
            if(kind==='preview'){
                $('status').textContent = 'Loading preview…';
                try {
                    const response=await request(`/print-view/${job}/${newAttempt()}`,undefined,
                        'text/html',operation,source,undefined,job);
                    const documentNode=new DOMParser().parseFromString(await response.text(),'text/html');
                    const image=documentNode.getElementById('print-image');
                    if(image){
                        const bytes=decodeBytes(JSON.parse(image.textContent));
                        return {blob:new Blob([bytes],{type:'image/jpeg'}),job,source,sheet:result.sheet};
                    }
                }catch(error){
                    if(signal?.aborted)throw error;
                }
            }
            if(kind!=='viewport'){
                const data=await receivePrint(get,result.bytes,operation,source,job,signal);
                return {blob:new Blob(data,{type:result.media_type}),job,source,sheet:result.sheet};
            }
            const data=[];
            for(let offset=0;offset<result.parts;offset+=4){
                const batch=await Promise.all(Array.from(
                    {length:Math.min(4,result.parts-offset)},(_,index)=>get(`/part/${offset+index}`)
                ));
                for(const [index,part] of batch.entries()){
                    if(part.part!==offset+index){
                        throw diagnostic(operation,'wrong-part',null,'The preview sent an out-of-order map part.',source,job);
                    }
                    data.push(decodeBytes(part.data));
                }
            }
            return {blob:new Blob(data,{type:result.media_type}),job,source,sheet:result.sheet};
        }
        if(result.state!=='pending'){
            throw diagnostic(operation,'invalid-result',null,'The preview sent an invalid render status.',source,job);
        }
        if (kind === 'preview') showPrintProgress($('status'), result);
        await new Promise(resolve=>setTimeout(resolve,750));
    }
    cancelRender(job);
    throw diagnostic(operation,'timeout',null,`No completed result after ${timeout/1000} seconds.`,source,job);
}

async function paint(canvas,blob) {
    const image=await createImageBitmap(blob);
    try {
        operationController?.signal.throwIfAborted();
        canvas.width=image.width;
        canvas.height=image.height;
        canvas.getContext('2d').drawImage(image,0,0);
        canvas.hidden=false;
    }finally{
        image.close();
    }
}

async function paintMap(canvas,kind,settings) {
    const {blob,job,source,sheet}=await renderMap(kind,settings);
    try {
        if(kind==='preview'){
            const link=$('directpreview');
            link.href=`/print-image/${job}/${newAttempt()}`;
            link.hidden=false;
            await paint(canvas,blob);
            $('stage').scrollIntoView({block:'nearest'});
        } else {
            await paint(canvas,blob);
        }
        return {...sheet,job};
    }catch{
        throw diagnostic(`/${kind}`,'decode',null,'The browser could not draw the returned map.',source,job);
    }
}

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
    $('status').textContent='Working…';
    $('status').classList.add('loading-dots');
    syncPreviewAction();
    try {
        await fn();
        $('status').textContent=controller.signal.aborted?'Stopped.':'';
    }catch(error){
        $('status').textContent=controller.signal.aborted?'Stopped.':error.message;
        if (!controller.signal.aborted && !error.reported) reportClientError('ui');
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
    printContext?.bitmap?.close();
    printContext=null;
    dragCanvas.hidden=true;
    $('preview').hidden=true;
    clearExportLinks();
    $('directpreview').hidden=true;
    $('directpreview').removeAttribute('href');
}

async function preview(p=payload()) {
    if(p.overlays?.contours){
        $('contours').checked=true;
        p={...p,contours:true};
    }
    syncContourInterval();
    if(!$('base').value)throw Error('Choose a map source in step 2.');
    if(!$('style').value)throw Error('Choose a print style in step 2.');
    $('printpanel').hidden=false;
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

function showCentre(lat,lon,name) {
    const coordinates=`${Number(lat).toFixed(5)}, ${Number(lon).toFixed(5)}`;
    if(!name&&$('locationstatus').dataset.coordinates===coordinates)return;
    $('locationstatus').dataset.coordinates=coordinates;
    $('locationstatus').textContent=`Print centre: ${name?`${name} (${coordinates})`:coordinates}`;
}

async function selectLocation(result) {
    await workspace({...payload(),lat:result.lat,lon:result.lon});
    $('lat').value=result.lat;
    $('lon').value=result.lon;
    showCentre(result.lat,result.lon,result.name||result.code);
    $('placematches').hidden=true;
    last=null;
    clearPrintImage();
    $('coords').textContent='';
    $('summary').textContent=`${result.code?'Plus Code '+result.code:result.name||'Location found'}. Update the print preview for this area.`;
}

const coordinatePair=/^([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)$/;
const mgrsInput=/^\d{1,2}\s*[A-Z]\s*[A-Z]{2}[\d\s]*$/i;
let conversionTimer,conversionRequest;

function updateConverter(input,output,direction){
    clearTimeout(conversionTimer);
    conversionRequest?.abort();
    output.value='';
    const status=$('converter-status');
    status.hidden=true;
    const value=input.value.trim();
    if(!value)return;
    const coordinate=direction==='encode';
    const match=value.match(coordinate?coordinatePair:mgrsInput);
    if(!match||(!coordinate&&value.replace(/\s/g,'').length%2===0))return;
    const settings=coordinate
        ?{lat:Number(match[1]),lon:Number(match[2]),precision:4}
        :{mgrs:value};
    conversionTimer=setTimeout(async()=>{
        const controller=new AbortController();
        conversionRequest=controller;
        try{
            const response=await fetch(requestUrl(`/coordinates/${direction}`,settings),
                {signal:AbortSignal.any([controller.signal,AbortSignal.timeout(10000)])});
            const data=await response.json();
            if(controller.signal.aborted)return;
            if(!response.ok){
                throw Error(typeof data.detail==='string'?data.detail:'Enter a location within the supported Lithuanian map area.');
            }
            output.value=coordinate
                ?`${data.mgrs.slice(0,3)} ${data.mgrs.slice(3,5)} ${data.mgrs.slice(5,9)} ${data.mgrs.slice(9)}`
                :`${data.lat.toFixed(6)}, ${data.lon.toFixed(6)}`;
            if(!coordinate){
                const size=data.cell_m>=1000?`${data.cell_m/1000} km`:`${data.cell_m} m`;
                status.textContent=`Cell centre · ${size} × ${size} MGRS square.`;
                status.hidden=false;
            }
        }catch(error){
            if(controller.signal.aborted)return;
            status.textContent=error instanceof SyntaxError||error.name==='TimeoutError'
                ?'Coordinate conversion is unavailable. Try again.'
                :error.message;
            status.hidden=false;
        }
    },300);
}

const convertMgrs=$('convert-mgrs'),convertCoordinates=$('convert-coordinates');
convertMgrs.oninput=()=>updateConverter(convertMgrs,convertCoordinates,'decode');
convertCoordinates.oninput=()=>updateConverter(convertCoordinates,convertMgrs,'encode');

async function locatePlusCode() {
    const {lat,lon}=payload();
    const text=$('pluscode').value.trim();
    const matches=$('placematches');
    matches.hidden=true;
    matches.replaceChildren();
    const pair=text.match(coordinatePair);
    if(pair)return selectLocation({lat:Number(pair[1]),lon:Number(pair[2])});
    if(text.includes('+'))return selectLocation(await (await request('/coordinates/plus-code',{text,lat,lon})).json());
    if(mgrsInput.test(text)){
        return selectLocation(await (await request('/coordinates/decode',{mgrs:text})).json());
    }
    if(text.length<2)throw Error('Enter at least two characters to find a town.');
    if(/\d/.test(text))throw Error('House-number search is not available yet. Try a town name or paste a Plus Code.');
    const {matches:results}=await (await request('/coordinates/places',undefined,'application/json',
        '/coordinates/places',undefined,`?${new URLSearchParams({q:text,lat,lon})}`)).json();
    if(!results.length)throw Error('No matching towns found.');
    if (results.length === 1) {
        await selectLocation(results[0]);
        $('pluscode').value = results[0].name;
        return;
    }
    const prompt = document.createElement('strong');
    prompt.textContent = 'Select one of the matching places below.';
    matches.append(prompt);
    for(const result of results){
        const button=document.createElement('button');
        button.type='button';
        button.textContent=`${result.name} · ${result.kind.replaceAll('_',' ')} · ${result.lat.toFixed(3)}, ${result.lon.toFixed(3)}`;
        button.onclick=()=>task(async()=>{
            await selectLocation(result);
            $('pluscode').value=result.name;
        });
        matches.append(button);
    }
    matches.hidden=false;
    matches.querySelector('button').focus({preventScroll:true});
}

$('location-help-open').onclick=event=>{
    event.currentTarget.focus();
    $('location-help').showModal();
};
$('location-help').onclick=()=>$('location-help').close();
$('searchplus').onclick=()=>task(locatePlusCode);
$('pluscode').onkeydown=event=>{
    if(event.key==='Enter'&&!event.isComposing){
        event.preventDefault();
        task(locatePlusCode);
    }
};
function previewIsCurrent() {
    return last!==null && !$('preview').hidden && JSON.stringify(last)===JSON.stringify(payload());
}

function syncPreviewAction() {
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
    prepare.hidden=!current||!$('download').hidden||!$('exportprogress').hidden;
    prepare.classList.toggle('preview-next', !prepare.hidden && !busy);
}

let expiryTimer;

function clearExportLinks() {
    clearTimeout(expiryTimer);
    $('fileexpiry').hidden=true;
    $('pdfhint').hidden=true;
    for(const id of ['fullimage','directpdf','download']){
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
        clearExportLinks();
    }
    if(viewLast&&event.target.matches('#paper,#orientation,#scale')){
        refreshPrintViewport();
    }
});

let exportController;
let exportJob;

$('stopexport').onclick = () => {
    exportController?.abort();
    cancelRender(exportJob);
};

$('preparefiles').onclick = async () => {
    if (busy || exportController || !previewIsCurrent()) return;
    const settings = payload();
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
        const start = () => request(`/map-render/start/exports/${newAttempt()}`, settings,
            'application/json', '/pdf', undefined, undefined, undefined, signal);
        const response = await start().catch(error => {
            if (!error.gatewayBlocked) throw error;
            return start();
        });
        const job = rememberRender(await response.json(), false);
        exportJob = job;
        const deadline = Date.now() + printWaitMs;
        let poll = 0;
        let blocked = 0;
        while (Date.now() < deadline) {
            signal.throwIfAborted();
            let result;
            try {
                const status = await request(`/map-render/result/${job}/poll/${++poll}`, undefined,
                    'application/json', '/pdf', sourceLabels[settings.base || settings.mode], undefined, job, signal);
                result = await status.json();
                blocked = 0;
            } catch (error) {
                if (!error.gatewayBlocked || ++blocked > 3) throw error;
            }
            if (result?.state === 'ready') {
                if (JSON.stringify(payload()) !== JSON.stringify(settings)) {
                    cancelRender(job);
                    $('exportstatus').textContent = 'Map changed. Update the preview and prepare new files.';
                    return;
                }
                $('download').href = $('directpdf').href = `/print-file/${job}/map.pdf`;
                $('fullimage').href = `/print-file/${job}/map.png`;
                for (const id of ['download','directpdf','fullimage','pdfhint']) $(id).hidden = false;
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
            await new Promise(resolve => setTimeout(resolve, 750));
        }
        throw Error('Print file preparation timed out. Try again.');
    } catch (error) {
        cancelRender(exportJob);
        $('exportstatus').textContent = signal.aborted ? 'File preparation stopped.' : error.message;
        if (!signal.aborted && !error.reported) reportClientError('ui');
        if (!signal.aborted && error.terrainCoverage) $('retrywithoutterrain').hidden=false;
    } finally {
        exportController = undefined;
        exportJob = undefined;
        $('exportprogress').hidden = true;
        syncPreviewAction();
    }
};

const printCanvas=$('preview');
const dragCanvas=$('previewdrag');
const printMargin=1.35;
let printContext=null;

function preparePrintDrag(sheet) {
    const [pageWidth,pageHeight]=sheet.paper_mm;
    const [mapWidth,mapHeight]=sheet.map_mm;
    const x=printCanvas.width*10/pageWidth;
    const y=printCanvas.height*10/pageHeight;
    const width=printCanvas.width*mapWidth/pageWidth;
    const height=printCanvas.height*mapHeight/pageHeight;
    const context={x,y,width,height,bounds:sheet.bounds,bitmap:null};
    printContext?.bitmap?.close();
    printContext=context;
    // Keep the PDF proof available while the surrounding map loads.
    setTimeout(async()=>{
        if(printContext!==context)return;
        try {
            const response=await request(`/print-margin/${sheet.job}`,undefined,'image/jpeg','/preview',undefined,undefined,undefined,null);
            const bitmap=await createImageBitmap(await response.blob());
            if(printContext===context)context.bitmap=bitmap;
            else bitmap.close();
        }catch(error){
            console.info('Surrounding print map unavailable',error.message);
        }
    },0);
}

function showPrintDrag(dx,dy) {
    const {x,y,width,height,bounds,bitmap}=printContext;
    dragCanvas.width=printCanvas.width;
    dragCanvas.height=printCanvas.height;
    const ink=dragCanvas.getContext('2d');
    ink.drawImage(printCanvas,0,0);
    ink.beginPath();
    ink.rect(x,y,width,height);
    ink.clip();
    ink.fillStyle='#e8ebe7';
    ink.fillRect(x,y,width,height);
    if(bitmap){
        const margin=(printMargin-1)/2;
        ink.drawImage(bitmap,x-width*margin+dx,y-height*margin+dy,width*printMargin,height*printMargin);
        if(last.grid){
            const [west,south,east,north]=bounds;
            const px=width/(east-west),py=height/(north-south);
            ink.strokeStyle=['aerial','aerial2','hybrid'].includes(last.base||last.mode)?'#ffed8c':'#263f58';
            ink.beginPath();
            for(let e=Math.floor((west-dx/px)/1000)*1000;e<=east-dx/px;e+=1000){
                const line=x+(e-west)*px+dx;
                ink.moveTo(line,y);
                ink.lineTo(line,y+height);
            }
            for(let n=Math.floor((south+dy/py)/1000)*1000;n<=north+dy/py;n+=1000){
                const line=y+(north-n)*py+dy;
                ink.moveTo(x,line);
                ink.lineTo(x+width,line);
            }
            ink.stroke();
        }
    }else{
        ink.drawImage(printCanvas,x,y,width,height,x+dx,y+dy,width,height);
    }
    dragCanvas.hidden=false;
}

printCanvas.onpointerdown=e=>{
    if(busy||!previewIsCurrent()||!printContext||start)return;
    const box=printCanvas.getBoundingClientRect();
    start={id:e.pointerId,x:e.clientX,y:e.clientY,box,dx:0,dy:0};
    printCanvas.setPointerCapture(e.pointerId);
};
printCanvas.onpointermove=e=>{
    if(start?.id!==e.pointerId)return;
    const {width,height}=printContext;
    const limit=(printMargin-1)/2;
    const clamp=(distance,span)=>Math.max(-span*limit,Math.min(span*limit,distance));
    start.dx=clamp((e.clientX-start.x)*printCanvas.width/start.box.width,width);
    start.dy=clamp((e.clientY-start.y)*printCanvas.height/start.box.height,height);
    showPrintDrag(start.dx,start.dy);
};
printCanvas.onpointercancel=e=>{
    if(start?.id!==e.pointerId)return;
    start=null;
    dragCanvas.hidden=true;
};
printCanvas.onpointerup=e=>{
    if(start?.id!==e.pointerId)return;
    const east_fraction=-start.dx/printContext.width;
    const north_fraction=start.dy/printContext.height;
    start=null;
    if(Math.abs(east_fraction)+Math.abs(north_fraction)<.005){
        dragCanvas.hidden=true;
        return;
    }
    const previous=last;
    task(async()=>{
        try {
            const location=await(await request(`/move/${newAttempt()}`,
                {...previous,east_fraction,north_fraction},'application/json','/move')).json();
            await preview({...previous,...location});
            $('lat').value=location.lat;
            $('lon').value=location.lon;
            showCentre(location.lat,location.lon);
            dragCanvas.hidden=true;
            await workspace(payload());
        }finally{
            dragCanvas.hidden=true;
        }
    });
};
const healthReady=request('/health').then(r=>r.json()).then(h=>{$('health').textContent=`v${h.version} | ${h.remote_enabled?'Remote enabled':'Local only'}`;for(const o of $('mode').options){if(['aerial','topo','detail','hybrid'].includes(o.value)&&!h.remote_enabled)o.disabled=true;if(['local','hybrid'].includes(o.value)&&!h.local_configured)o.disabled=true;}});

const sourcesReady=request('/sources').then(r=>r.json()).then(c=>{
    baseCatalog=c.bases;
    const sourceOrder=['topo','aerial','aerial2','detail','grpk_local','osm','blank'];
    for(const id of sourceOrder){
        const source=baseCatalog.find(item=>item.id===id);
        if(!source)continue;
        const name=source.year?`${sourceLabels[id]} (${source.year})`:sourceLabels[id];
        const option=new Option(name,id);
        option.disabled=!source.available;
        $('base').add(option);
    }
    const available=id=>baseCatalog.some(source=>source.id===id&&source.available);
    if(available('topo')){
        $('base').value='topo';
        $('style').value='topographic';
    }else if(available('osm')){
        $('base').value='osm';
        $('style').value='street';
    }
    for(const l of c.overlays){const label=document.createElement('label');const check=document.createElement('input');check.type='checkbox';check.value=l.id;check.disabled=!l.available;const range=document.createElement('input');range.type='range';range.min=0;range.max=100;range.value=70;range.id=l.id+'-opacity';range.disabled=!l.available;range.setAttribute('aria-label',l.id+' opacity');label.append(check,' '+(({forest_lines:'Forest rides and quarter lines',forest_boundaries:'Forest boundaries'})[l.id]||l.id),range);$('overlays').append(label);}
});

const presetKey='map-print-studio-presets-v12';
function saved(){try{return JSON.parse(localStorage.getItem(presetKey)||'{}');}catch{return {};}}
function refreshPresets(){ $('preset').replaceChildren(new Option('Select saved configuration',''));for(const n of Object.keys(saved()))$('preset').add(new Option(n,n));}
$('savepreset').onclick=()=>{const n=prompt('Configuration name');if(!n||!n.trim())return;const all=saved();Object.defineProperty(all,n.trim(),{value:payload(),enumerable:true,configurable:true,writable:true});localStorage.setItem(presetKey,JSON.stringify(all));refreshPresets();$('preset').value=n.trim();};
$('deletepreset').onclick=()=>{const all=saved();delete all[$('preset').value];localStorage.setItem(presetKey,JSON.stringify(all));refreshPresets();};
$('preset').onchange=()=>{const p=saved()[$('preset').value];if(!p)return;for(const k of ['lat','lon','paper','scale','mode','interval'])$(k).value=p[k];$('orientation').value=p.landscape?'landscape':'portrait';$('contours').checked=p.contours;$('grid').checked=p.grid!==false;$('style').value='custom';$('base').value=p.base||'legacy';for(const e of document.querySelectorAll('#overlays input[type=checkbox]')){e.checked=!e.disabled&&Object.hasOwn(p.overlays||{},e.value);if(e.checked)$(e.value+'-opacity').value=p.overlays[e.value]*100;}if(!$('base').value||$('base').selectedOptions[0]?.disabled){$('status').textContent='Saved base unavailable';return;}last=null;clearPrintImage();syncContourInterval();task(()=>workspace());};
refreshPresets();
const view=$('viewport');
const viewImage=$('viewimage');
let viewZoom=2,viewLast=null,viewStart=null,zoomTimer=null;

function setPrintRectangle(zoom) {
    const size=100/zoom+'%';
    $('printrect').style.width=size;
    $('printrect').style.height=size;
}

let printViewportPending=false;

function refreshPrintViewport() {
    if(busy){
        printViewportPending=true;
        return;
    }
    printViewportPending=false;
    task(()=>workspace());
}

function navigationSettings(p) {
    return {...p,base:baseCatalog.some(item=>item.id==='osm'&&item.available)?'osm':p.base,
        overlays:{},contours:false,grid:false};
}

const navigationTiles = createNavigationTiles(view, viewImage, $('navigationcredit'));

async function workspace(p=payload()) {
    p=navigationSettings(p);
    const zoom=viewZoom;
    const previous=$('viewstatus').textContent;
    $('viewstatus').textContent=`Loading ${sourceLabels[p.base||p.mode]}`;
    $('viewstatus').classList.add('loading-dots');
    $('viewloading').hidden = false;
    try {
        const settings = {...p, zoom, width: 900, navigation: true};
        let tiled = false;
        if (p.base === 'osm') {
            try {
                await navigationTiles.paint(settings, operationController.signal, async data =>
                    (await request('/navigation/layout', data)).json());
                tiled = true;
            } catch (error) {
                operationController.signal.throwIfAborted();
                console.info('Using the navigation image fallback', error.message);
            }
        }
        if (!tiled) {
            navigationTiles.stopPreload();
            await paintMap(viewImage, 'viewport', settings);
            view.classList.remove('tiled-navigation');
            view.style.aspectRatio = '';
            $('navigationcredit').textContent = '';
        }
    }catch(error){
        $('viewstatus').textContent=operationController?.signal.aborted?previous:error.message;
        throw error;
    }finally{
        $('viewstatus').classList.remove('loading-dots');
        $('viewloading').hidden = true;
    }
    $('printrect').hidden=false;
    viewImage.style.transform='';
    viewLast={p,zoom};
    setPrintRectangle(zoom);
    $('viewstatus').textContent='';
}

function resetViewTransform() {
    viewImage.style.transform='';
    setPrintRectangle(viewLast?.zoom ?? viewZoom);
}

async function finishZoom() {
    clearTimeout(zoomTimer);
    zoomTimer=null;
    try {
        await workspace(viewLast.p);
    } catch(error) {
        viewZoom=viewLast.zoom;
        resetViewTransform();
        throw error;
    }
}

function zoomView(factor, debounce=false) {
    if(busy||pinch||viewStart||!viewLast)return;
    const next=Math.max(.5,Math.min(4,viewZoom*factor));
    if(next===viewZoom)return;
    viewZoom=next;
    viewImage.style.transform=`scale(${viewLast.zoom/viewZoom})`;
    setPrintRectangle(viewZoom);
    clearTimeout(zoomTimer);
    if(debounce)zoomTimer=setTimeout(()=>task(finishZoom),180);
    else task(finishZoom);
}

$('viewrefresh').onclick=()=>task(()=>workspace());
$('zoomin').onclick=()=>zoomView(1/1.25);
$('zoomout').onclick=()=>zoomView(1.25);
view.addEventListener('wheel',event=>{
    if(document.activeElement!==view||event.ctrlKey||!event.deltaY)return;
    event.preventDefault();
    zoomView(event.deltaY>0?1.25:1/1.25,true);
},{passive:false});

async function panView(dx,dy) {
    const p=viewLast.p;
    try {
        const centre=await (await request(`/move/${newAttempt()}`,{
            ...p,
            navigation:true,
            east_fraction:Math.max(-2,Math.min(2,dx)),
            north_fraction:Math.max(-2,Math.min(2,dy)),
        },'application/json','/move')).json();
        await workspace({...p,...centre});
        $('lat').value=centre.lat;
        $('lon').value=centre.lon;
        showCentre(centre.lat,centre.lon);
        last=null;
        clearPrintImage();
        $('summary').textContent='Print centre moved. Select Generate preview to see the new sheet.';
        $('coords').textContent='';
    } finally {
        resetViewTransform();
    }
}

let pinch;
const touchPoints = new Map();

function pinchDistance() {
    const [a, b] = touchPoints.values();
    return Math.hypot(a.x - b.x, a.y - b.y);
}

view.onpointerdown = event => {
    if (busy || zoomTimer || !viewLast || event.button !== 0 || pinch) return;
    const {pointerId: id, clientX: x, clientY: y, pointerType} = event;
    if (viewStart && (pointerType !== 'touch' || touchPoints.size !== 1)) return;
    view.focus({preventScroll:true});
    view.setPointerCapture(id);
    if (pointerType === 'touch') touchPoints.set(id, {x,y});
    if (touchPoints.size === 2) {
        pinch = {distance: Math.max(1, pinchDistance()), zoom: viewLast.zoom};
        viewStart = null;
        resetViewTransform();
    } else {
        viewStart = {id,x,y};
    }
};

view.onpointermove = event => {
    const {pointerId: id, clientX: x, clientY: y} = event;
    if (touchPoints.has(id)) touchPoints.set(id, {x,y});
    if (pinch && touchPoints.size === 2) {
        viewZoom = Math.max(.5, Math.min(4, pinch.zoom * pinch.distance / Math.max(1, pinchDistance())));
        viewImage.style.transform = `scale(${viewLast.zoom/viewZoom})`;
        setPrintRectangle(viewZoom);
    } else if (viewStart?.id === id) {
        viewImage.style.transform = `translate(${x-viewStart.x}px,${y-viewStart.y}px)`;
    }
};

function finishPointer(event, cancelled) {
    const trackedTouch = touchPoints.delete(event.pointerId);
    if (pinch) {
        if (!trackedTouch) return;
        pinch = null;
        touchPoints.clear();
        if (!cancelled && Math.abs(viewZoom-viewLast.zoom) > .005) {
            task(finishZoom);
        } else {
            viewZoom = viewLast.zoom;
            resetViewTransform();
        }
        return;
    }
    if (viewStart?.id !== event.pointerId) return;
    const {x,y} = viewStart;
    viewStart = null;
    const {width,height} = view.getBoundingClientRect();
    const dx = (x-event.clientX)/width*viewLast.zoom;
    const dy = (event.clientY-y)/height*viewLast.zoom;
    if (cancelled || Math.abs(dx)+Math.abs(dy)<.005) resetViewTransform();
    else task(() => panView(dx,dy));
}

view.onpointercancel = event => finishPointer(event, true);
view.onpointerup = event => finishPointer(event, false);
view.onkeydown=event=>{
    if(event.ctrlKey||event.metaKey||event.altKey||busy||pinch||zoomTimer||viewStart||!viewLast)return;
    const zoomKeys={'+':1/1.25,'=':1/1.25,'-':1.25};
    const panKeys={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,1],ArrowDown:[0,-1]};
    if(Object.hasOwn(zoomKeys,event.key)){
        event.preventDefault();
        zoomView(zoomKeys[event.key]);
    }else if(Object.hasOwn(panKeys,event.key)){
        event.preventDefault();
        const [dx,dy]=panKeys[event.key];
        const step=viewLast.zoom/5;
        task(()=>panView(dx*step,dy*step));
    }
};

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
    $('style').value='';
    last=null;
    clearPrintImage();
    $('summary').textContent='Choose a print style for this source.';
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
            row.textContent=`${label}: ${error.message}`;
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
    updateStyles();
    syncContourInterval();
    syncPreviewAction();
    return task(async()=>{
        if(!viewLast || JSON.stringify(viewLast.p)!==JSON.stringify(navigationSettings(payload()))){
            await workspace();
        }
    });
}).catch(error=>{ $('status').textContent=error.message; });
