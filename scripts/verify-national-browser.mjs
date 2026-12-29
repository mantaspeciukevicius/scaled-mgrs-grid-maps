const [page]=await (await fetch('http://127.0.0.1:19327/json/list')).json();
const ws=new WebSocket(page.webSocketDebuggerUrl);
await new Promise(r=>ws.onopen=r);
let id=0;
function send(method,params){return new Promise(resolve=>{ws.onmessage=e=>{let m=JSON.parse(e.data);if(m.id===id)resolve(m.result)};ws.send(JSON.stringify({method,params,id:++id}))})}
import assert from 'node:assert/strict';
const origin=process.argv[2]||'http://127.0.0.1:8769';
await send('Page.enable');
await send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:2,mobile:true});
for(const [name,lat,lon,expected] of [
    ['Klaipėda',55.7033,21.1443,'V2'],
    ['Kaunas',54.8985,23.9036,'V2'],
    ['Šiauliai',55.9349,23.3137,'V2'],
    ['Visaginas',55.598,26.438,'V2'],
    ['Outside Lithuania',54.2,25.9,'V1'],
]){
    const settings={lat,lon,base:'osm',grid:false,contours:false,paper:'A4',landscape:true,scale:50000,interval:10,overlays:{}};
    const url=new URL('/',origin);
    url.hash=new URLSearchParams({map:JSON.stringify(settings)});
    await send('Page.navigate',{url:'about:blank'});
    await send('Page.navigate',{url:url.href});
    await new Promise(r=>setTimeout(r,700));
    const result=await send('Runtime.evaluate',{awaitPromise:true,returnByValue:true,expression:`(async()=>{
        for(let i=0;i<200;i++){
            const result=document.querySelector('#nav-engine')?.textContent;
            if(typeof busy!=='undefined'&&!busy&&result){
                if(result.startsWith('V2')&&!document.querySelector('#nav-vector-outline path')?.getAttribute('d'))throw Error('Missing print outline');
                if(result.startsWith('V1')&&document.querySelector('#viewimage').hidden)throw Error('Missing raster fallback');
                return result;
            }
            await new Promise(r=>setTimeout(r,150));
        }
        throw Error(document.querySelector('#status')?.textContent);
    })()`});
    assert.ok(result?.result?.value?.startsWith(expected),JSON.stringify({name,expected,result}));
    console.log(name,result.result.value);
}
ws.close();
