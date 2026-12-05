// Regression: slow network polls must not overlap or duplicate event history.
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const path=require('path'),root=path.resolve(__dirname,'..');
const nodes=new Map();let inFlight=0,maxInFlight=0;
function node(){return {style:{},textContent:'',replaceChildren(){},appendChild(){}};}
const context={AbortController,setTimeout,clearTimeout,setInterval(){},performance,console,document:{getElementById(id){if(!nodes.has(id))nodes.set(id,node());return nodes.get(id);},createElement:node},fetch:async url=>{
 inFlight++;maxInFlight=Math.max(maxInFlight,inFlight);await new Promise(r=>setTimeout(r,10));inFlight--;
 const event={id:1,type:'enter',session_id:1};
 return {ok:true,json:async()=>url==='/interaction'?{count:1,people:[],hands:[]}:{server_instance:'test',latest_event_id:1,events:[event,event]}};
}};
vm.createContext(context);vm.runInContext(fs.readFileSync(path.join(root,'logs/interaction/page-script.js'),'utf8'),context);
(async()=>{await Promise.all([context.updateInteraction('tros-body'),context.updateInteraction('tros-body')]);await context.updateInteraction('tros-body');assert.equal(maxInFlight,1);assert.equal(vm.runInContext('eventRows.length',context),1);assert.equal(vm.runInContext('interactionBusy',context),false);console.log('PASS: slow concurrent polls stay single-flight; duplicate event IDs appear once.');})().catch(e=>{console.error(e);process.exitCode=1;});
