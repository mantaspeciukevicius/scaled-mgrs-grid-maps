'use strict';
const view=$('viewport');
const viewImage=$('viewimage');
let viewZoom=2,viewLast=null,viewStart=null,zoomTimer=null;

function setPrintRectangle(zoom) {
    const size=100/zoom+'%';
    $('printrect').style.width=size;
    $('printrect').style.height=size;
    updateNavigationInfo(zoom);
}

function updateNavigationInfo(zoom=viewZoom) {
    if(!viewLast)return;
    const p=viewLast.p;
    const width=view.getBoundingClientRect().width;
    if(!width||!p.scale||!['A4','A3'].includes(p.paper))return;
    // Match render.geometry: horizontal sheet dimension minus 20 mm.
    const paperWidth=p.paper==='A4'?(p.landscape?297:210):(p.landscape?420:297);
    const span=(paperWidth-20)*p.scale/1000*zoom;
    const metresPerPixel=span/width;
    const target=metresPerPixel*Math.min(100,width*.28);
    const power=10**Math.floor(Math.log10(target));
    const distance=([5,2,1].find(n=>n*power<=target)||1)*power;
    $('nav-print-info').textContent=p.paper+' · 1:'+p.scale.toLocaleString('en-US');
    $('nav-scale-label').textContent=distance>=1000?distance/1000+' km':distance+' m';
    $('nav-scale-line').style.width=distance/metresPerPixel+'px';
    $('nav-print-info').hidden=false;
    $('nav-scale').hidden=false;
}

new ResizeObserver(()=>updateNavigationInfo()).observe(view);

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

const forceRaster=document.body.dataset.navV2!=='1'||new URLSearchParams(location.search).get('nav')==='v1';
let vectorNav, vectorActive=false, vectorFailed=false;
function deactivateVector(){
    vectorActive=false;
    vectorNav?.dispose();
    view.classList.remove('vector-navigation');
}
function vectorCentre(lat,lon){
    if(busy)return false;
    task(async()=>{
        await workspace({...payload(),lat,lon});
        $('lat').value=lat;
        $('lon').value=lon;
        showCentre(lat,lon);
        last=null;
        clearPrintImage();
        $('summary').textContent='Print centre moved. Select Generate preview to see the new sheet.';
        $('coords').textContent='';
    });
    return true;
}
function vectorFailure(){
    vectorFailed=true;
    const fallback=()=>{
        if(!vectorActive)return;
        if(busy){setTimeout(fallback,100);return;}
        task(()=>workspace());
    };
    setTimeout(fallback,0);
}
async function tryVector(p,signal){
    if(forceRaster||vectorFailed||p.base!=='osm')return false;
    const deadline=AbortSignal.any([signal,AbortSignal.timeout(7000)]);
    try{
        if(!vectorNav){
            const module=await import('/vector-build-'+document.body.dataset.vectorBuild+'/navigation.mjs');
            vectorNav=await module.createVectorNavigation($('nav-vector'),$('nav-vector-outline'),
                vectorCentre,vectorFailure,deadline);
        }
        if(!vectorNav.covers(p))return false;
        view.style.aspectRatio='900 / 600';
        // Let MapLibre measure the viewport even before the raster canvas is hidden.
        view.classList.add('vector-navigation');
        const used=await vectorNav.show(p,deadline);
        if(!used)return false;
        vectorActive=true;
        view.classList.add('vector-navigation');
        view.classList.remove('tiled-navigation');
        navigationTiles.stopPreload();
        viewImage.hidden=true;
        $('printrect').hidden=true;
        $('nav-engine').textContent='V2 · vector navigation';
        return true;
    }catch(error){
        deactivateVector();
        signal.throwIfAborted();
        vectorFailed=true;
        console.warn('Using V1 navigation',error);
        return false;
    }
}
async function workspace(p=payload()) {
    updateImageryDate({...payload(),lat:p.lat,lon:p.lon});
    p=navigationSettings(p);
    const zoom=viewZoom;
    const previous=$('viewstatus').textContent;
    $('viewstatus').textContent=`Loading ${sourceLabels[p.base||p.mode]}`;
    $('viewstatus').classList.add('loading-dots');
    $('viewloading').hidden = false;
    try {
        if(await tryVector(p,operationController.signal)){
            viewLast={p,zoom};
            updateNavigationInfo(zoom);
            $('viewstatus').textContent='';
            return;
        }
        deactivateVector();
        $('nav-engine').textContent=forceRaster?'V1 · raster navigation':
            vectorFailed?'V1 · vector map unavailable':'V1 · outside vector coverage';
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
        if(operationController?.signal.aborted) $('viewstatus').textContent=previous;
        else showError($('viewstatus'),error);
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
    if(vectorActive){vectorNav.zoom(-Math.log2(factor));return;}
    const next=Math.max(.5,Math.min(4,viewZoom*factor));
    if(next===viewZoom)return;
    viewZoom=next;
    viewImage.style.transform=`scale(${viewLast.zoom/viewZoom})`;
    setPrintRectangle(viewZoom);
    clearTimeout(zoomTimer);
    if(debounce)zoomTimer=setTimeout(()=>task(finishZoom),180);
    else task(finishZoom);
}

$('zoomin').onclick=()=>zoomView(1/1.25);
$('zoomout').onclick=()=>zoomView(1.25);
view.addEventListener('wheel',event=>{
    if(vectorActive||document.activeElement!==view||event.ctrlKey||!event.deltaY)return;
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
    if (vectorActive||event.target.closest('.nav-zoom') || busy || zoomTimer || !viewLast || event.button !== 0 || pinch) return;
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
    if(vectorActive||event.ctrlKey||event.metaKey||event.altKey||busy||pinch||zoomTimer||viewStart||!viewLast)return;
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

