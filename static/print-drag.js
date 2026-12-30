'use strict';
const printCanvas=$('preview');
const dragCanvas=$('previewdrag');
const printMargin=1.42;
let printContext=null;

function preparePrintDrag(sheet) {
    const [pageWidth,pageHeight]=sheet.paper_mm;
    const [mapWidth,mapHeight]=sheet.map_mm;
    const x=printCanvas.width*10/pageWidth;
    const y=printCanvas.height*10/pageHeight;
    const width=printCanvas.width*mapWidth/pageWidth;
    const height=printCanvas.height*mapHeight/pageHeight;
    const context={x,y,width,height,bounds:sheet.bounds,marginGrid:sheet.margin_grid,bitmap:null};
    printContext?.bitmap?.close();
    printContext=context;
    // Keep the PDF proof available while the surrounding map loads.
    setTimeout(async()=>{
        if(printContext!==context)return;
        try {
            const response=await request(`/print-margin/${sheet.job}`,undefined,'image/jpeg','/preview',undefined,undefined,undefined,null);
            const bitmap=await createImageBitmap(await response.blob());
            if(printContext===context)context.bitmap=bitmap;
            else bitmap.close();
        }catch(error){
            console.info('Surrounding print map unavailable',error.message);
        }
    },0);
}

function showPrintDrag(dx,dy) {
    const {x,y,width,height,bounds,bitmap}=printContext;
    dragCanvas.width=printCanvas.width;
    dragCanvas.height=printCanvas.height;
    const ink=dragCanvas.getContext('2d');
    ink.drawImage(printCanvas,0,0);
    ink.beginPath();
    ink.rect(x,y,width,height);
    ink.clip();
    ink.fillStyle='#e8ebe7';
    ink.fillRect(x,y,width,height);
    if(bitmap){
        const margin=(printMargin-1)/2;
        ink.drawImage(bitmap,x-width*margin+dx,y-height*margin+dy,width*printMargin,height*printMargin);
        if(last.grid && !printContext.marginGrid){
            const [west,south,east,north]=bounds;
            const px=width/(east-west),py=height/(north-south);
            ink.strokeStyle=['aerial','aerial2','hybrid'].includes(last.base||last.mode)?'#ffed8c':'#263f58';
            ink.beginPath();
            for(let e=Math.floor((west-dx/px)/1000)*1000;e<=east-dx/px;e+=1000){
                const line=x+(e-west)*px+dx;
                ink.moveTo(line,y);
                ink.lineTo(line,y+height);
            }
            for(let n=Math.floor((south+dy/py)/1000)*1000;n<=north+dy/py;n+=1000){
                const line=y+(north-n)*py+dy;
                ink.moveTo(x,line);
                ink.lineTo(x+width,line);
            }
            ink.stroke();
        }
    }else{
        ink.drawImage(printCanvas,x,y,width,height,x+dx,y+dy,width,height);
    }
    dragCanvas.hidden=false;
}

printCanvas.onpointerdown=e=>{
    if(busy||!previewIsCurrent()||!printContext||start)return;
    const box=printCanvas.getBoundingClientRect();
    start={id:e.pointerId,x:e.clientX,y:e.clientY,box,dx:0,dy:0};
    printCanvas.setPointerCapture(e.pointerId);
};
printCanvas.onpointermove=e=>{
    if(start?.id!==e.pointerId)return;
    const {width,height}=printContext;
    const limit=(printMargin-1)/2;
    const clamp=(distance,span)=>Math.max(-span*limit,Math.min(span*limit,distance));
    start.dx=clamp((e.clientX-start.x)*printCanvas.width/start.box.width,width);
    start.dy=clamp((e.clientY-start.y)*printCanvas.height/start.box.height,height);
    showPrintDrag(start.dx,start.dy);
};
printCanvas.onpointercancel=e=>{
    if(start?.id!==e.pointerId)return;
    start=null;
    dragCanvas.hidden=true;
};
printCanvas.onpointerup=e=>{
    if(start?.id!==e.pointerId)return;
    const east_fraction=-start.dx/printContext.width;
    const north_fraction=start.dy/printContext.height;
    start=null;
    if(busy||Math.abs(east_fraction)+Math.abs(north_fraction)<.005){
        dragCanvas.hidden=true;
        return;
    }
    const previous=last;
    task(async()=>{
        exportController?.abort();
        cancelRender(exportJob);
        clearExportLinks();
        $('preparefiles').hidden=true;
        $('directpreview').hidden=true;
        $('previewloading').textContent='Updating preview…';
        $('previewloading').hidden=false;
        $('stage').setAttribute('aria-busy','true');
        try {
            const location=await(await request(`/move/${newAttempt()}`,
                {...previous,east_fraction,north_fraction},'application/json','/move')).json();
            await preview({...previous,...location},'Updating preview…');
            $('lat').value=location.lat;
            $('lon').value=location.lon;
            showCentre(location.lat,location.lon);
            dragCanvas.hidden=true;
            await workspace(payload());
        }finally{
            $('stage').removeAttribute('aria-busy');
            $('previewloading').hidden=true;
            dragCanvas.hidden=true;
        }
    });
};
