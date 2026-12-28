'use strict';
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

function showError(element,error) {
    element.textContent=error.message;
    if(!error.technical)return;
    const details=document.createElement('details');
    details.className='diagnostic';
    const summary=document.createElement('summary');
    summary.textContent='Technical details';
    details.append(summary,document.createTextNode(error.technical));
    element.append(details);
}

function diagnostic(path,type,response,detail,source,job) {
    const id=response?.headers.get('X-Request-ID');
    console.error('MGRS Maps LT generator', {path,type,source,status:response?.status,requestId:id,job});
    const status=response? ` (HTTP ${response.status}${id?`, request ${id}`:''})`:'';
    const error=new Error(`${routeLabels[path]||path}${source?` for ${source}`:''}${status}${job?` [map job ${job}]`:''}: ${detail}`);
    error.technical=error.message.slice(0,-detail.length-2);
    error.message=source?source+' · '+detail:detail;
    reportClientError(type, response, job);
    error.reported=true;
    error.transient = type==='network' || type==='timeout' ||
        (!id && [408,502,503,504].includes(response?.status) && !response.headers.get('Retry-After'));
    error.providerFailure = ['/preview','/pdf'].includes(path) &&
        (detail.includes('returned a blank map') || detail.includes('could not supply a verified map'));
    error.gatewayBlocked=response?.status===403&&!id;
    error.terrainCoverage=response?.status===422 &&
        /^(No elevation data for this area|Elevation data covers only part of this area)/.test(detail);
    return error;
}

const newAttempt=()=>Array.from(crypto.getRandomValues(new Uint32Array(2)),n=>n.toString(16)).join('-');

async function request(path,data,expected='application/json',operation=path,source,query,job,operationSignal=operationController?.signal,headers) {
    const timeout=AbortSignal.timeout(12000);
    const signal=operationSignal?AbortSignal.any([operationSignal,timeout]):timeout;
    let response;
    try {
        response=await fetch(requestUrl(path,data)+(query||''),{cache:'no-store',signal,headers});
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
            if(signal?.aborted)throw error;
            if(error.transient && retries++ < 2){
                await new Promise(resolve=>setTimeout(resolve,500));
                continue;
            }
            if(!error.gatewayBlocked)throw error;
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

// Stay responsive at the front of the print queue. Longer waits are capped
// so cancellations ahead of us become visible within three seconds.
function waitForPrintPoll(result, signal, deadline) {
    const position = result?.queue_position ?? 1;
    const interval = 750 * Math.min(4, Math.max(1, position));
    const delay = Math.min(interval, deadline - Date.now());
    if (signal?.aborted || delay <= 0) return Promise.resolve();
    return new Promise(resolve => {
        const timer = setTimeout(finish, delay);
        function finish() {
            clearTimeout(timer);
            signal?.removeEventListener('abort', finish);
            resolve();
        }
        signal?.addEventListener('abort', finish, {once: true});
    });
}

function showPrintProgress(element, result) {
    const message = result.queue_position
        ? `Waiting in line · #${result.queue_position}` + (result.wait_seconds ? ` · about ${Math.ceil(result.wait_seconds/5)*5} s until start` : "")
        : `${result.stage || 'Rendering map'}…`;
    if (element.textContent !== message) element.textContent = message;
}

async function startRender(kind, settings, operation, source, signal) {
    // Keep the key stable across gateway retries, but unique per user action.
    const key = Array.from(crypto.getRandomValues(new Uint8Array(16)),
        byte => byte.toString(16).padStart(2, '0')).join('');
    const start = () => request(`/map-render/start/${kind}/${newAttempt()}`, settings,
        'application/json', operation, source, undefined, undefined, signal, {'Idempotency-Key': key});
    try {
        return await start();
    } catch (error) {
        if (!(error.gatewayBlocked || error.transient) || kind === 'viewport' || signal?.aborted) throw error;
        return start();
    }
}

async function renderMap(kind,settings,timeout=kind==='viewport'?45000:printWaitMs) {
    const operation=`/${kind}`;
    const source=sourceLabels[settings.base||settings.mode];
    const start = await startRender(kind, settings, operation, source, operationController?.signal);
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
            if(!(error.gatewayBlocked || error.transient) || kind==='viewport' || ++blockedPolls>3)throw error;
            await new Promise(resolve=>setTimeout(resolve,300));
            continue;
        }
        if(result.state==='ready'){
            if(kind==='preview'){
                $('status').textContent = 'Loading preview…';
                // Prefer the JPEG itself. Restricted viewers may only allow HTML.
                try {
                    const response = await fetch(`/print-image/${job}/${newAttempt()}`, {
                        cache: 'no-store',
                        signal: AbortSignal.any([signal, AbortSignal.timeout(12000)].filter(Boolean)),
                    });
                    if (response.ok && response.headers.get('Content-Type')?.startsWith('image/jpeg')) {
                        const bitmap = await createImageBitmap(await response.blob());
                        return {bitmap, job, source, sheet: result.sheet};
                    }
                } catch (error) {
                    if (signal?.aborted) throw error;
                }
                signal?.throwIfAborted();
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
        await waitForPrintPoll(kind === 'viewport' ? undefined : result, signal, deadline);
    }
    cancelRender(job);
    throw diagnostic(operation,'timeout',null,`No completed result after ${timeout/1000} seconds.`,source,job);
}

async function paint(canvas,blob,bitmap) {
    const image=bitmap ?? await createImageBitmap(blob);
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
    const {blob,bitmap,job,source,sheet}=await renderMap(kind,settings);
    try {
        if(kind==='preview'){
            const link=$('directpreview');
            link.href=`/print-image/${job}/${newAttempt()}`;
            link.hidden=false;
            await paint(canvas,blob,bitmap);
            $('stage').scrollIntoView({block:'nearest'});
        } else {
            await paint(canvas,blob);
        }
        return {...sheet,job};
    }catch{
        throw diagnostic(`/${kind}`,'decode',null,'The browser could not draw the returned map.',source,job);
    }
}

