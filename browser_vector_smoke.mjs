import fs from 'node:fs';
const [page]=await (await fetch('http://127.0.0.1:19327/json/list')).json();
const ws=new WebSocket(page.webSocketDebuggerUrl);
await new Promise(r=>ws.onopen=r);
let id=0;
function send(method,params){return new Promise(resolve=>{ws.onmessage=e=>{let m=JSON.parse(e.data);if(m.id===id)resolve(m.result)};ws.send(JSON.stringify({method,params,id:++id}))})}
import assert from 'node:assert/strict';
const url=new URL('/',process.argv[2]||'http://127.0.0.1:8769').href;
await send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:2,mobile:true});
await send('Emulation.setTouchEmulationEnabled',{enabled:true,maxTouchPoints:2});
const evalJS=async code=>{
    const out=await send('Runtime.evaluate',{awaitPromise:true,returnByValue:true,expression:`(async()=>{
        const $=id=>document.getElementById(id);
        const wait=async(test)=>{for(let i=0;i<600;i++){
            if(test())return;
            await new Promise(r=>setTimeout(r,150));
        }throw Error(JSON.stringify({engine:$('nav-engine')?.textContent,status:$('status')?.textContent,view:$('viewstatus')?.textContent, export:$('exportstatus')?.textContent}));};
        ${code}
    })()`});
    if(!out||out.exceptionDetails)throw Error(JSON.stringify(out));
    return out.result.value;
};
async function navigate(target){
    await send('Page.navigate',{url:'about:blank'});
    await send('Page.navigate',{url:target});
    await new Promise(r=>setTimeout(r,600));
}
await navigate(url);
const pos=await evalJS(`
    await wait(()=>$('nav-engine')?.textContent.startsWith('V2')&&!busy);
    const box=$('nav-vector').getBoundingClientRect();
    window.initialPrintPath=$('nav-vector-outline').querySelector('path').getAttribute('d');
    window.initialLongitude=Number($('lon').value);
    if(!window.initialPrintPath||box.width<200)throw Error('Missing navigation map or outline');
    return [Math.round(box.left+box.width/2),Math.round(box.top+box.height/2)];
`);
const [x,y]=pos;
await send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x,y,id:1}]});
for(const dx of [18,34,50]){
    await send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[{x:x+dx,y,id:1}]});
    await new Promise(r=>setTimeout(r,60));
}
assert.equal(await evalJS("return $('nav-vector-outline').querySelector('path').getAttribute('d')===window.initialPrintPath;"),true);
await send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
await evalJS("await wait(()=>!busy&&Math.abs(Number($('lon').value)-window.initialLongitude)>.0001);");
console.log('PASS V2 touch drag, centred outline and synchronized print centre');
await evalJS(`
    if($('base').value!=='osm'){
        $('base').value='osm';
        $('base').dispatchEvent(new Event('change',{bubbles:true}));
        $('style').value='street';
        $('style').dispatchEvent(new Event('change',{bubbles:true}));
    }
    $('updatepreview').click();
    await wait(()=>!busy&&previewIsCurrent()&&!$('preparefiles').hidden);
    $('preparefiles').click();
    await wait(()=>$('exportprogress').hidden&&!$('download').hidden);
    const r=await fetch($('download').href);
    const bytes=await r.arrayBuffer();
    if(!r.ok||new TextDecoder().decode(bytes.slice(0,5))!=='%PDF-')throw Error('Invalid PDF');
    return bytes.byteLength;
`).then(n=>console.log('PASS full app preview and PDF export',n));
await send('Page.enable');
await send('Network.enable');
await send('Page.addScriptToEvaluateOnNewDocument',{source:`
const getContext=HTMLCanvasElement.prototype.getContext;
HTMLCanvasElement.prototype.getContext=function(type,...args){
    if(type==='webgl'||type==='webgl2'||type==='experimental-webgl')return null;
    return getContext.call(this,type,...args);
};`});
await navigate(url);
await evalJS("await wait(()=>!busy&&$('nav-engine')?.textContent.includes('vector map unavailable')&&!$('viewimage').hidden&&$('nav-vector').hidden);");
console.log('PASS automatic V1 fallback with WebGL disabled');
ws.close();
