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
        $, window: {addEventListener() {}}, AbortController, AbortSignal,
        crypto, Date: class extends Date {static now(){return 0}}, clearTimeout() {},
        setTimeout(callback, ms) {
            if (ms < 600000) {
                delays.push(ms);
                queueMicrotask(callback);
            }
        },
        busy:false, operationController:new AbortController(), exportController:undefined,
        exportJob:undefined, expiryTimer:undefined, payload:()=>({base:'osm'}),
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
            startRender:async()=>Response.json({job:'test'}),
            request:async()=>Response.json(positions.length ?
                {state:'pending',queue_position:positions.shift()} : {state:'ready'}),
            previewIsCurrent:()=>true, clearExportLinks(){}, syncPreviewAction(){},
        });
        if (kind==='preview') {
            assert.equal((await context.renderMap(kind,context.payload())).job,'test');
        } else {
            await $('preparefiles').onclick();
            assert.equal($('download').hidden,false);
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
