'use strict';
const $=id=>document.getElementById(id);let busy=false,last=null,start=null,baseCatalog=[],operationController=null;
function baseHasContours() {
    const source = $('base').value;
    if (source === 'legacy') return $('mode').value === 'topo';
    return baseCatalog.some(base => base.id === source && base.includes_contours);
}
const payload=()=>({lat:Number($('lat').value),lon:Number($('lon').value),paper:$('paper').value,landscape:$('orientation').value==='landscape',scale:Number($('scale').value),mode:$('mode').value,grid:$('grid').checked,contours:!baseHasContours()&&$('contours').checked,interval:Number($('interval').value),...(!$('base').value||$('base').value==='legacy'?{}:{base:$('base').value,overlays:Object.fromEntries([...document.querySelectorAll('#overlays input[type=checkbox]:checked')].filter(e=>!e.disabled&&(e.value!=='contours'||!baseHasContours())).map(e=>[e.value,Number($(e.value+'-opacity').value)/100]))})});
