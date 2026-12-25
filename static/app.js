'use strict';
const $=id=>document.getElementById(id);let busy=false,last=null,url=null,start=null;
const payload=()=>({lat:Number($('lat').value),lon:Number($('lon').value),paper:$('paper').value,landscape:$('orientation').value==='landscape',scale:Number($('scale').value),mode:$('mode').value,grid:$('grid').checked,contours:$('contours').checked,interval:Number($('interval').value),...($('base').value==='legacy'?{}:{base:$('base').value,overlays:Object.fromEntries([...document.querySelectorAll('#overlays input[type=checkbox]:checked')].map(e=>[e.value,Number($(e.value+'-opacity').value)/100]))})});
const routeLabels={
    '/health':'Service status','/sources':'Map sources','/sheet':'Print settings',
    '/preview':'Print preview','/viewport':'Navigation map','/pdf':'PDF download',
    '/move':'Move map','/coordinates/decode':'MGRS search',
};
let sameOriginImages=false;

function requestUrl(path,data) {
    return data===undefined?path:`${path}?${new URLSearchParams({settings:JSON.stringify(data)})}`;
}

function diagnostic(path,type,response,detail) {
    const id=response?.headers.get('X-Request-ID');
    console.error('Map Print Studio', {path,type,status:response?.status,requestId:id});
    const status=response? ` (HTTP ${response.status}${id?`, request ${id}`:''})`:'';
    return new Error(`${routeLabels[path]}${status}: ${detail}`);
}

async function request(path,data,expected='application/json') {
    let response;
    try {
        response=await fetch(requestUrl(path,data),{cache:'no-store'});
    } catch {
        throw diagnostic(path,'network',null,'Could not reach the service through this preview.');
    }
    const type=response.headers.get('Content-Type')||'';
    if(!response.ok){
        const body=type.includes('application/json')?await response.json().catch(()=>null):null;
        const reason=response.status===403&&!body?.detail
            ?'Access was blocked. Reload the preview or reopen the server connection.'
            :body?.detail||response.statusText||'Request failed.';
        throw diagnostic(path,'http',response,typeof reason==='string'?reason:JSON.stringify(reason));
    }
    if(!type.includes(expected)){
        throw diagnostic(path,'content-type',response,`Expected ${expected}, received ${type||'an unspecified content type'}.`);
    }
    return response;
}

async function decodeImage(source) {
    const image=new Image();
    image.src=source;
    await image.decode();
}

async function mapImage(path,data) {
    const direct=requestUrl(path,data);
    if(!sameOriginImages){
        const response=await request(path,data,'image/png');
        const objectUrl=URL.createObjectURL(await response.blob());
        try {
            await decodeImage(objectUrl);
            return objectUrl;
        } catch {
            URL.revokeObjectURL(objectUrl);
            console.warn('Map Print Studio', {path,type:'blob-image-unavailable',requestId:response.headers.get('X-Request-ID')});
        }
    }
    try {
        await decodeImage(direct);
        sameOriginImages=true;
        return direct;
    } catch {
        const response=await request(path,data,'image/png');
        throw diagnostic(path,'decode',response,'The browser could not display the map image.');
    }
}

function releaseImage(source) {
    if(source?.startsWith('blob:'))URL.revokeObjectURL(source);
}

async function task(fn){if(busy)return;if(zoomTimer&&fn!==finishZoom){clearTimeout(zoomTimer);zoomTimer=null;viewZoom=viewLast.zoom;resetViewTransform();}busy=true;document.querySelectorAll('button').forEach(b=>b.disabled=true);$('status').textContent='Working…';try{await fn();$('status').textContent='Ready';}catch(e){$('status').textContent=e.message;}finally{busy=false;document.querySelectorAll('button').forEach(b=>b.disabled=false);}}
async function preview(p=payload()) {
    const s=await (await request('/sheet',p)).json();
    if(viewLast?.zoom!==viewZoom || JSON.stringify(viewLast.p)!==JSON.stringify(p)){
        await workspace(p);
    }
    const next=await mapImage('/preview',p);
    releaseImage(url);
    url=next;
    $('preview').src=url;
    $('preview').hidden=false;
    last=p;
    $('summary').textContent=`${s.map_mm.join(' × ')} mm | ${s.grid_mm} mm grid`;
    $('coords').textContent=`${s.center_mgrs} | EPSG:${s.epsg}`;
}
$('settings').addEventListener('submit',e=>{e.preventDefault();task(()=>preview());});
$('search').onclick=()=>task(async()=>{const p=await (await request('/coordinates/decode',{mgrs:$('mgrs').value})).json();$('lat').value=p.lat;$('lon').value=p.lon;await preview();});
$('download').onclick=()=>task(async()=>{
    if(!$('settings').reportValidity())return;
    const p=payload();
    const source=sameOriginImages?requestUrl('/pdf',p)
        :URL.createObjectURL(await (await request('/pdf',p,'application/pdf')).blob());
    const link=document.createElement('a');
    link.href=source;
    link.download='map.pdf';
    link.click();
    setTimeout(()=>releaseImage(source),10000);
});
$('preview').onpointerdown=e=>{if(busy||!last)return;start=[e.clientX,e.clientY];e.currentTarget.setPointerCapture(e.pointerId);};
$('preview').onpointercancel=()=>{start=null;};
$('preview').onpointerup=e=>{if(!start||!last)return;const [x,y]=start;start=null;const r=e.currentTarget.getBoundingClientRect();const pw=last.paper==='A4'?210:297,ph=last.paper==='A4'?297:420;const w=last.landscape?ph:pw,h=last.landscape?pw:ph;const dx=(x-e.clientX)/r.width*w/(w-20),dy=(e.clientY-y)/r.height*h/(h-30);if(Math.abs(dx)+Math.abs(dy)<.005)return;task(async()=>{const p=await(await request('/move',{...last,east_fraction:dx,north_fraction:dy})).json();$('lat').value=p.lat;$('lon').value=p.lon;await preview({...last,...p});});};
const healthReady=request('/health').then(r=>r.json()).then(h=>{$('health').textContent=`v${h.version} | ${h.remote_enabled?'Remote enabled':'Local only'}`;for(const o of $('mode').options){if(['aerial','topo','detail','hybrid'].includes(o.value)&&!h.remote_enabled)o.disabled=true;if(['local','hybrid'].includes(o.value)&&!h.local_configured)o.disabled=true;}});

const sourcesReady=request('/sources').then(r=>r.json()).then(c=>{for(const b of c.bases){const o=new Option(({blank:'Blank',aerial:'ORT10LT',aerial2:'ORT2LT',topo:'TOP50LKS',detail:'GRPK (Geoportal)',osm:'OpenStreetMap',grpk_local:'GRPK (local)'})[b.id],b.id);o.disabled=!b.available;$('base').add(o);}for(const l of c.overlays){const label=document.createElement('label');const check=document.createElement('input');check.type='checkbox';check.value=l.id;check.disabled=!l.available;const range=document.createElement('input');range.type='range';range.min=0;range.max=100;range.value=70;range.id=l.id+'-opacity';range.disabled=!l.available;range.setAttribute('aria-label',l.id+' opacity');label.append(check,' '+(({forest_lines:'Forest rides and quarter lines',forest_boundaries:'Forest boundaries'})[l.id]||l.id),range);$('overlays').append(label);}if(c.bases.some(b=>b.id==='osm'&&b.available))$('base').value='osm';});

const presetKey='map-print-studio-presets-v12';
function saved(){try{return JSON.parse(localStorage.getItem(presetKey)||'{}');}catch{return {};}}
function refreshPresets(){ $('preset').replaceChildren(new Option('Select saved configuration',''));for(const n of Object.keys(saved()))$('preset').add(new Option(n,n));}
$('savepreset').onclick=()=>{const n=prompt('Configuration name');if(!n||!n.trim())return;const all=saved();Object.defineProperty(all,n.trim(),{value:payload(),enumerable:true,configurable:true,writable:true});localStorage.setItem(presetKey,JSON.stringify(all));refreshPresets();$('preset').value=n.trim();};
$('deletepreset').onclick=()=>{const all=saved();delete all[$('preset').value];localStorage.setItem(presetKey,JSON.stringify(all));refreshPresets();};
$('preset').onchange=()=>{const p=saved()[$('preset').value];if(!p)return;for(const k of ['lat','lon','paper','scale','mode','interval'])$(k).value=p[k];$('orientation').value=p.landscape?'landscape':'portrait';$('contours').checked=p.contours;$('grid').checked=p.grid!==false;$('base').value=p.base||'legacy';for(const e of document.querySelectorAll('#overlays input[type=checkbox]')){e.checked=!e.disabled&&Object.hasOwn(p.overlays||{},e.value);if(e.checked)$(e.value+'-opacity').value=p.overlays[e.value]*100;}if(!$('base').value||$('base').selectedOptions[0]?.disabled){$('status').textContent='Saved base unavailable';return;}task(()=>preview());};
refreshPresets();
const view=$('viewport');
const viewImage=$('viewimage');
let viewZoom=1.5,viewUrl=null,viewLast=null,viewStart=null,zoomTimer=null;

function setPrintRectangle(zoom) {
    const pct=100/zoom;
    $('printrect').style.width=pct+'%';
    $('printrect').style.height=pct+'%';
}

async function workspace(p=payload()) {
    const zoom=viewZoom;
    const next=await mapImage('/viewport',{...p,zoom});
    releaseImage(viewUrl);
    viewUrl=next;
    viewImage.src=next;
    viewImage.hidden=false;
    $('printrect').hidden=false;
    viewImage.style.transform='';
    viewLast={p,zoom};
    setPrintRectangle(zoom);
    $('viewstatus').textContent=`View extent ${zoom.toFixed(2)} × print area`;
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
    if(busy||viewStart||!viewLast)return;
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
        const centre=await (await request('/move',{
            ...p,
            east_fraction:Math.max(-2,Math.min(2,dx)),
            north_fraction:Math.max(-2,Math.min(2,dy)),
        })).json();
        await workspace({...p,...centre});
        $('lat').value=centre.lat;
        $('lon').value=centre.lon;
        last=null;
        $('preview').hidden=true;
        $('summary').textContent='Print centre moved. Select Update preview to see the new sheet.';
        $('coords').textContent='';
    } finally {
        resetViewTransform();
    }
}

view.onpointerdown=event=>{
    if(busy||zoomTimer||!viewLast||event.button!==0||viewStart)return;
    view.focus({preventScroll:true});
    viewStart={id:event.pointerId,x:event.clientX,y:event.clientY};
    view.setPointerCapture(event.pointerId);
};
view.onpointermove=event=>{
    if(!viewStart||viewStart.id!==event.pointerId)return;
    viewImage.style.transform=`translate(${event.clientX-viewStart.x}px,${event.clientY-viewStart.y}px)`;
};
view.onpointercancel=event=>{
    if(viewStart?.id!==event.pointerId)return;
    viewStart=null;
    resetViewTransform();
};
view.onpointerup=event=>{
    if(!viewStart||viewStart.id!==event.pointerId)return;
    const {x,y}=viewStart;
    viewStart=null;
    const {width,height}=view.getBoundingClientRect();
    const zoom=viewLast.zoom;
    const dx=(x-event.clientX)/width*zoom;
    const dy=(event.clientY-y)/height*zoom;
    if(Math.abs(dx)+Math.abs(dy)<.005)resetViewTransform();
    else task(()=>panView(dx,dy));
};
view.onkeydown=event=>{
    if(event.ctrlKey||event.metaKey||event.altKey||busy||zoomTimer||viewStart||!viewLast)return;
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
    forest: {base:'osm', overlays:{contours:.85}},
    orienteering: {base:'blank', overlays:{forest:.7,water:1,tracks:1,roads:1,contours:.85,names:1}},
    aerial: {base:'aerial', overlays:{}},
    hybrid: {base:'aerial', overlays:{roads:.85,tracks:.9,names:1}},
};

$('style').onchange=()=>{
    const style=styles[$('style').value];
    if(!style)return;
    $('base').value=style.base;
    for(const input of document.querySelectorAll('#overlays input[type=checkbox]')){
        const opacity=style.overlays[input.value];
        input.checked=!input.disabled && opacity!==undefined;
        if(input.checked)$(input.value+'-opacity').value=opacity*100;
    }
    task(()=>preview());
};

Promise.all([healthReady,sourcesReady]).then(()=>{
    for(const option of $('style').options){
        const style=styles[option.value];
        if(!style)continue;
        const base=[...$('base').options].find(option=>option.value===style.base);
        option.disabled=!base || base.disabled || Object.keys(style.overlays).some(layer=>{
            const control=$(layer+'-opacity');
            return !control || control.disabled;
        });
    }
    return task(()=>preview());
}).catch(error=>{ $('status').textContent=error.message; });
