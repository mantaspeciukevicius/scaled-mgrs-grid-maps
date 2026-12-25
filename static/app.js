'use strict';
const $=id=>document.getElementById(id);let busy=false,last=null,url=null,start=null;
const payload=()=>({lat:Number($('lat').value),lon:Number($('lon').value),paper:$('paper').value,landscape:$('orientation').value==='landscape',scale:Number($('scale').value),mode:$('mode').value,grid:$('grid').checked,contours:$('contours').checked,interval:Number($('interval').value),...($('base').value==='legacy'?{}:{base:$('base').value,overlays:Object.fromEntries([...document.querySelectorAll('#overlays input[type=checkbox]:checked')].map(e=>[e.value,Number($(e.value+'-opacity').value)/100]))})});
async function request(path,data){const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});if(!r.ok){let j=await r.json().catch(()=>({detail:r.statusText}));throw Error(typeof j.detail==='string'?j.detail:JSON.stringify(j.detail));}return r;}
async function task(fn){if(busy)return;busy=true;document.querySelectorAll('button').forEach(b=>b.disabled=true);$('status').textContent='Working…';try{await fn();$('status').textContent='Ready';}catch(e){$('status').textContent=e.message;}finally{busy=false;document.querySelectorAll('button').forEach(b=>b.disabled=false);}}
async function preview(p=payload()){const s=await (await request('/sheet',p)).json();const blob=await (await request('/preview',p)).blob();const next=URL.createObjectURL(blob);if(url)URL.revokeObjectURL(url);url=next;$('preview').src=url;$('preview').hidden=false;last=p;$('summary').textContent=`${s.map_mm.join(' × ')} mm | ${s.grid_mm} mm grid`;$('coords').textContent=`${s.center_mgrs} | EPSG:${s.epsg}`;await workspace();}
$('settings').addEventListener('submit',e=>{e.preventDefault();task(()=>preview());});
$('search').onclick=()=>task(async()=>{const p=await (await request('/coordinates/decode',{mgrs:$('mgrs').value})).json();$('lat').value=p.lat;$('lon').value=p.lon;await preview();});
$('download').onclick=()=>task(async()=>{if(!$('settings').reportValidity())return;const b=await (await request('/pdf',payload())).blob();const u=URL.createObjectURL(b);const a=document.createElement('a');a.href=u;a.download='map.pdf';a.click();setTimeout(()=>URL.revokeObjectURL(u),10000);});
$('preview').onpointerdown=e=>{if(busy||!last)return;start=[e.clientX,e.clientY];e.currentTarget.setPointerCapture(e.pointerId);};
$('preview').onpointercancel=()=>{start=null;};
$('preview').onpointerup=e=>{if(!start||!last)return;const [x,y]=start;start=null;const r=e.currentTarget.getBoundingClientRect();const pw=last.paper==='A4'?210:297,ph=last.paper==='A4'?297:420;const w=last.landscape?ph:pw,h=last.landscape?pw:ph;const dx=(x-e.clientX)/r.width*w/(w-20),dy=(e.clientY-y)/r.height*h/(h-30);if(Math.abs(dx)+Math.abs(dy)<.005)return;task(async()=>{const p=await(await request('/move',{...last,east_fraction:dx,north_fraction:dy})).json();$('lat').value=p.lat;$('lon').value=p.lon;await preview({...last,...p});});};
const healthReady=fetch('/health').then(r=>r.json()).then(h=>{$('health').textContent=`v${h.version} | ${h.remote_enabled?'Remote enabled':'Local only'}`;for(const o of $('mode').options){if(['aerial','topo','detail','hybrid'].includes(o.value)&&!h.remote_enabled)o.disabled=true;if(['local','hybrid'].includes(o.value)&&!h.local_configured)o.disabled=true;}}).catch(e=>$('status').textContent=e.message);

const sourcesReady=fetch('/sources').then(r=>r.json()).then(c=>{for(const b of c.bases){const o=new Option(({blank:'Blank',aerial:'ORT10LT',aerial2:'ORT2LT',topo:'TOP50LKS',detail:'GRPK (Geoportal)',osm:'OpenStreetMap',grpk_local:'GRPK (local)'})[b.id],b.id);o.disabled=!b.available;$('base').add(o);}for(const l of c.overlays){const label=document.createElement('label');const check=document.createElement('input');check.type='checkbox';check.value=l.id;check.disabled=!l.available;const range=document.createElement('input');range.type='range';range.min=0;range.max=100;range.value=70;range.id=l.id+'-opacity';range.disabled=!l.available;range.setAttribute('aria-label',l.id+' opacity');label.append(check,' '+(({forest_lines:'Forest rides and quarter lines',forest_boundaries:'Forest boundaries'})[l.id]||l.id),range);$('overlays').append(label);}if(c.bases.some(b=>b.id==='osm'&&b.available))$('base').value='osm';}).catch(e=>$('status').textContent=e.message);

const presetKey='map-print-studio-presets-v12';
function saved(){try{return JSON.parse(localStorage.getItem(presetKey)||'{}');}catch{return {};}}
function refreshPresets(){ $('preset').replaceChildren(new Option('Select saved configuration',''));for(const n of Object.keys(saved()))$('preset').add(new Option(n,n));}
$('savepreset').onclick=()=>{const n=prompt('Configuration name');if(!n||!n.trim())return;const all=saved();Object.defineProperty(all,n.trim(),{value:payload(),enumerable:true,configurable:true,writable:true});localStorage.setItem(presetKey,JSON.stringify(all));refreshPresets();$('preset').value=n.trim();};
$('deletepreset').onclick=()=>{const all=saved();delete all[$('preset').value];localStorage.setItem(presetKey,JSON.stringify(all));refreshPresets();};
$('preset').onchange=()=>{const p=saved()[$('preset').value];if(!p)return;for(const k of ['lat','lon','paper','scale','mode','interval'])$(k).value=p[k];$('orientation').value=p.landscape?'landscape':'portrait';$('contours').checked=p.contours;$('grid').checked=p.grid!==false;$('base').value=p.base||'legacy';for(const e of document.querySelectorAll('#overlays input[type=checkbox]')){e.checked=!e.disabled&&Object.hasOwn(p.overlays||{},e.value);if(e.checked)$(e.value+'-opacity').value=p.overlays[e.value]*100;}if(!$('base').value||$('base').selectedOptions[0]?.disabled){$('status').textContent='Saved base unavailable';return;}task(()=>preview());};
refreshPresets();
let viewZoom=1.5,viewUrl=null,viewLast=null,viewStart=null;
async function workspace(){const p=payload();const b=await(await request('/viewport',{...p,zoom:viewZoom})).blob();const u=URL.createObjectURL(b);if(viewUrl)URL.revokeObjectURL(viewUrl);viewUrl=u;$('viewimage').src=u;viewLast={p,zoom:viewZoom};const pct=100/viewZoom;$('printrect').style.width=pct+'%';$('printrect').style.height=pct+'%';$('viewstatus').textContent=`View extent ${viewZoom.toFixed(2)} × print area`;}
$('viewrefresh').onclick=()=>task(workspace);
$('zoomin').onclick=()=>task(async()=>{viewZoom=Math.max(.5,viewZoom/1.25);await workspace();});
$('zoomout').onclick=()=>task(async()=>{viewZoom=Math.min(4,viewZoom*1.25);await workspace();});
$('viewport').onpointerdown=e=>{if(busy||!viewLast)return;viewStart=[e.clientX,e.clientY];e.currentTarget.setPointerCapture(e.pointerId);};
function resetDrag() {
    viewStart=null;
    $('viewimage').style.transform='';
}
$('viewport').onpointermove=e=>{
    if(!viewStart)return;
    $('viewimage').style.transform=`translate(${e.clientX-viewStart[0]}px,${e.clientY-viewStart[1]}px)`;
};
$('viewport').onpointercancel=resetDrag;
$('viewport').onpointerup=e=>{if(!viewStart||!viewLast)return;const [x,y]=viewStart;resetDrag();const r=e.currentTarget.getBoundingClientRect();const {p,zoom}=viewLast;const dx=(x-e.clientX)/r.width*zoom,dy=(e.clientY-y)/r.height*zoom;if(Math.abs(dx)+Math.abs(dy)<.005)return;task(async()=>{const q=await(await request('/move',{...p,east_fraction:Math.max(-2,Math.min(2,dx)),north_fraction:Math.max(-2,Math.min(2,dy))})).json();$('lat').value=q.lat;$('lon').value=q.lon;await preview();});};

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
});
