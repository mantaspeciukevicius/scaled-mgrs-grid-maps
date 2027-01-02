'use strict';
const healthReady=request('/health').then(r=>r.json()).then(h=>{$('health').textContent=`v${h.version} | ${h.remote_enabled?'Remote enabled':'Local only'}`;for(const o of $('mode').options){if(['aerial','topo','detail','hybrid'].includes(o.value)&&!h.remote_enabled)o.disabled=true;if(['local','hybrid'].includes(o.value)&&!h.local_configured)o.disabled=true;}});

const sourcesReady=request('/sources').then(r=>r.json()).then(c=>{
    baseCatalog=c.bases;
    const sourceOrder=['topo','aerial','detail','grpk_local','osm','blank'];
    for(const id of sourceOrder){
        const source=baseCatalog.find(item=>item.id===id);
        if(!source)continue;
        const types={topo:'Topographic',aerial:'Aerial',detail:'Reference map',grpk_local:'Reference map',osm:'Street map',blank:'No base map'};
        const name=`${sourceLabels[id]} — ${types[id]}${source.year&&id!=='osm'?` ${source.year}`:''}`;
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
    const descriptions={parcels:['Žemės sklypai','Registered parcel boundaries (INSPIRE)'],grpk:['GRPK','Official reference features and labels'],osm:['OpenStreetMap','Community roads, buildings and labels'],forest:['Forests','Wooded areas'],wetlands:['Wetlands','Marshes and bogs'],compartments:['Forest compartment numbers','Official forest quarter identifiers'],water:['Water','Rivers and lakes'],hillshade:['Hillshade','Shaded terrain relief'],contours:['Contours','Lines of equal elevation'],buildings:['Buildings','Building footprints'],roads:['Roads','Road network'],tracks:['Tracks','Minor paths and tracks'],forest_boundaries:['Forest boundaries','Edges of wooded areas'],forest_lines:['Forest quarter lines','Forest rides and divisions'],names:['Names','Place and street labels']};
    for(const l of c.overlays){
        const label=document.createElement('label');
        const check=document.createElement('input');check.type='checkbox';check.value=l.id;check.dataset.available=String(l.available);
        const range=document.createElement('input');range.type='range';range.min=0;range.max=100;range.value=70;range.id=l.id+'-opacity';range.setAttribute('aria-label',l.id+' opacity');
        const text=document.createElement('span');text.textContent=descriptions[l.id][0];
        const hint=document.createElement('small');hint.textContent=descriptions[l.id][1];hint.className='overlay-hint';text.append(hint);
        label.append(check,text,range);
        if(l.id==='parcels') $('overlays').prepend(label);
        else $('overlays').append(label);
    }
    syncOverlayCompatibility();
});

function syncOverlayCompatibility(){
    const base=baseCatalog.find(b=>b.id===$('base').value);
    const allowed=new Set(base?.compatible_overlays||[]);
    let visible=0;
    for(const input of document.querySelectorAll('#overlays input[type=checkbox]')){
        const show=allowed.has(input.value)&&input.dataset.available==='true';
        input.closest('label').hidden=!show;input.disabled=!show;
        $(input.value+'-opacity').disabled=!show;
        if(!show)input.checked=false;else visible++;
    }
    $('overlay-section').hidden=visible===0;
    if(!allowed.has('contours'))$('contours').checked=false;
}

const presetKey='map-print-studio-presets-v12';
function saved(){try{return JSON.parse(localStorage.getItem(presetKey)||'{}');}catch{return {};}}
function refreshPresets(){ $('preset').replaceChildren(new Option('Select saved configuration',''));for(const n of Object.keys(saved()))$('preset').add(new Option(n,n));}
$('savepreset').onclick=()=>{const n=prompt('Configuration name');if(!n||!n.trim())return;const all=saved();Object.defineProperty(all,n.trim(),{value:payload(),enumerable:true,configurable:true,writable:true});localStorage.setItem(presetKey,JSON.stringify(all));refreshPresets();$('preset').value=n.trim();};
$('deletepreset').onclick=()=>{const all=saved();delete all[$('preset').value];localStorage.setItem(presetKey,JSON.stringify(all));refreshPresets();};
$('preset').onchange=()=>{const p=saved()[$('preset').value];if(!p)return;for(const k of ['lat','lon','paper','scale','mode','interval'])$(k).value=p[k];$('orientation').value=p.landscape?'landscape':'portrait';$('contours').checked=p.contours;$('grid').checked=p.grid!==false;$('style').value='custom';$('base').value=p.base||'legacy';syncOverlayCompatibility();for(const e of document.querySelectorAll('#overlays input[type=checkbox]')){e.checked=!e.disabled&&Object.hasOwn(p.overlays||{},e.value);if(e.checked)$(e.value+'-opacity').value=p.overlays[e.value]*100;}if(!$('base').value||$('base').selectedOptions[0]?.disabled){$('status').textContent='Saved base unavailable';return;}last=null;clearPrintImage();syncContourInterval();task(()=>workspace());};
refreshPresets();

function updateShareUrl() {
    const {mode,...settings}=payload();
    const url=new URL(location.pathname,location.origin);
    url.hash=new URLSearchParams({map:JSON.stringify(settings)});
    $('share-url').value=url.href;
    $('share-status').textContent='';
}
$('share-settings').addEventListener('toggle',()=>{if($('share-settings').open)updateShareUrl();});
$('copy-share').onclick=async()=>{
    updateShareUrl();
    try {
        await navigator.clipboard.writeText($('share-url').value);
        $('share-status').textContent='Link copied.';
    } catch {
        $('share-url').focus();
        $('share-url').select();
        $('share-status').textContent='Copy the selected link.';
    }
};

function restoreSharedSettings() {
    const encoded=new URLSearchParams(location.hash.slice(1)).get('map');
    if(encoded===null)return;
    try {
        if(encoded.length>4096)throw Error();
        const p=JSON.parse(encoded);
        if(!Number.isFinite(p.lat)||p.lat<53||p.lat>57||
            !Number.isFinite(p.lon)||p.lon<18||p.lon>=30||
            !['A4','A3'].includes(p.paper)||![10000,25000,50000].includes(p.scale)||
            ![p.landscape,p.grid,p.contours].every(value=>typeof value==='boolean')||
            ![...$('interval').options].some(option=>Number(option.value)===p.interval)||
            !baseCatalog.some(base=>base.id===p.base&&base.available))throw Error();
        const overlays=[...document.querySelectorAll('#overlays input[type=checkbox]')];
        for(const [id,value] of Object.entries(p.overlays||{})){
            if(!overlays.some(input=>input.value===id&&input.dataset.available==='true')||
                !Number.isFinite(value)||value<0||value>1)throw Error();
        }
        for(const key of ['lat','lon','paper','scale','interval','base'])$(key).value=p[key];
        $('orientation').value=p.landscape?'landscape':'portrait';
        $('style').value='custom';
        $('grid').checked=p.grid;
        $('contours').checked=p.contours;
        syncOverlayCompatibility();
        for(const input of overlays){
            input.checked=!input.disabled&&Object.hasOwn(p.overlays||{},input.value);
            if(input.checked)$(input.value+'-opacity').value=p.overlays[input.value]*100;
        }
        showCentre(p.lat,p.lon,'Shared location');
    } catch {
        $('gpsstatus').textContent='Shared map settings are invalid or use an unavailable source.';
    }
}
