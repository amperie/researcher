// Run against a populated local navigator with Node 22 and Edge or Chromium.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {mkdtemp,readFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {setTimeout as delay} from 'node:timers/promises';
const url=process.argv[2]||'http://127.0.0.1:8091';
const dir=await mkdtemp(join(tmpdir(),'research-nav-'));
const proc=spawn(process.env.CHROME_BIN||'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
 ['--headless','--disable-gpu','--no-first-run','--remote-debugging-port=0','--user-data-dir='+dir,url],{windowsHide:true,stdio:'ignore'});
let socket;
try {
 let port;
 for(let i=0;i<120&&!port;i++){await delay(250);try{port=(await readFile(join(dir,'DevToolsActivePort'),'utf8')).split(/\s/)[0]}catch{}}
 assert.ok(port,'Browser started');
 const targets=await (await fetch('http://127.0.0.1:'+port+'/json/list')).json();
 const page=targets.find(p=>p.url.startsWith(url));assert.ok(page,'Navigator tab opened');
 socket=new WebSocket(page.webSocketDebuggerUrl);await new Promise(resolve=>socket.onopen=resolve);
 const pending=new Map();let id=0;
 socket.onmessage=({data})=>{const m=JSON.parse(data);if(pending.has(m.id)){pending.get(m.id)(m);pending.delete(m.id)}};
 const call=(method,params)=>new Promise(resolve=>{pending.set(++id,resolve);socket.send(JSON.stringify({id,method,params}))});
 async function evaluate(expression){const m=await call('Runtime.evaluate',{expression,returnByValue:true});assert.ok(!m.result.exceptionDetails,expression);return m.result.result.value}
 async function until(expr){for(let i=0;i<120;i++){if(await evaluate(expr))return;await delay(250)}assert.fail(expr)}
 async function enter(){
   const key={key:'Enter',code:'Enter',windowsVirtualKeyCode:13,nativeVirtualKeyCode:13}
   await call('Input.dispatchKeyEvent',{type:'rawKeyDown',...key})
   await call('Input.dispatchKeyEvent',{type:'char',text:'\r',unmodifiedText:'\r',...key})
   await call('Input.dispatchKeyEvent',{type:'keyUp',...key})
 }


 await until("document.querySelector('[data-id=journal-example]')")
 await evaluate("document.querySelector('#treeMode').click();document.querySelector('[data-id=journal-example]').click()")
 await until("document.querySelector('#heading .objectIcon')&&document.querySelector('#series')")
 assert.ok(await evaluate("new Set(['Campaign','Execution','Trial','Study','Plan','Archive','Record'].map(objectIcon)).size===7"))
 assert.ok(await evaluate("document.querySelector('[data-id=journal-example] .kind svg use').getAttribute('href')==='/static/run-icons.svg#Campaign'"))
 await evaluate("document.querySelector('[data-id=journal-example-trial-1]').click()")
 await until("document.querySelector('#stepHeader h2 svg use')?.getAttribute('href')==='/static/run-icons.svg#Trial'")
 assert.ok(await evaluate("index===0&&loop===0"))
 await evaluate("document.querySelector('#allMode').click()")
 assert.ok(await evaluate("!document.querySelector('#list details')&&document.querySelectorAll('#list .run').length>=4"))
 await until("document.querySelector('#series')")
 await evaluate("document.querySelector('#points button').focus()")
 await enter()
 assert.ok(await evaluate("document.activeElement.closest('#points')"),'Trend point retains keyboard focus')
 const before=await evaluate("index")
 await evaluate("($('next').disabled?$('prev'):$('next')).focus()")
 await enter()
 await until("index!=="+before)
 assert.ok(await evaluate("['prev','next'].includes(document.activeElement.id)&&!document.activeElement.disabled"),'Timeline retains focus')
 await evaluate("document.querySelector('#points button').click()")
 await until("document.querySelector('[data-file]')")
 await evaluate("document.querySelector('[data-file]').click()")
 await until("document.querySelector('#saveFile')")
 await evaluate("document.querySelector('#preview').close()")
 for(const v of ['state','changes','files']){
   await evaluate("document.querySelector('[data-view="+v+"]').click()")
   assert.ok(await evaluate("document.querySelector('#detail').textContent.length>0"))
 }
 await call('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true})
 await evaluate("$('browse').click()")
 assert.ok(await evaluate("document.activeElement===$('filter')&&$('backToRun').offsetHeight>0"))
 await evaluate("$('filter').value='no-match-zzzz';$('filter').dispatchEvent(new Event('input',{bubbles:true}));$('reset').click()")
 assert.ok(await evaluate("$('count').textContent==rows.length"))
 await evaluate("$('backToRun').click()")
 assert.ok(await evaluate("document.activeElement===$('browse')&&!document.body.classList.contains('browsing')"))
 assert.ok(await evaluate("document.documentElement.scrollWidth<=innerWidth"))
 await evaluate("$('tools').click()")
 await until("$('system').open")
 await evaluate("window.originalFetch=window.fetch;window.fetch=async()=>new Response('{}',{status:503});$('scanOrphans').click()")
 await until("$('orphanSummary').textContent.includes('failed')")
 assert.ok(await evaluate("$('deleteOrphans').disabled"))
 await evaluate("window.fetch=async()=>new Response(JSON.stringify({errors:['Unavailable authoritative source'],profiles:[{complete:false}],totals:{orphan_artifact_storage_objects:1}}),{status:200});$('scanOrphans').click()")
 await until("$('orphanSummary').textContent.includes('Scan incomplete')")
 assert.ok(await evaluate("$('deleteOrphans').disabled"))
 await evaluate("window.fetch=window.originalFetch;$('system').close()")
 console.log('Explorer smoke passed')
}finally{if(socket)socket.close();proc.kill()}
