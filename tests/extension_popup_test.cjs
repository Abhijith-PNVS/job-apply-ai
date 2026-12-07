// Exercise the popup approval boundary without browser profiles or live job sites.
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');
const {webcrypto} = require('node:crypto');

function harness() {
  const elements = new Map();
  const element = () => ({children: [], addEventListener(type, fn) { this[type] = fn; }, append(...nodes) { this.children.push(...nodes); }, replaceChildren(){this.children=[];}});
  const document = {getElementById(id){if (!elements.has(id)) elements.set(id, element()); return elements.get(id);}, createElement:element, createTextNode:text=>text};
  const id = document.getElementById.bind(document);
  const state = {job:null, jd:'This synthetic job is long enough to import for a realistic test.', resultId:'one', fills:[], active:{id:5,url:'https://example.test/jobs/1'}};
  const chrome = {storage:{session:{get:async()=>({job:state.job}), set:async({job})=>{state.job=job;},remove:async()=>{state.job=null;}}},
    tabs:{query:async opts=>opts.active?[state.active]:[{id:3,url:'http://127.0.0.1:8765/'}],update:async()=>{}},
    scripting:{executeScript:async ({func,args,target})=>{
      let result;
      switch(func.name){
      case 'scanPosting': result={title:'Engineer',url:state.active.url,description:state.jd};break;
      case 'importPosting': result=true;break;
      case 'collectResume': result={resultId:'one',jdHash:state.job.jdHash,base64:'ZmlsZQ==',name:'Candidate_Engineer_2026-12-03.pdf',sha256:'test',text:'Candidate\ntest@example.test'};break;
      case 'studioResultId': result=state.resultId;break;
      case 'applicationForm': if(args[0]==='inspect'){result={url:state.active.url,nonce:'nonce',fields:[{id:'f1',kind:'resume',label:'Resume'}]};}else{state.fills.push({target,payload:args[1]});result={filled:1};}break;
      default: throw Error('Unexpected script');
      }
      return [{result,documentId:'doc-'+target.tabId}];
    }}};
  const context={document,chrome,crypto:webcrypto,TextEncoder,console};
  for(const name of ['scanPosting','importPosting','collectResume','studioResultId','applicationForm']) context[name]={[name](){}}[name];
  vm.runInNewContext(readFileSync(join(__dirname,'../extension/popup.js'),'utf8'),context);
  async function prepare(){await id('scan').click();await id('send').click();assert.ok(state.job);state.active={id:7,url:'https://example.test/apply/1'};await id('inspect').click();assert.equal(id('preview').hidden,false);}
  return {id,state,prepare};
}
test('only explicitly checked generated PDF reaches inspected document, once',async()=>{
 const {id,state,prepare}=harness();await prepare();await id('approve').click();assert.equal(state.fills.length,0);
 id('attach').checked=true;await id('approve').click();await id('approve').click();assert.equal(state.fills.length,1);
 assert.equal(state.fills[0].target.documentIds[0],'doc-7');assert.equal(state.fills[0].payload.file.name,'Candidate_Engineer_2026-12-03.pdf');
});
test('regeneration between preview and approval prevents fill',async()=>{
 const {id,state,prepare}=harness();await prepare();id('attach').checked=true;state.resultId='two';await id('approve').click();assert.equal(state.fills.length,0);assert.match(id('status').textContent,/resume changed/i);
});
