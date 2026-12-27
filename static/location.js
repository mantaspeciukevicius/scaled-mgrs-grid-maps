'use strict';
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
