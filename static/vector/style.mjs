const layer=(id,type,sourceLayer,paint,extra={})=>({id,type,source:'pilot','source-layer':sourceLayer,paint,...extra});
const line=(id,src,color,width,extra)=>layer(id,'line',src,{'line-color':color,'line-width':width},extra);
const zoomWidth=(start,end)=>['interpolate',['linear'],['zoom'],9,start,16,end];
const main=['in',['get','fclass'],['literal',['motorway','trunk','primary','secondary','tertiary']]];
const tracks=['in',['get','fclass'],['literal',['track','track_grade1','track_grade2','track_grade3','track_grade4','track_grade5','path','footway','cycleway','bridleway']]];
export const style={version:8,sources:{pilot:{type:'vector',url:'pmtiles://'+new URL('/navigation/vector-archive/6224fce0242f.pmtiles',import.meta.url),
    attribution:'© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a> · ODbL'}},
    layers:[
        {id:'background',type:'background',paint:{'background-color':'#f3efe3'}},
        layer('land','fill','land',{'fill-color':['match',['get','fclass'],'forest','#a9ce9d','grass','#d0e7ba','residential','#e8e1da','industrial','#e0d8e6','farmland','#eee5c6','#e6ead1']}),
        layer('water','fill','water',{'fill-color':'#9bcad9'}),
        line('streams','streams','#83b6ca',zoomWidth(.45,2)),
        layer('buildings','fill','buildings',{'fill-color':'#c6b5aa','fill-outline-color':'#a9968a'},{minzoom:13}),
        line('rail','rail','#80766c',zoomWidth(.5,1.8),{minzoom:11}),
        line('minor-outline','roads','#bdae9a',zoomWidth(.3,5),{minzoom:12,filter:['all',['!',main],['!',tracks]]}),
        line('minor','roads','#fffdf7',zoomWidth(.15,3.8),{minzoom:12,filter:['all',['!',main],['!',tracks]]}),
        layer('tracks','line','roads',{'line-color':'#917653','line-width':zoomWidth(.4,1.7),'line-dasharray':[2,2]},{minzoom:11,filter:tracks}),
        line('main-outline','roads','#b48d62',zoomWidth(1,8),{filter:main}),
        line('main','roads','#f7d8a2',zoomWidth(.6,6),{filter:main}),
        layer('road-labels','symbol','roads',{'text-color':'#604d42','text-halo-color':'#fffdf7','text-halo-width':1},{minzoom:14,
            filter:['has','name'],layout:{'symbol-placement':'line','text-field':['get','name'],'text-font':['sans-serif'],'text-size':11}}),
        layer('places','symbol','places',{'text-color':'#302622','text-halo-color':'#fffdf7','text-halo-width':1.4},{
            filter:['has','name'],layout:{'text-field':['get','name'],'text-font':['sans-serif'],'text-size':13}}),
    ]};

