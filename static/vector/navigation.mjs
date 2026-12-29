import * as maplibre from './maplibre-gl.mjs';
import {vectorStyle} from './style.mjs';

let protocolRegistered=false;
const responseJSON=async (url,signal)=>{
    const response=await fetch(url,{signal});
    if(!response.ok)throw Error('Vector map request failed');
    return response.json();
};
function insideRing(lon,lat,ring){
    let inside=false;
    for(let i=0,j=ring.length-1;i<ring.length;j=i++){
        const [x,y]=ring[i], [previousX,previousY]=ring[j];
        if((y>lat)!==(previousY>lat)&&lon<(previousX-x)*(lat-y)/(previousY-y)+x)inside=!inside;
    }
    return inside;
}
function coversPoint(coverage,lon,lat){
    const polygons=coverage.type==='Polygon'?[coverage.coordinates]:coverage.coordinates;
    return polygons.some(([exterior,...holes])=>insideRing(lon,lat,exterior)&&
        !holes.some(ring=>insideRing(lon,lat,ring)));
}
const key=p=>JSON.stringify([p.lat.toFixed(9),p.lon.toFixed(9),p.paper,p.landscape,p.scale]);

export async function createVectorNavigation(host,svg,onCentre,onFailure,signal){
    if(!protocolRegistered){
        const {Protocol}=window.pmtiles;
        const protocol=new Protocol();
        maplibre.addProtocol('pmtiles',protocol.tile);
        protocolRegistered=true;
    }
    const [coverage,manifest]=await Promise.all([
        responseJSON(new URL('coverage.json',import.meta.url),signal),
        responseJSON('/navigation/vector-manifest',signal),
    ]);
    if(!/^\/navigation\/vector-archive\/[0-9a-f]{12}\.pmtiles$/.test(manifest.archive))throw Error('Invalid vector manifest');
    const style=vectorStyle(manifest.archive);
    let map, settings, footprint, anchor, drawn='', syncing=false, ready=false;
    const path=svg.querySelector('path');
    const covers=p=>coversPoint(coverage,p.lon,p.lat);
    const exact=async(p,signal)=>responseJSON('/vector-outline?'+new URLSearchParams({settings:JSON.stringify(p)}),signal);
    function draw(){
        if(!map||!footprint)return;
        const w=svg.clientWidth,h=svg.clientHeight;
        const frame=[map.getZoom(),w,h].join('/');
        if(frame===drawn)return;
        drawn=frame;
        const origin=map.project(anchor);
        const points=footprint.coordinates[0].map(point=>{
            const screen=map.project(point);
            return [screen.x-origin.x+w/2,screen.y-origin.y+h/2].join(',');
        });
        path.setAttribute('d','M'+points.join('L')+'Z');
    }
    function dispose(){
        ready=false;
        map?.remove();
        map=null;
        settings=null;
        footprint=null;
        drawn='';
        host.hidden=true;
    }
    async function show(p,signal){
        if(!covers(p)){dispose();return false;}
        if(settings&&key(settings)===key(p))return true;
        const shape=await exact(p,signal);
        signal.throwIfAborted();
        const point=[p.lon,p.lat];
        footprint=shape;
        anchor=point;
        drawn='';
        settings=p;
        host.hidden=false;
        if(!map){
            const bounds=new maplibre.LngLatBounds();
            for(const vertex of shape.coordinates[0])bounds.extend(vertex);
            map=new maplibre.Map({container:host,style,bounds,fitBoundsOptions:{padding:38,maxZoom:14},
                minZoom:9,maxZoom:18,dragRotate:false,pitchWithRotate:false,
                pixelRatio:Math.min(devicePixelRatio,2),fadeDuration:80,renderWorldCopies:false,attributionControl:{compact:true}});
            map.setCenter(point);
            map.touchZoomRotate.disableRotation();
            map.addControl(new maplibre.ScaleControl({unit:'metric'}),'bottom-left');
            map.on('zoom',draw);
            map.on('resize',draw);
            map.on('moveend',()=>{
                if(!ready||syncing)return;
                const c=map.getCenter();
                if(Math.abs(c.lat-settings.lat)<1e-8&&Math.abs(c.lng-settings.lon)<1e-8)return;
                if(!onCentre(c.lat,c.lng)){
                    syncing=true;
                    try{map.jumpTo({center:[settings.lon,settings.lat]});}finally{syncing=false;}
                }
            });
            await new Promise((resolve,reject)=>{
                const cancel=()=>reject(signal.reason);
                const fail=event=>reject(event.error||Error('Vector map failed'));
                const done=()=>resolve();
                signal.addEventListener('abort',cancel,{once:true});
                map.once('error',fail);
                map.once('idle',done);
                if(signal.aborted)cancel();
            });
            map.on('error',event=>{if(ready)onFailure(event.error);});
            ready=true;
        }else{
            syncing=true;
            try{map.jumpTo({center:point});}finally{syncing=false;}
        }
        draw();
        return true;
    }
    return {covers,show,dispose,zoom:delta=>map?.easeTo({zoom:map.getZoom()+delta})};
}
