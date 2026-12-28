'use strict';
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
    updateImageryDate({...payload(),lat:p.lat,lon:p.lon});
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

