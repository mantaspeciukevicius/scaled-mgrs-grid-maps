import http from 'node:http';

const upstream = process.argv[2] || 'http://127.0.0.1:8769';
const restricted = process.argv.includes('--restricted-preview');
const requestsThroughProxy = [];
let base = upstream;
let proxy;
if (restricted) {
    // Model a preview that allows reads and same-origin images only.
    proxy = http.createServer((request,response) => {
        if(!request.url.startsWith('/') || request.url.startsWith('//')){
            response.writeHead(400);
            response.end();
            return;
        }
        const target = new URL(request.url,upstream);
        requestsThroughProxy.push({method:request.method,path:target.pathname});
        if(request.method!=='GET'){
            response.writeHead(403,'Blocked');
            response.end('Blocked');
            return;
        }
        const forwarded=http.get(target, incoming => {
            response.writeHead(incoming.statusCode,{
                ...incoming.headers,
                'content-security-policy':"img-src 'self'",
            });
            incoming.pipe(response);
        });
        forwarded.on('error', () => {
            response.writeHead(502);
            response.end('Upstream unavailable');
        });
        response.on('close',()=>forwarded.destroy());
    });
    await new Promise(resolve=>proxy.listen(0,'127.0.0.1',resolve));
    base='http://127.0.0.1:'+proxy.address().port;
    const rejected=await fetch(base+'/sheet',{method:'POST'});
    if(rejected.status!==403)throw Error('Preview test did not block POST');
}
const endpoint = 'http://127.0.0.1:19322';
const target = (await (await fetch(endpoint + '/json/list')).json()).find(x => x.type === 'page');
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise(resolve => ws.addEventListener('open', resolve, {once:true}));
let id = 0;
const pending = new Map();
const errors = [];
ws.addEventListener('message', ({data}) => {
    const message = JSON.parse(data);
    if(message.method === 'Runtime.exceptionThrown') errors.push(message.params.exceptionDetails.text);
    pending.get(message.id)?.(message);
});
function command(method, params={}) {
    return new Promise((resolve,reject) => {
        pending.set(++id, message => {
            pending.delete(message.id);
            if(message.error) reject(message.error);
            else resolve(message.result);
        });
        ws.send(JSON.stringify({id,method,params}));
    });
}
await command('Page.enable');
await command('Runtime.enable');
await command('Emulation.setDeviceMetricsOverride',{width:restricted?390:1450,height:restricted?844:1100,deviceScaleFactor:1,mobile:restricted});
const loaded = new Promise(resolve => {
    ws.addEventListener('message', function listener({data}) {
        if (JSON.parse(data).method === 'Page.loadEventFired') {
            ws.removeEventListener('message',listener);
            resolve();
        }
    });
});
await command('Page.navigate',{url:base});
await loaded;
const check = await command('Runtime.evaluate',{awaitPromise:true,returnByValue:true,expression:`(async()=>{
    const el = id => document.getElementById(id);
    const assert = (ok,msg) => {if(!ok) throw Error(msg)};
    const ready = async () => {
        for(let i=0;i<600;i++){
            if(el('status').textContent==='Ready' && el('viewimage').naturalWidth)return;
            if(el('status').textContent && !['Ready','Working…'].includes(el('status').textContent))
                throw Error(el('status').textContent);
            await new Promise(resolve=>setTimeout(resolve,150));
        }
        throw Error('UI did not become ready');
    };
    await ready();
    if (${restricted}) {
        assert(el('viewimage').naturalWidth===900 && !el('viewimage').hidden,'Navigation PNG failed to display');
        assert(el('preview').naturalWidth>500 && !el('preview').hidden,'Print PNG failed to display');
        assert(el('viewimage').src.startsWith(location.origin+'/viewport?'),'Map did not recover from blocked blob images');
        assert(el('preview').src.startsWith(location.origin+'/preview?'),'Print preview did not recover from blocked blob images');
        el('preview').scrollIntoView();
        const originalFetch=window.fetch;
        window.fetch=(path,...args)=>String(path).startsWith('/sheet?')
            ?Promise.resolve(new Response('Blocked',{status:403,statusText:'Blocked'}))
            :originalFetch(path,...args);
        el('settings').requestSubmit();
        for(let i=0;i<60&&!el('status').textContent.includes('HTTP 403');i++)
            await new Promise(resolve=>setTimeout(resolve,50));
        assert(el('status').textContent.includes('Print settings (HTTP 403)'), 'Blocked response lacks action and status');
        assert(el('viewimage').naturalWidth===900,'Previous map disappeared after a failed refresh');
        window.fetch=originalFetch;
        let download;
        HTMLAnchorElement.prototype.click=function() {
            if(this.download==='map.pdf')download=this.href;
        };
        el('download').click();
        await ready();
        assert(download?.startsWith(location.origin+'/pdf?'),'PDF link is not same-origin');
        const pdfResponse=await fetch(download);
        assert(pdfResponse.ok && (await pdfResponse.blob()).type==='application/pdf','PDF response failed');
        return 'PASS mobile preview with POST and blob images blocked, visible maps, useful HTTP 403, PDF download';
    }
    assert(el('base').value==='osm','OSM is the active base');
    assert(el('preview').naturalWidth>0,'Missing preview');
    if (${process.argv.includes('--geoportal')}) {
        for(const id of ['aerial','aerial2','topo','detail']){
            const option=[...el('base').options].find(item=>item.value===id);
            assert(option && !option.disabled,id+' base is unavailable');
        }
        el('lat').value='55.265';
        el('lon').value='25.775';
        el('style').value='hybrid';
        el('style').dispatchEvent(new Event('change'));
        await ready();
        assert(el('base').value==='aerial','Hybrid preset did not select ORT10LT');
        for(const id of ['roads','tracks','names']){
            const overlay=document.querySelector('#overlays input[value='+id+']');
            assert(overlay?.checked,id+' hybrid overlay is unchecked');
        }
        return 'PASS Geoportal base availability and Labanoras aerial hybrid preview';
    }
    if (${process.argv.includes('--grpk')}) {
        const source = [...el('base').options].find(option=>option.value==='grpk_local');
        assert(source && !source.disabled,'Local GRPK source is unavailable');
        for(const layer of ['wetlands','forest_boundaries','forest_lines']){
            const control=document.querySelector('#overlays input[value='+layer+']');
            assert(control && !control.disabled,layer+' is unavailable');
        }
        el('base').value='grpk_local';
        el('lat').value='55.265';
        el('lon').value='25.775';
        el('settings').requestSubmit();
        await ready();
        return 'PASS local GRPK base preview and availability of wetlands, forest boundaries and forest rides';
    }
    const before = el('viewstatus').textContent;
    const scale=el('scale').value;
    el('zoomin').click();
    await ready();
    assert(el('viewstatus').textContent!==before && el('scale').value===scale,'Navigation changed print scale');
    el('mgrs').value='35ULA8910661342';
    el('search').click();
    await ready();
    assert(Math.abs(Number(el('lat').value)-54.6872)<.0001,'MGRS search mismatch');
    el('style').value='forest';
    el('style').dispatchEvent(new Event('change'));
    await ready();
    const contour = document.querySelector('#overlays input[value=contours]');
    assert(contour.checked,'Forest preset did not toggle contours');
    el('contours-opacity').value='42';
    el('grid').checked=false;
    window.prompt=()=> 'Browser smoke';
    el('savepreset').click();
    contour.checked=false;
    el('preset').dispatchEvent(new Event('change'));
    await ready();
    assert(contour.checked && el('contours-opacity').value==='42' && !el('grid').checked,'Saved preset did not restore layers');
    const requests=[];
    const originalFetch=window.fetch;
    window.fetch=(path,...args)=>{
        requests.push(new URL(path,location.href).pathname);
        return originalFetch(path,...args);
    };
    const previousLon=Number(el('lon').value);
    const target=el('viewport');
    target.setPointerCapture=()=>{};
    target.dispatchEvent(new PointerEvent('pointerdown',{clientX:200,clientY:100}));
    target.dispatchEvent(new PointerEvent('pointermove',{clientX:225,clientY:110}));
    assert(el('viewimage').style.transform.includes('25px'),'Drag did not move image');
    target.dispatchEvent(new PointerEvent('pointerup',{clientX:225,clientY:110}));
    await ready();
    assert(Number(el('lon').value)<previousLon,'Drag did not update longitude');
    assert(requests.includes('/viewport') && !requests.includes('/preview'),'Panning regenerated the print preview');
    assert(el('preview').hidden,'The previous sheet is still shown after moving the print centre');
    const beforeWheel=el('viewstatus').textContent;
    requests.length=0;
    target.focus();
    for(let i=0;i<3;i++)target.dispatchEvent(new WheelEvent('wheel',{deltaY:-90,cancelable:true}));
    for(let i=0;i<60&&!requests.includes('/viewport');i++)await new Promise(resolve=>setTimeout(resolve,25));
    await ready();
    assert(requests.filter(path=>path==='/viewport').length===1,'Wheel gesture did not coalesce into one viewport render');
    assert(el('viewstatus').textContent!==beforeWheel && el('scale').value===scale,'Wheel zoom changed the print scale');
    const beforeKey=Number(el('lat').value);
    target.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowUp',cancelable:true}));
    await ready();
    assert(Number(el('lat').value)>beforeKey,'Keyboard navigation did not move north');
    el('settings').requestSubmit();
    await ready();
    assert(!el('preview').hidden,'Update preview did not restore the sheet');
    window.fetch=originalFetch;
    let downloaded;
    const originalClick=HTMLAnchorElement.prototype.click;
    HTMLAnchorElement.prototype.click=function() {
        if(this.download==='map.pdf')downloaded=fetch(this.href).then(response=>response.arrayBuffer());
        else originalClick.call(this);
    };
    el('download').click();
    await ready();
    assert(downloaded,'Browser did not start a PDF download');
    const pdf=await downloaded;
    assert(new TextDecoder().decode(pdf.slice(0,5))==='%PDF-','Download body is not a PDF');
    HTMLAnchorElement.prototype.click=originalClick;
    return 'PASS OSM default, preview, navigation zoom, MGRS search, forest preset, saved settings, drag without preview render, batched wheel zoom, keyboard pan, PDF download';
})()`});
if(check.exceptionDetails || errors.length) {
    console.error(check.exceptionDetails?.exception?.description || errors);
    ws.close();
    process.exitCode = 1;
} else {
    console.log(check.result.value);
    const screenshot=await command('Page.captureScreenshot',{format:'png'});
    const screenshotPath=restricted?'validation/browser-restricted.png':process.argv.includes('--geoportal')?'validation/geoportal/browser.png':
        process.argv.includes('--grpk')?'validation/browser-grpk.png':'validation/browser.png';
    (await import('node:fs')).writeFileSync(screenshotPath,Buffer.from(screenshot.data,'base64'));
    ws.close();
}

if (proxy) {
    const paths = requestsThroughProxy.filter(request=>request.method==='GET').map(request=>request.path);
    if (!paths.includes('/viewport') || !paths.includes('/preview') || !paths.includes('/pdf')) process.exitCode=1;
    proxy.close();
}
