import http from 'node:http';

const upstream = process.argv[2] || 'http://127.0.0.1:8769';
const allSources = process.argv.includes('--all-sources');
const restricted = allSources || process.argv.includes('--restricted-preview');
const requestsThroughProxy = [];
const cachedResponses = new Map();
const blockedPrint = {start:0,poll:0,slices:0,image:0};
const printJobs = new Set();
const previewJobs = new Set();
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
        if(request.method!=='GET'||['/viewport','/preview','/pdf'].includes(target.pathname)){
            response.writeHead(403,'Blocked');
            response.end('Blocked');
            return;
        }
        const mapJob=target.pathname.startsWith('/map-render/');
        const pdfStart=target.pathname.startsWith('/map-render/start/exports/');
        if(target.pathname.startsWith('/print-image/') && !blockedPrint.image++){
            response.writeHead(403,'Blocked');
            response.end('Blocked');
            return;
        }
        if(!allSources && pdfStart && !blockedPrint.start++){
            response.writeHead(403,'Blocked');
            response.end('Blocked');
            return;
        }
        const match=target.pathname.match(/^\/map-render\/result\/([^/]+)\/(poll|slice)\//);
        if(!allSources && match?.[2]==='slice' && previewJobs.has(match[1])){
            response.writeHead(403,'Blocked');
            response.end('Blocked');
            return;
        }
        if(!allSources && match?.[2]==='poll' && printJobs.has(match[1]) && !blockedPrint.poll++){
            response.writeHead(403,'Blocked');
            response.end('Blocked');
            return;
        }
        // Model a preview cache that keys responses by path and ignores queries.
        if(mapJob && cachedResponses.has(target.pathname)){
            const cached=cachedResponses.get(target.pathname);
            response.writeHead(cached.status,cached.headers);
            response.end(cached.body);
            return;
        }
        // Preserve application authentication and idempotency headers through the test proxy.
        const headers = Object.fromEntries(['x-map-download-token','idempotency-key','x-map-cleanup-token'].filter(name=>request.headers[name]!==undefined).map(name=>[name,request.headers[name]]));
        const forwarded=http.get(target, {headers}, incoming => {
            if(mapJob){
                const chunks=[];
                incoming.on('data',chunk=>chunks.push(chunk));
                incoming.on('end',()=>{
                    const body=Buffer.concat(chunks);
                    if(!allSources && /\/map-render\/start\/(pdf|preview)\//.test(target.pathname) && incoming.statusCode===202)
                        printJobs.add(JSON.parse(body).job);
                    if(target.pathname.startsWith('/map-render/start/preview/') && incoming.statusCode===202)
                        previewJobs.add(JSON.parse(body).job);
                    if(!allSources && match?.[2]==='slice' && body.length>16000){
                        blockedPrint.slices++;
                        response.writeHead(403,'Blocked');
                        response.end('Blocked');
                        return;
                    }
                    if(incoming.statusCode<300)cachedResponses.set(target.pathname,{status:incoming.statusCode,headers:incoming.headers,body});
                    response.writeHead(incoming.statusCode,incoming.headers);
                    response.end(body);
                });
                return;
            }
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
    if((await fetch(base+'/viewport')).status!==403)throw Error('Preview test did not block binary viewport');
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
        for(let i=0;i<1800;i++){
            if(!busy && el('status').textContent)throw Error(el('status').textContent);
            if(!busy && baseCatalog.length && !el('viewimage').hidden && el('viewimage').width)return;
            await new Promise(resolve=>setTimeout(resolve,150));
        }
        throw Error('UI did not become ready');
    };
    const filesReady = async () => {
        for(let i=0;i<1800;i++){
            if(el('exportprogress').hidden){
                assert(!el('exportstatus').textContent, el('exportstatus').textContent);
                return;
            }
            await new Promise(resolve=>setTimeout(resolve,150));
        }
        throw Error('Print files did not become ready');
    };
    await ready();
    const steps=[...document.querySelectorAll('#settings > .step')];
    assert(steps.length===3&&steps.map(step=>step.getAttribute('aria-labelledby')).join()==='area-heading,style-heading,print-heading',
        'The three workflow steps are missing or out of order');
    assert(steps[0].contains(el('viewimage'))&&steps[1].contains(el('base'))&&steps[2].contains(el('download')),
        'Map workflow controls are in the wrong step');
    assert(el('base').required&&el('style').required,'Map source and print style must be required');
    assert(getComputedStyle(document.documentElement).colorScheme==='dark','Dark mode is not active');
    assert(el('printpanel').hidden,'Print preview appeared before a render was requested');
    assert(el('updatepreview').classList.contains('preview-next') && el('preparefiles').hidden,
        'The preview button should guide users before exports are available');
    const providers=[...el('base').options].filter(option=>option.value&&option.value!=='legacy');
    assert(providers[0].value==='topo','TOP50LKS is not at the top of the source list');
    if(!providers[0].disabled){
        assert(el('base').value==='topo'&&el('style').value==='topographic','Topographic defaults were not selected');
    }
    assert(document.querySelectorAll('.required-mark').length===2,'Required field marks are missing');
    assert(!el('viewstatus').textContent,'Navigation status is visible while idle');
    assert(!el('overlays').closest('details').open,'Custom overlays should start collapsed');
    const pixels=(element)=>{
        const data=element.getContext('2d').getImageData(0,0,element.width,element.height).data;
        const colors=new Set();
        for(let i=0;i<data.length;i+=160)colors.add(data[i]);
        return colors.size;
    };
    assert(!el('viewimage').hidden && pixels(el('viewimage'))>30,'Startup map has no geographic pixels');
    if (${restricted}) {
        if (${allSources}) {
            el('sourcechecks').open=true;
            const sourceNames=['Blank','OpenStreetMap','GRPK (local)','ORT10LT','TOP50LKS','GRPK (Geoportal)'];
            const reports=[];
            for(const [lat,lon,isForest] of [[54.6872,25.2797,false],[55.265,25.775,true]]){
                el('lat').value=lat;
                el('lon').value=lon;
                el('checksources').click();
                await ready();
                const rows=[...el('sourcechecklist').children].map(node=>node.textContent);
                assert(rows.length===6,'Expected six source checks: '+rows.join(' / '));
                for(const name of sourceNames){
                    const row=rows.find(value=>value.startsWith(name+': '));
                    assert(row,'Missing check for '+name);
                    assert(row.includes('Rendered'),row);
                }
                reports.push({lat,lon,rows});
            }
            el('sourcechecks').scrollIntoView();
            return reports;
        }
        el('pluscode').value='P56Q+XMP Vilnius, Vilnius City Municipality';
        el('searchplus').click();
        await ready();
        assert(Math.abs(Number(el('lat').value)-54.712454)<.00003,'Wrong Plus Code latitude');
        assert(Math.abs(Number(el('lon').value)-25.189188)<.00003,'Wrong Plus Code longitude');
        assert(el('summary').textContent.includes('Plus Code'),'Missing Plus Code confirmation');
        assert(el('scale').value==='50000','Expected 1:50,000 by default');
        el('base').value='topo';
        el('base').dispatchEvent(new Event('change'));
        el('style').value='topographic';
        const fetchWithNoSheet=window.fetch;
        window.fetch=(path,...args)=>String(path).startsWith('/sheet?')
            ?Promise.resolve(new Response('Blocked',{status:403}))
            :fetchWithNoSheet(path,...args);
        el('style').dispatchEvent(new Event('change',{bubbles:true}));
        assert(el('printpanel').hidden && el('preparefiles').hidden,'Selecting a style started a render');
        el('settings').requestSubmit();
        await ready();
        assert(!el('preview').hidden && el('summary').textContent.includes('20 mm grid'),'TOP50LKS preview failed with /sheet blocked');
        assert(el('preview').getBoundingClientRect().height>0 && pixels(el('preview'))>30,
            'TOP50LKS preview canvas is blank or hidden below the controls');
        assert(typeof el('preview').onpointerup==='function','Preview drag is not connected');
        for(let i=0;i<60&&!printContext.bitmap;i++)await new Promise(resolve=>setTimeout(resolve,50));
        assert(printContext.bitmap?.width>0,'Surrounding print map did not load');
        const proof=el('preview');
        proof.setPointerCapture=()=>{};
        const box=proof.getBoundingClientRect();
        const pointer={pointerId:1,clientX:box.left+box.width/2,clientY:box.top+box.height/2};
        proof.dispatchEvent(new PointerEvent('pointerdown',pointer));
        proof.dispatchEvent(new PointerEvent('pointermove',{...pointer,clientX:pointer.clientX+30}));
        assert(!el('previewdrag').hidden&&pixels(el('previewdrag'))>30,
            'Print map did not draw immediately during drag');
        proof.dispatchEvent(new PointerEvent('pointercancel',pointer));
        assert(el('previewdrag').hidden,'Cancelling a drag did not restore the sheet');
        assert(el('mode').hidden&&el('mode').getBoundingClientRect().width===0,'Legacy map mode is visible');
        assert(/^[0-9]{2}[UV] [A-Z]{2} [0-9]{4} [0-9]{4}$/.test(el('coords').textContent),
            'Preview centre does not use a spaced 10 m MGRS reference');
        assert(el('fullimage').hidden&&el('download').hidden&&el('directpdf').hidden,'Export links appeared before preparation');
        const image=await fetch(el('directpreview').href);
        assert(image.ok && image.headers.get('content-type').includes('image/jpeg'),'Direct preview image failed');
        window.fetch=fetchWithNoSheet;
        el('base').value='osm';
        el('base').dispatchEvent(new Event('change'));
        el('style').value='street';
        el('style').dispatchEvent(new Event('change',{bubbles:true}));
        el('settings').requestSubmit();
        await ready();
        assert(!el('preview').hidden && pixels(el('preview'))>30,'Print preview has no geographic pixels');
        const originalFetch=window.fetch;
        window.fetch=(path,...args)=>(String(path).startsWith('/navigation/layout') || String(path).startsWith('/map-render/start/viewport/'))
            ?Promise.resolve(new Response('Blocked',{status:403,statusText:'Blocked'}))
            :originalFetch(path,...args);
        el('zoomin').click();
        for(let i=0;i<60&&!el('status').textContent.includes('HTTP 403');i++)
            await new Promise(resolve=>setTimeout(resolve,50));
        assert(el('status').textContent.includes('Navigation map for OpenStreetMap (HTTP 403)'), 'Blocked response lacks source, action and status');
        assert(!el('viewimage').hidden && pixels(el('viewimage'))>30,'Previous map disappeared after a failed refresh');
        window.fetch=originalFetch;
        const viewport=el('viewport');
        viewport.setPointerCapture=()=>{};
        const oldLon=Number(el('lon').value);
        viewport.dispatchEvent(new PointerEvent('pointerdown',{clientX:100,clientY:100,pointerId:1,pointerType:'touch'}));
        viewport.dispatchEvent(new PointerEvent('pointermove',{clientX:125,clientY:110,pointerId:1,pointerType:'touch'}));
        viewport.dispatchEvent(new PointerEvent('pointerup',{clientX:125,clientY:110,pointerId:1,pointerType:'touch'}));
        await ready();
        assert(Number(el('lon').value)<oldLon && pixels(el('viewimage'))>30,'Mobile drag did not update the rendered map');
        window.fetch=(path,options)=>(String(path).startsWith('/navigation/layout') || String(path).startsWith('/map-render/start/viewport/'))
            ?new Promise((resolve,reject)=>options.signal.addEventListener('abort',()=>reject(options.signal.reason),{once:true}))
            :originalFetch(path,options);
        el('sourcechecks').open=true;
        el('checksources').click();
        const stop=el('sourcechecks').querySelector('.cancel-operation');
        assert(!stop.hidden && !stop.disabled,'Stop checks is unavailable during a stalled fetch');
        stop.click();
        for(let i=0;i<60&&el('checksources').disabled;i++)await new Promise(resolve=>setTimeout(resolve,50));
        assert(!el('checksources').disabled && el('sourcecheckstatus').textContent.startsWith('Stopped.'),'Stopping did not unlock the map checks');
        window.fetch=originalFetch;
        el('settings').requestSubmit();
        await ready();
        const print = el('preview');
        print.setPointerCapture = () => {};
        const printLon = Number(el('lon').value);
        for (const [type,x] of [['pointerdown',100],['pointermove',124],['pointerup',124]]) {
            print.dispatchEvent(new PointerEvent(type,{clientX:x,clientY:100,pointerId:5,pointerType:'touch'}));
        }
        await ready();
        assert(Number(el('lon').value)<printLon && viewLast.p.lon===Number(el('lon').value),
            'Moving the print preview did not synchronise navigation');
        el('preparefiles').click();
        assert(!el('exportprogress').hidden&&el('download').hidden&&el('directpdf').hidden&&el('fullimage').hidden,
            'Pending exports exposed a link or skipped loading feedback');
        const priorZoom = viewLast.zoom;
        const priorScale = el('scale').value;
        const touch = (type,id,x) => viewport.dispatchEvent(new PointerEvent(type,{
            clientX:x,clientY:100,pointerId:id,pointerType:'touch'
        }));
        touch('pointerdown',11,100);
        touch('pointerdown',12,200);
        touch('pointermove',12,250);
        assert(el('viewimage').style.transform.startsWith('scale('),'Pinch did not update the map during export');
        touch('pointerup',12,250);
        touch('pointerup',11,100);
        await ready();
        assert(viewLast.zoom<priorZoom && el('scale').value===priorScale,'Pinch changed the print scale or failed to zoom');
        await filesReady();
        assert(!el('fileexpiry').hidden,'Export links are missing their expiry notice');
        assert(el('exportprogress').hidden&&!el('download').hidden&&!el('directpdf').hidden&&!el('fullimage').hidden,
            'Completed exports did not reveal the links');
        assert(el('fullimage').getBoundingClientRect().left>el('directpreview').getBoundingClientRect().left,
            'Full-size PNG link is missing from the right side of the preview links');
        const native=await fetch(el('directpdf').href);
        assert(native.ok&&native.headers.get('content-disposition')?.includes('attachment'),'Direct PDF attachment failed');
        assert(new TextDecoder().decode((await native.arrayBuffer()).slice(0,5))==='%PDF-','Direct download is not a PDF');
        const png=await fetch(el('fullimage').href);
        assert(png.ok&&png.headers.get('content-type').includes('image/png'),'Full-size image is not a PNG');
        const fullImage=await createImageBitmap(await png.blob());
        assert(fullImage.width>=2480,'Full-size image does not have print resolution');
        fullImage.close();
        el('pluscode').value='Labanoras';
        el('searchplus').click();
        await ready();
        const match=el('placematches').querySelector('button');
        if (!el('placematches').hidden) {
            assert(match?.textContent.startsWith('Labanoras'),'No matching town in the browser');
            match.click();
            await ready();
        } else {
            assert(el('pluscode').value==='Labanoras','Single town was not selected');
        }
        assert(Math.abs(Number(el('lat').value)-55.27)<.03,'Town choice did not move the map');
        return 'PASS mobile preview with POST, binary responses and blob images blocked; startup map, mobile drag, cancel stalled source checks, Plus Code, print preview, HTTP 403 and PDF';
    }
    if (${process.argv.includes('--imagery')}) {
        const originalFetch=window.fetch;
        const calls=[];
        window.fetch=(input,options={})=>{
            const url=new URL(input,location.href);
            if(url.pathname!=='/imagery-date')return originalFetch(input,options);
            return new Promise(resolve=>calls.push({url,signal:options.signal,resolve}));
        };
        const wait=async(test)=>{for(let i=0;i<200;i++){if(test())return;await new Promise(r=>setTimeout(r,150));}throw Error('Imagery condition timed out');};
        const choose=id=>{el('base').value=id;el('base').dispatchEvent(new Event('change',{bubbles:true}));};
        const assertCentre=call=>{
            for(const id of ['lat','lon'])assert(+call.url.searchParams.get(id)===+el(id).value,'Stale acquisition location '+id);
        };
        choose('aerial');
        await wait(()=>calls.length===1);
        assertCentre(calls[0]);
        el('lat').value='54.69';
        el('lat').dispatchEvent(new Event('change',{bubbles:true}));
        await wait(()=>calls.length===2);
        assert(calls[0].signal.aborted,'Obsolete metadata was not cancelled');
        assertCentre(calls[1]);
        calls[0].resolve(Response.json({date:'2000-01-01',imagery_type:'ORT10LT'}));
        calls[1].resolve(Response.json({date:null}));
        await wait(()=>el('imagery-date').textContent.includes('unavailable'));
        el('pluscode').value='55.265, 25.775';
        el('searchplus').click();
        await ready();
        await wait(()=>calls.length===3);
        assertCentre(calls[2]);
        el('zoomin').click();
        await ready();
        await new Promise(r=>setTimeout(r,400));
        assert(calls.length===3,'Zoom repeated centre lookup');
        const target=el('viewport');
        target.setPointerCapture=()=>{};
        for(const [name,x] of [['pointerdown',200],['pointermove',226],['pointerup',226]])
            target.dispatchEvent(new PointerEvent(name,{clientX:x,clientY:100}));
        await ready();
        await wait(()=>calls.length===4);
        assertCentre(calls[3]);
        calls[3].resolve(Response.json({date:'2025-06-15',imagery_type:'ORT10LT'}));
        await wait(()=>el('imagery-date').textContent.includes('Provider-reported ORT10LT'));
        el('style').value='aerial';
        el('settings').requestSubmit();
        await ready();
        const canvas=el('preview');
        assert(!canvas.hidden,'Aerial preview did not render');
        canvas.setPointerCapture=()=>{};
        for(const [name,x] of [['pointerdown',200],['pointermove',226],['pointerup',226]])
            canvas.dispatchEvent(new PointerEvent(name,{clientX:x,clientY:100}));
        await ready();
        await wait(()=>calls.length===5);
        assertCentre(calls[4]);
        updateShareUrl();
        const share=el('share-url').value;
        window.prompt=()=> 'Imagery test';
        el('savepreset').click();
        choose('osm');
        await task(()=>workspace());
        await new Promise(r=>setTimeout(r,400));
        assert(el('imagery-date').hidden&&calls.length===5,'Non-aerial source requested metadata');
        el('preset').dispatchEvent(new Event('change'));
        await ready();
        await wait(()=>calls.length===6);
        assertCentre(calls[5]);
        choose('osm');
        history.replaceState(null,'',share);
        restoreSharedSettings();
        await task(()=>workspace());
        await wait(()=>calls.length===7);
        assertCentre(calls[6]);
        history.replaceState(null,'',location.pathname);
        assert(calls[5].signal.aborted,'Switching source did not cancel acquisition request');
        window.fetch=originalFetch;
        return 'PASS imagery on source selection, manual coordinates, coordinate search, both drags, presets and share restoration; deduplicated zoom, cancellation, unavailable data and nonblocking navigation';
    }
    el('base').value='osm';
    el('base').dispatchEvent(new Event('change',{bubbles:true}));
    el('style').value='street';
    el('settings').requestSubmit();
    await ready();
    assert(!el('preview').hidden && pixels(el('preview'))>30,'Missing print preview');
    if (${process.argv.includes('--geoportal')}) {
        for(const id of ['aerial','topo','detail']){
            const option=[...el('base').options].find(item=>item.value===id);
            assert(option && !option.disabled,id+' base is unavailable');
        }
        el('lat').value='55.265';
        el('lon').value='25.775';
        el('base').value='aerial';
        el('base').dispatchEvent(new Event('change'));
        el('style').value='hybrid';
        el('style').dispatchEvent(new Event('change',{bubbles:true}));
        el('settings').requestSubmit();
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
        for(const base of baseCatalog.filter(b=>b.available)){
            el('base').value=base.id;
            syncOverlayCompatibility();
            for(const control of document.querySelectorAll('#overlays input[type=checkbox]')){
                const expected=base.compatible_overlays.includes(control.value)&&control.dataset.available==='true';
                assert(control.disabled===!expected,base.id+' compatibility mismatch: '+control.value);
                assert(control.closest('label').hidden===!expected,'Overlay visibility mismatch');
                assert(el(control.value+'-opacity').disabled===!expected,'Opacity compatibility mismatch');
            }
        }
        el('base').value='grpk_local';
        syncOverlayCompatibility();
        el('style').value='custom';
        el('lat').value='55.265';
        el('lon').value='25.775';
        el('settings').requestSubmit();
        await ready();
        return 'PASS local GRPK preview and overlay compatibility across all available bases';
    }
    assert(el('viewport').contains(el('zoomin')) && el('viewport').contains(el('zoomout')),'Zoom controls outside map');
    assert(!el('nav-print-info').hidden && el('nav-print-info').textContent.includes(el('paper').value),'Missing print format');
    assert(!el('nav-scale').hidden && parseFloat(el('nav-scale-line').style.width)>0,'Missing navigation distance scale');
    const before = viewLast.zoom;
    const scale=el('scale').value;
    el('zoomin').click();
    await ready();
    assert(viewLast.zoom!==before && el('scale').value===scale,'Navigation changed print scale');
    el('pluscode').value='35ULA8910661342';
    el('searchplus').click();
    await ready();
    assert(Math.abs(Number(el('lat').value)-54.6872)<.0001,'MGRS search mismatch');
    el('style').value='forest';
    el('style').dispatchEvent(new Event('change',{bubbles:true}));
    el('settings').requestSubmit();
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
        requests.push(new URL(path,location.href).pathname.split('/').slice(0,4).join('/'));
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
    assert(requests.includes('/navigation/layout') && !requests.includes('/map-render/start/preview'),'Panning regenerated the print preview');
    assert(el('preview').hidden,'The previous sheet is still shown after moving the print centre');
    const beforeWheel=viewLast.zoom;
    requests.length=0;
    target.focus();
    for(let i=0;i<3;i++)target.dispatchEvent(new WheelEvent('wheel',{deltaY:-90,cancelable:true}));
    for(let i=0;i<60&&!requests.includes('/navigation/layout');i++)await new Promise(resolve=>setTimeout(resolve,25));
    await ready();
    assert(requests.filter(path=>path==='/navigation/layout').length===1,'Wheel gesture did not coalesce into one viewport render');
    assert(viewLast.zoom!==beforeWheel && el('scale').value===scale,'Wheel zoom changed the print scale');
    const beforeKey=Number(el('lat').value);
    target.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowUp',cancelable:true}));
    await ready();
    assert(Number(el('lat').value)>beforeKey,'Keyboard navigation did not move north');
    el('settings').requestSubmit();
    await ready();
    assert(!el('preview').hidden,'Update preview did not restore the sheet');
    const sheet=el('preview');
    sheet.setPointerCapture=()=>{};
    const beforeSheetDrag=Number(el('lon').value);
    for(const [name,x] of [['pointerdown',200],['pointermove',226]])
        sheet.dispatchEvent(new PointerEvent(name,{clientX:x,clientY:100}));
    assert(!el('previewdrag').hidden && start.dx>0 && start.dx<=printContext.width*(printMargin-1)/2,'Print margin did not support bounded live dragging');
    sheet.dispatchEvent(new PointerEvent('pointerup',{clientX:226,clientY:100}));
    await ready();
    assert(Number(el('lon').value)<beforeSheetDrag && viewLast.p.lon===Number(el('lon').value) && previewIsCurrent(),'Print drag did not update both maps');
    const captured=payload();
    updateShareUrl();
    const previousUrl=location.href;
    history.replaceState(null,'',el('share-url').value);
    el('paper').value=captured.paper==='A4'?'A3':'A4';
    el('contours-opacity').value='13';
    restoreSharedSettings();
    history.replaceState(null,'',previousUrl);
    assert(JSON.stringify(payload())===JSON.stringify(captured),'Shared settings did not restore print configuration');
    window.fetch=originalFetch;
    el('preparefiles').click();
    await filesReady();
    assert(!el('download').hidden,'Browser did not expose a PDF download');
    const pdf=await (await fetch(el('download').href)).arrayBuffer();
    assert(new TextDecoder().decode(pdf.slice(0,5))==='%PDF-','Download body is not a PDF');
    return 'PASS OSM default, preview, navigation zoom, MGRS search, forest preset, saved opacity, upper map drag, batched wheel zoom, keyboard pan, bounded print drag and synchronisation, shared settings, PDF download';
})()`});
if(check.exceptionDetails || errors.length) {
    console.error(check.exceptionDetails?.exception?.description || errors);
    ws.close();
    process.exitCode = 1;
} else {
    console.log(check.result.value);
    const screenshot=await command('Page.captureScreenshot',{format:'png'});
    const screenshotPath=allSources?'validation/browser-source-checks.png':restricted?'validation/browser-restricted.png':process.argv.includes('--geoportal')?'validation/geoportal/browser.png':
        process.argv.includes('--grpk')?'validation/browser-grpk.png':'validation/browser.png';
    (await import('node:fs')).writeFileSync(screenshotPath,Buffer.from(screenshot.data,'base64'));
    ws.close();
}

if (proxy) {
    if(!allSources && (blockedPrint.start<2 || !blockedPrint.poll || blockedPrint.slices!==0)){
        console.error('Print readiness test did not retry blocked start and poll requests or attempted chunk transfers',blockedPrint);
        process.exitCode=1;
    }
    const paths = requestsThroughProxy.filter(request=>request.method==='GET').map(request=>request.path);
    const expected=allSources?['viewport']:['preview','exports'];
    for(const kind of expected){
        if(!paths.some(path=>path.startsWith('/map-render/start/'+kind+'/'))){
            console.error('Missing render request for',kind);
            process.exitCode=1;
        }
    }
    if(!allSources && !paths.some(path=>path.startsWith('/print-view/')))process.exitCode=1;
    proxy.close();
}
