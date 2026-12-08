const assert = require('node:assert/strict');
const fs = require('node:fs');
const test = require('node:test');
const vm = require('node:vm');
test('expired live feed renders a newer snapshot and then resumes verified live',async()=>{
 let now=100000,id=0,sources=[],pending=new Map(),wanted=null,fetches=0;
 const ctx=new Proxy({createLinearGradient:()=>({addColorStop(){}}),createRadialGradient:()=>({addColorStop(){}})},{get:(a,k)=>a[k]??(()=>{})});
 const nodes=new Map();
 const byId=id=>{if(!nodes.has(id))nodes.set(id,{dataset:{},textContent:'',addEventListener(){},getContext:()=>ctx,width:950,height:700});return nodes.get(id)};
 const event=(seq,ticks,episode)=>({schema:'neurofly-live-state-v1',verified:true,backend:'malecns',relay_sequence:seq,state:{total_ticks:ticks,total_world_ticks:ticks,episode,last_action:'FORWARD',fly:{x:1,y:1,dir:'RIGHT'},brain:{backend:'malecns',telemetry:{brain_ms:50,total_spikes:2}},grid:['###################']}});
 const snapshot=(...x)=>({schema:'neurofly-malecns-site-state-v1',verified:true,backend:'malecns',source_receipt_sha256:'a'.repeat(64),final_state:event(...x).state});
 class SSE {constructor(){sources.push(this)}addEventListener(_,fn){this.recv=fn}close(){}state(e){this.recv({data:JSON.stringify(e)})}}
 vm.runInNewContext(fs.readFileSync('site/app.js','utf8'),{document:{getElementById:byId},Date:class extends Date{static now(){return now}},EventSource:SSE,AbortSignal,fetch:async()=>{fetches++;return {ok:true,json:async()=>wanted}},setTimeout:(fn,ms)=>{pending.set(++id,{fn,ms});return id},clearTimeout:i=>pending.delete(i),setInterval(){},Intl});
 const settle=()=>new Promise(setImmediate);
 const fire=ms=>{for(const [id,t] of [...pending])if(t.ms===ms){pending.delete(id);t.fn()}};
 await settle();
 sources[0].state(event(1,20,2));
 assert.equal(byId('connectionState').dataset.state,'live');
 now+=16000;wanted=snapshot(0,30,3);fire(15000);await settle();
 assert(fetches>=2);
 assert.match(byId('runStatus').textContent,/第 3 局/);
 assert.notEqual(byId('connectionState').dataset.state,'live');
 fire(250);sources.at(-1).state(event(2,25,2));
 assert.match(byId('runStatus').textContent,/第 3 局/);
 sources.at(-1).state(event(3,31,3));
 assert.equal(byId('connectionState').dataset.state,'live');
 now+=16000;wanted=snapshot(0,12,1);fire(15000);await settle();
 assert.doesNotMatch(byId('runStatus').textContent,/第 1 局/);
});
