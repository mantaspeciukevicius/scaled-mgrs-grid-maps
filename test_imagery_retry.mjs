import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import {runInNewContext} from 'node:vm';

const source=readFileSync(new URL('./static/location.js',import.meta.url),'utf8');
const code=source.slice(source.indexOf('let imageryDateTimer'));

function setup(...results) {
    const status={};
    const timers=new Map();
    const urls=[];
    const context={
        $:()=>status, URLSearchParams, AbortController, AbortSignal,
        clearTimeout:id=>timers.delete(id),
        setTimeout:fn=>{const id=Symbol();timers.set(id,fn);return id;},
        fetch:async url=>{
            urls.push(url);
            const next=results.shift();
            if(next instanceof Error)throw next;
            return Response.json(next);
        },
    };
    runInNewContext(code,context);
    return {status,urls,update:base=>context.updateImageryDate({base,lat:54.69,lon:25.28}),
        tick:async()=>{const [id,fn]=timers.entries().next().value;timers.delete(id);await fn();},timers};
}

for(const failure of [new Error('Timeout'),{status:'retryable'}]){
    test('retries the same centre after a timeout',async()=>{
        const t=setup(failure,{date:'2025-06-15',imagery_type:'aerial'});
        t.update('aerial');
        await t.tick();
        assert.match(t.status.textContent,/retrying/);
        await t.tick();
        assert.match(t.status.textContent,/2025-06-15/);
        assert.equal(t.urls.length,2);
        assert.equal(t.urls[0],t.urls[1]);
        assert.equal(t.timers.size,0);
    });
}

test('cancels the scheduled retry when leaving ORT10LT',async()=>{
    const t=setup({status:'retryable'});
    t.update('aerial');
    await t.tick();
    t.update('osm');
    assert.equal(t.timers.size,0);
    assert.equal(t.status.hidden,true);
    assert.equal(t.urls.length,1);
});

test('stops after one retry and skips retries for missing metadata',async()=>{
    const failed=setup({status:'retryable'},{status:'retryable'});
    failed.update('aerial');
    await failed.tick();
    await failed.tick();
    assert.match(failed.status.textContent,/unavailable/);
    assert.equal(failed.timers.size,0);
    const missing=setup({status:'unavailable'});
    missing.update('aerial');
    await missing.tick();
    assert.equal(missing.timers.size,0);
});
