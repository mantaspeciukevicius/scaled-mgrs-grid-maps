'use strict';
let selectedTown = null;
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
    selectedTown = result.kind && result.name ? {name:result.name,lat:Number(result.lat),lon:Number(result.lon)} : null;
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

$('locate').onclick=()=>task(async()=>{
    const hint=$('gpsstatus');
    if(!navigator.geolocation) {
        hint.textContent='Location unavailable. Search or drag the map.';
        return;
    }
    const signal=operationController.signal;
    hint.textContent='Finding your location…';
    let position;
    try {
        position=await new Promise((resolve,reject)=>{
            signal.addEventListener('abort',()=>reject(signal.reason),{once:true});
            navigator.geolocation.getCurrentPosition(resolve,reject,
                {enableHighAccuracy:true,timeout:12000,maximumAge:30000});
        });
    } catch(error) {
        hint.textContent=signal.aborted?'':error.code===1?
            'Location permission denied. Search or drag the map.':
            'Location unavailable. Try again or search.';
        return;
    }
    hint.textContent='';
    const {latitude:lat,longitude:lon,accuracy}=position.coords;
    if(lat<53||lat>57||lon<18||lon>30) {
        hint.textContent='Outside the map area. Search for a location in Lithuania.';
        return;
    }
    await selectLocation({lat,lon,name:'My location (±'+Math.ceil(accuracy)+' m)'});
    $('pluscode').value='';
});
$('pluscode').addEventListener('input',()=>{$('gpsstatus').textContent='';});

let coverageKey,coverageTimer,coverageRequest;
function updateCoverage() {
    const p=payload();
    const [short,long]=p.paper==='A3'?[297,420]:[210,297];
    const km=mm=>Number((mm*p.scale/1e6).toFixed(3));
    $('distance').textContent='Print area · '+km((p.landscape?long:short)-20)+' × '+km((p.landscape?short:long)-30)+' km';
    const key=JSON.stringify(p);
    if(key===coverageKey)return;
    coverageKey=key;
    clearTimeout(coverageTimer);
    coverageRequest?.abort();
    const label=$('coverage');
    label.textContent='';
    coverageTimer=setTimeout(async()=>{
        const controller=coverageRequest=new AbortController();
        try {
            const response=await fetch(requestUrl('/coverage',p),{signal:AbortSignal.any([controller.signal,AbortSignal.timeout(8000)])});
            if(!response.ok)throw Error();
            const {warnings}=await response.json();
            if(!controller.signal.aborted)label.textContent=warnings.join(' ');
        } catch {
            if(!controller.signal.aborted){
                label.textContent='Coverage check unavailable. Try generating a preview.';
                coverageKey=null;
            }
        }
    },250);
}
$('settings').addEventListener('change',updateCoverage);

// Metadata is independent of the map operation and never delays rendering.
let imageryDateTimer, imageryDateRequest, imageryDateKey;
function updateImageryDate(p=payload()) {
    const source=p.base||p.mode;
    const aerial=source==='aerial'||source==='hybrid';
    const key=aerial?`${p.lat},${p.lon}`:null;
    if(key===imageryDateKey)return;
    imageryDateKey=key;
    clearTimeout(imageryDateTimer);
    imageryDateRequest?.abort();
    const status=$('imagery-date');
    status.hidden=!aerial;
    if(status.hidden)return;
    status.textContent='Imagery acquisition date: checking…';
    const controller=new AbortController();
    imageryDateRequest=controller;
    const url='/imagery-date?'+new URLSearchParams({lat:p.lat,lon:p.lon});
    const unavailable='Imagery acquisition date at print centre: unavailable';
    async function lookup(retryAllowed) {
        let retryable=false;
        try {
            const response=await fetch(url,{signal:AbortSignal.any([controller.signal,AbortSignal.timeout(7000)])});
            if(response.ok){
                const data=await response.json();
                if(controller.signal.aborted)return;
                if(data.date){
                    status.textContent=`Provider-reported ${data.imagery_type} date at print centre: ${data.date}`;
                    return;
                }
                retryable=data.status==='retryable';
            }else{
                retryable=response.status===408||response.status>=500;
            }
        } catch {
            retryable=true;
        }
        if(controller.signal.aborted)return;
        if(retryAllowed&&retryable){
            status.textContent='Imagery acquisition date: retrying…';
            imageryDateTimer=setTimeout(()=>lookup(false),1000);
        }else{
            status.textContent=unavailable;
        }
    }
    imageryDateTimer=setTimeout(()=>lookup(true),300);
}
