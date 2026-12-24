const $=s=>document.querySelector(s);
const make=(tag,cls,text)=>{
 const n=document.createElement(tag); n.className=cls;
 if(text!=null)n.textContent=text; return n;
};
function button(cls,text,onClick){
 const n=make('button',cls,text);n.type='button';n.onclick=onClick;return n;
}
function near(el,fn,margin='0px'){
 if(!window.IntersectionObserver){fn();return}
 const io=new IntersectionObserver(items=>{if(items.some(i=>i.isIntersecting)){io.disconnect();fn()}},{rootMargin:margin});io.observe(el);
}
function artwork(){
 const seal=$('.seal img');
 const still=seal.src, sources=seal.srcset;
 matchMedia('(prefers-reduced-motion: reduce)').addEventListener('change',e=>{if(e.matches){seal.srcset=sources;seal.src=still}});
 near(seal,()=>{
   if(!matchMedia('(prefers-reduced-motion: reduce)').matches&&!navigator.connection?.saveData){seal.removeAttribute('srcset');seal.src=innerWidth<=760?'turn-small.webp':'turn.webp'}
 });
 const modal=make('dialog','plate');
 modal.setAttribute('aria-label','Hospital cutaway');
 const close=button('dismiss','Close ×',()=>modal.close());
 const model=make('img','');
 model.alt=$('.model-plate img').alt;
 const note=make('p','', 'Simulated hospital · Blender cutaway from the official visual meshes. Doors, trolley and ceiling omitted.');
 modal.append(close,model,note);document.body.append(modal);
 $('.model-plate button').disabled=false;
 $('.model-plate button').onclick=()=>{model.src='cutaway.webp';modal.showModal()};
 modal.onclick=e=>{if(e.target===modal)modal.close()};
}
function architecture(){
 const paths=[
 ['Mission orders',['RViz panel','demo'],'ExecuteTask',['robot']],
 ['Devices',['robot'],'Commands ⇄ states',['Hospital Controller']],
 ['Dialogue',['robot'],'/say ⇄ /hear',['actors']],
 ['Rule checks',['robot','Hospital Controller'],'Pose, intent & states',['referee']],
 ['Logging',['robot'],'Pose',['Activity logger']],
 ['Gazebo sync',['Hospital Controller','robot'],'Door states & trolley pose',['gz_sync']],
 ['Task events',['demo','actors'],'X-ray, cleaning & tasks',['Hospital Controller']]
 ];
 const panel=$('#trace'), list=make('div','channels'), display=make('div','signal');
 const texts=Array.from(document.querySelectorAll('.conn li'));
 const links=new Map([...document.querySelectorAll('.nodes tbody tr')].map(tr=>[tr.querySelector('th').textContent,tr.querySelector('a').href]));
 const group=names=>{
   const g=make('div','endpoints');
   for(const name of names){
     const n=make(links.has(name)?'a':'span','endpoint',name);
     if(links.has(name)){n.href=links.get(name);n.title='View '+name+' source';}
     g.append(n);
   }
   return g;
 };
 function choose(i){
   const [label,from,message,to]=paths[i];
   [...list.children].forEach((n,j)=>n.setAttribute('aria-pressed',j===i));
   const flow=make('div','flow'),wire=make('div','wire',message);
   if(message.includes('⇄')){wire.classList.add('both');wire.append(make('span',''));}
   flow.append(group(from),wire,group(to));
   const body=texts[i].cloneNode(true),copy=make('p','explain');
   copy.append(...body.childNodes);
   display.replaceChildren(make('div','kicker','ROS 2   /   0'+(i+1)+'   /   '+label),flow,copy);
   if(i===3)display.append(make('strong','observer','Read only · The referee never commands the robot.'));
 }
 paths.forEach(([label],i)=>list.append(button('channel','0'+(i+1)+'   '+label,()=>choose(i))));
 display.setAttribute('aria-live','polite');
 panel.append(list,display);choose(0);
 const extra=make('details','overview'),title=make('summary','','Full architecture, connections and source files');
 const grid=$('.sys-grid');grid.before(extra);extra.append(title,grid);
}
function compare(load,openResult,radios,status){
 const chart=$('.chart'), panel=$('#compare'), rows=[...chart.querySelectorAll('.crow')];
 const box=make('div','detail'),select=make('select','choose-order');
 const summary=make('div','sr');summary.setAttribute('role','status');
 const label=make('label','detail-head','Inspect a milestone');
 const filters=make('div','filters'),events=make('div','event-list');
 label.append(select);box.append(label,summary,filters,events);
 const modes=make('div','modes');
 let request=0;
 async function inspect(i,filter='all'){
   select.selectedIndex=i;
   const ticket=++request;
   events.setAttribute('aria-busy','true');
   filters.replaceChildren();events.textContent='Loading milestones…';
   rows.forEach((r,j)=>r.querySelector('.inspect').setAttribute('aria-pressed',j===i));
   const order=radios[i].value;
   try{
     const d=await load(order);if(ticket!==request)return;
     const entries=d.m.filter(m=>filter==='all'||m[1]===filter);
     filters.replaceChildren();
     for (const [k,v] of Object.entries({all:'All',...status})){
       const count=k==='all'?d.m.length:d.m.filter(m=>m[1]===k).length;
       if(!count)continue;
       const b=button('filter',v+' · '+count,()=>{inspect(i,k).then(()=>filters.querySelector('[aria-pressed=true]')?.focus({preventScroll:true}))});
       b.setAttribute('aria-pressed',k===filter);filters.append(b);
     }
     events.replaceChildren();
     entries.forEach(m=>{
       const b=button('event',null,()=>openResult(order,m[3]));
       b.append(make('time','',m[3].toFixed(1)+' s'),make('span','state '+m[1],status[m[1]]),make('span','reason',m[6]||m[0]),make('span','arrow','↗'));
       b.lastElementChild.setAttribute('aria-hidden','true');
       b.append(make('span','sr','Open in Explorer'));
       events.append(b);
     });
     events.scrollTop=0;
     summary.textContent=entries.length+' milestones for '+select.selectedOptions[0].text;
   }catch{
     if(ticket!==request)return;
     summary.textContent='Recording unavailable.';
     events.replaceChildren(button('filter','Retry loading milestones',()=>{select.focus({preventScroll:true});inspect(i,filter)}));
   }finally{if(ticket===request)events.removeAttribute('aria-busy')}
 }
 rows.forEach((r,i)=>{
   const title=r.querySelector('.ctitle').textContent;
   select.append(new Option(title,i));
   const b=button('inspect','Inspect ↘',()=>{inspect(i);label.scrollIntoView({block:'center'});select.focus({preventScroll:true})});
   b.setAttribute('aria-label','Inspect '+title);
   r.append(b);
 });
 select.onchange=()=>inspect(select.selectedIndex);
 const captions=['Milestones per order, Gazebo backend. One square per milestone.','Recorded duration in seconds, relative to the longest run.','Distance driven in metres, relative to the longest route.'];
 const data=rows.map(r=>r.querySelector('.cmeta').textContent.match(/[\d.]+/g).map(Number));
 function mode(i){
   [...modes.children].forEach((b,j)=>b.setAttribute('aria-pressed',j===i));
   $('#chart-t').textContent=captions[i];
   rows.forEach((r,j)=>{
     r.querySelector('.units').hidden=!!i;
     r.querySelector('.metric')?.remove();
     if(!i)return;
     const value=data[j][i-1],max=Math.max(...data.map(row=>row[i-1]));
     const cell=make('div','metric'),meter=make('meter','');
     meter.max=max;meter.value=value;meter.setAttribute('aria-label',r.querySelector('.ctitle').textContent+' · '+captions[i]);
     cell.append(meter,make('span','',value.toFixed(1)+(i===1?' s':' m')));
     r.querySelector('.units').after(cell);
   });
 }
 ['Milestones','Duration','Distance'].forEach((t,i)=>modes.append(button('mode',t,()=>mode(i))));
 panel.append(modes);chart.after(box);mode(0);
 near(panel,()=>{if(!request)inspect(radios.findIndex(r=>r.checked))},'300px');
 const figs=$('.figs-wrap');
 if(!figs.classList.contains('big')){$('.res-top').before(figs);figs.append($('.assessed'))}
}
export function init(load,openResult,radios,status){
 artwork();architecture();compare(load,openResult,radios,status);
}
