const [page]=await (await fetch('http://127.0.0.1:19327/json/list')).json();
const ws=new WebSocket(page.webSocketDebuggerUrl);
await new Promise(r=>ws.onopen=r);
let id=0;
function send(method,params){return new Promise(resolve=>{ws.onmessage=e=>{let m=JSON.parse(e.data);if(m.id===id)resolve(m.result)};ws.send(JSON.stringify({method,params,id:++id}))})}
await send('Emulation.setDeviceMetricsOverride',{width:390,height:840,deviceScaleFactor:1,mobile:true});
await send('Page.navigate',{url:new URL('/',process.argv[2]||'http://127.0.0.1:8769').href});
await new Promise(r=>setTimeout(r,500));
const result=await send('Runtime.evaluate',{awaitPromise:true,returnByValue:true,expression:`(async()=>{
    const wait=async(test)=>{for(let i=0;i<600;i++){
        if(test())return; await new Promise(r=>setTimeout(r,100));
    }throw Error($('status').textContent);};
    const check=(test,msg)=>{if(!test)throw Error(msg);};
    await wait(()=>typeof busy!=='undefined'&&!busy&&Boolean($('base').value));
    check(!document.querySelector('.map-help').open&&document.querySelector('.step-intro').tagName==='P','Instructions were not condensed');
    $('base').value='blank';
    $('base').dispatchEvent(new Event('change',{bubbles:true}));
    $('style').value='custom';
    $('style').dispatchEvent(new Event('change',{bubbles:true}));
    $('updatepreview').click();
    await wait(()=>!busy&&previewIsCurrent());
    check(Math.abs($('preview').getBoundingClientRect().width-$('stage').clientWidth)<2,'Preview is not full-width');
    check($('expand-preview').textContent==='Expand','Missing Expand label');
    $('expand-preview').click();
    check($('expanded-preview').open,'Fullscreen did not open');
    $('expanded-preview').close();
    const longitude=Number($('lon').value);
    $('download').href='/print-file/test/map.pdf';
    $('download').hidden=false;
    const sheet=$('preview');
    sheet.setPointerCapture=()=>{};
    for(const [type,x] of [['pointerdown',100],['pointermove',124],['pointerup',124]])
        sheet.dispatchEvent(new PointerEvent(type,{clientX:x,clientY:100}));
    check($('stage').getAttribute('aria-busy')==='true'&&$('previewloading').textContent==='Updating preview…','No update state after drag');
    check($('download').hidden&&!$('download').hasAttribute('href'),'Previous PDF still available');
    await wait(()=>!busy&&previewIsCurrent()&&Math.abs(Number($('lon').value)-longitude)>.0001);
    check(!$('preparefiles').hidden&&$('download').hidden,'Export should require the new preview');
    return 'PASS concise instructions, wide preview, Expand, drag update and stale PDF protection';
})()`});
if(!result?.result?.value?.startsWith?.('PASS'))throw Error(JSON.stringify(result));
console.log(result.result.value);ws.close();
