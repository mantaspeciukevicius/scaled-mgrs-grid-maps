const [page]=await (await fetch('http://127.0.0.1:19327/json/list')).json();
const ws=new WebSocket(page.webSocketDebuggerUrl);
await new Promise(r=>ws.onopen=r);
let id=0;
function send(method,params){return new Promise(resolve=>{ws.onmessage=e=>{let m=JSON.parse(e.data);if(m.id===id)resolve(m.result)};ws.send(JSON.stringify({method,params,id:++id}))})}
import assert from 'node:assert/strict';
await send('Emulation.setDeviceMetricsOverride',{width:390,height:840,deviceScaleFactor:1,mobile:true});
await send('Emulation.setTouchEmulationEnabled',{enabled:true,maxTouchPoints:2});
await send('Page.navigate',{url:new URL('/',process.argv[2]||'http://127.0.0.1:8769').href});
await new Promise(r=>setTimeout(r,500));
const evaluate=async expression=>{
    const result=await send('Runtime.evaluate',{awaitPromise:true,returnByValue:true,expression});
    if(!result||result.exceptionDetails)throw Error(JSON.stringify(result));
    return result.result.value;
};
const before=await evaluate(`(async()=>{
    const wait=async(test)=>{for(let i=0;i<600;i++){
        if(test())return; await new Promise(r=>setTimeout(r,100));
    }throw Error($('status').textContent);};
    await wait(()=>typeof busy!=='undefined'&&!busy&&Boolean($('base').value));
    $('base').value='blank';
    $('base').dispatchEvent(new Event('change',{bubbles:true}));
    $('style').value='custom';
    $('style').dispatchEvent(new Event('change',{bubbles:true}));
    $('updatepreview').click();
    await wait(()=>!busy&&previewIsCurrent()&&!$('preparefiles').hidden);
    if(!$('preparefiles').textContent.includes('print-quality'))throw Error('Missing print-quality guidance');
    $('expand-preview').click();
    const box=$('expanded-scroll').getBoundingClientRect();
    return {x:Math.round(box.left+box.width/2),y:Math.round(box.top+100),
        width:$('expanded-image').clientWidth,scale:visualViewport.scale};
})()`);
const {x,y}=before;
const fingers=spread=>[{x:x-spread,y,id:1},{x:x+spread,y,id:2}];
await send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:fingers(35)});
for(const spread of [55,75,95]){
    await send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:fingers(spread)});
    await new Promise(r=>setTimeout(r,60));
}
await send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
const after=await evaluate("({width:$('expanded-image').clientWidth,scale:visualViewport.scale,left:$('expanded-scroll').scrollLeft})");
assert.ok(after.width>before.width*1.5,JSON.stringify({before,after}));
assert.equal(after.scale,before.scale);
await send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x,y,id:1}]});
await send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[{x:x-60,y,id:1}]});
await send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
assert.ok(await evaluate("$('expanded-scroll').scrollLeft")>after.left);
assert.equal(await evaluate("($('close-expanded-preview').click(),visualViewport.scale)"),before.scale);
console.log('PASS pinching zooms the image, dragging pans, and the page scale stays unchanged');
ws.close();
