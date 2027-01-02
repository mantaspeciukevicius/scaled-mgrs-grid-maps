import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

function client() {
    const elements = new Map(), delays = [];
    const $ = id => {
        if (!elements.has(id)) elements.set(id, {addEventListener() {}, hidden:true});
        return elements.get(id);
    };
    const context = vm.createContext({
        $, window: {addEventListener() {}}, AbortController, AbortSignal, URLSearchParams,
        crypto, Date: class extends Date {static now(){return 0}}, clearTimeout() {},
        setTimeout(callback, ms) {
            if (ms < 600000) {
                delays.push(ms);
                queueMicrotask(callback);
            }
        },
        busy:false, operationController:new AbortController(), exportController:undefined,
        exportJob:undefined, expiryTimer:undefined, selectedTown:null, payload:()=>({base:'osm',lat:54.6872,lon:25.2797}),
        fetch:async()=>new Response('image', {headers:{'Content-Type':'image/jpeg'}}),
        createImageBitmap:async()=>({}),
    });
    for (const script of ['render-client','print-controls']) {
        vm.runInContext(readFileSync(new URL('./static/'+script+'.js', import.meta.url),'utf8'),context);
    }
    return {context, delays, $};
}

for (const kind of ['preview','exports']) {
    test(kind+' adapts polling as the queue advances', async () => {
        const {context,delays,$} = client();
        const positions = [9,5,4,3,2,1,undefined];
        Object.assign(context, {
            startRender:async()=>Response.json({job:'test',download_token:'unit-download-token'}),
            request:async()=>Response.json(positions.length ?
                {state:'pending',queue_position:positions.shift()} : {state:'ready'}),
            previewIsCurrent:()=>true, clearExportLinks(){}, syncPreviewAction(){},
        });
        if (kind==='preview') {
            assert.equal((await context.renderMap(kind,context.payload())).job,'test');
        } else {
            await $('preparefiles').onclick();
            assert.equal($('download').hidden,false);
            assert.match($('download').href,/\?token=unit-download-token&name=map_/);
        }
        assert.deepEqual(delays,[3000,3000,3000,2250,1500,750,750]);
    });
}

test('polling respects the deadline and wakes on cancellation', async () => {
    const {context,delays} = client();
    await context.waitForPrintPoll({queue_position:4},undefined,100);
    assert.deepEqual(delays,[100]);
    const controller = new AbortController();
    let cleared=false;
    context.setTimeout=()=>42;
    context.clearTimeout=id=>{cleared=id===42};
    const waiting=context.waitForPrintPoll({queue_position:4},controller.signal,10000);
    controller.abort();
    await waiting;
    assert.ok(cleared);
});

test('a dropped start response preserves the same idempotency key', async()=>{
    const {context}=client();
    const keys=[];
    context.request=async (...args)=>{
        keys.push(args.at(-1)['Idempotency-Key']);
        if(keys.length===1) throw Object.assign(new Error('network'),{transient:true});
        return Response.json({job:'one'});
    };
    const response=await context.startRender('preview',{},'/preview','TOP50LKS');
    assert.equal((await response.json()).job,'one');
    assert.equal(keys.length,2);
    assert.equal(keys[0],keys[1]);
});

for (const kind of ['preview','exports']) {
    test(kind+' survives dropped polls without resubmitting', async () => {
        const {context,$}=client();
        let starts=0,polls=0;
        Object.assign(context,{
            startRender:async()=>{starts++;return Response.json({job:'same',download_token:'unit-download-token'});},
            request:async path=>{
                assert.match(path,/result\/same\/poll/);
                if(++polls<3)throw Object.assign(new Error('network'),{transient:true});
                return Response.json({state:'ready'});
            },
            previewIsCurrent:()=>true,clearExportLinks(){},syncPreviewAction(){},
        });
        if(kind==='exports'){
            await $('preparefiles').onclick();
            assert.equal($('download').hidden,false);
            assert.match($('download').href,/\?token=unit-download-token&name=map_/);
        } else {
            assert.equal((await context.renderMap(kind,context.payload())).job,'same');
        }
        assert.equal(starts,1);
        assert.equal(polls,3);
    });
}

 test('export names use selected town, actual coordinates and unique job', () => {
    const {context} = client();
    const p={lat:54.6872,lon:25.2797}, town={name:'Šiauliai / test',...p};
    assert.equal(context.exportFilename(p,'123456789abc',town),'map_Siauliai_test_54.687200_25.279700_123456789abc');
    assert.equal(context.exportFilename(p,'123456789abc',null),'map_54.687200_25.279700_123456789abc');
    assert.equal(context.exportFilename({...p,lat:54.7},'123456789abc',town),'map_54.700000_25.279700_123456789abc');
    assert.notEqual(context.exportFilename(p,'123456789abc',town),context.exportFilename(p,'123456789abd',town));
 });
