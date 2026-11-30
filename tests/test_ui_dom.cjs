// Browserless fallback; use against a freshly started demo-mode server.
const assert = require('node:assert/strict');
const vm = require('node:vm');
const origin = (process.env.KAPPY_TEST_ORIGIN || 'http://127.0.0.1:8765').replace(/\/$/, '');
const downloads = [];
const blobs = new Map();
let serial = 0;
class TestURL extends URL {
  static createObjectURL(blob) { const id = 'blob:test/' + serial++; blobs.set(id, blob); return id; }
  static revokeObjectURL(id) { blobs.delete(id); }
}
let focused = null;
class El {
  constructor(tagName) { this.tagName=tagName;this.children=[];this.events={};this.attributes={};this.dataset={};this.hidden=false;this.disabled=false;this.value='';this.local='';this.className=''; }
  set textContent(v) {this.local=String(v); this.children=[];}
  get textContent() {return [this.local,...this.children.map(e=>e.textContent)].join(' ');}
  setAttribute(k,v) {this.attributes[k]=v;}
  append(...children) {for(const e of children){this.children.push(e);e.parent=this;}}
  replaceChildren(...children) {this.children=[];this.append(...children);}
  replaceWith(node) {const siblings=this.parent.children; siblings[siblings.indexOf(this)] = node; node.parent=this.parent;}
  remove() {if(this.parent)this.parent.children=this.parent.children.filter(n=>n!==this);}
  addEventListener(type, cb) {this.events[type]=cb;}
  focus() {focused=this;}
  click() {if(this.download) downloads.push({name:this.download,blob:blobs.get(this.href)});else this.events.click?.();}
  querySelectorAll(selector) {
    const [tag, cls] = selector.split('.');
    const isMatch = child => (!tag || child.tagName===tag) && (!cls || child.className.split(/\s+/).includes(cls));
    return this.children.flatMap(child=>[...(isMatch(child)?[child]:[]),...child.querySelectorAll(selector)]);
  }
  querySelector(s) {return this.querySelectorAll(s)[0] || null;}
}
async function eventually(test) {
  for(let count=0;count<100;count++){
    if(test())return;
    await new Promise(r=>setTimeout(r,20));
  }
  throw new Error('wait timeout');
}
(async()=>{
  const html = await (await fetch(origin + '/')).text();
  assert.match(html, /Merchant Scout/);
  const nodes=Object.fromEntries([...html.matchAll(/<([a-z\-]+)[^>]*\bid="([^"]+)"/g)].map(m=>[m[2],new El(m[1])]));
  const servedCss=await (await fetch(origin+'/styles.css')).text();
  assert.match(servedCss, /prefers-reduced-motion/);
  const js=await (await fetch(origin+'/app.js')).text();
  const ctx = {document:{getElementById:k=>nodes[k],createElement:t=>new El(t),body:new El('body')},window:{location:{origin},matchMedia:()=>({matches:false})},fetch:(path,...rest)=>fetch(origin+path,...rest),URL:TestURL,Blob,AbortSignal,Date,setTimeout,console};
  vm.runInNewContext(js,ctx);
  await eventually(()=>nodes['mode-text'].textContent.includes('Demo'));
  nodes['sample-button'].click();
  assert.equal(nodes.inputs.value.split('\n').length,3);
  nodes['research-form'].events.submit({preventDefault(){}});
  await eventually(()=>nodes['run-status'].textContent.includes('2 of 3'));
  assert.equal(nodes['results-list'].children.length,3);
  const choices = nodes['results-list'].querySelectorAll('button.candidate-button');
  assert.equal(choices.length,2);
  choices.find(c=>c.textContent.includes('BKK1')).click();
  await eventually(()=>nodes['run-status'].textContent.includes('3 of 3'));
  assert.match(nodes['results-list'].children[1].textContent, /St 360/);
  assert.equal(focused.tagName,'h3');
  assert.match(nodes['results-list'].children[0].textContent, /855 61 475 249/);
  assert.match(nodes['results-list'].children[0].textContent, /Photo source/);
  nodes['export-json'].click();
  nodes['export-csv'].click();
  assert.equal(downloads.length,2);
  assert.equal(JSON.parse(await downloads[0].blob.text()).results.length,3);
  assert.match(await downloads[1].blob.text(), /Research only/);
  nodes.inputs.value='UNMATCHABLE PLAUSIBLE UNKNOWN 1288';
  nodes['research-form'].events.submit({preventDefault(){}});
  await eventually(()=>nodes['results-list'].children[0].textContent.includes('Unverified'));
  assert.equal(nodes.exports.hidden,true);
  nodes.inputs.value=Array.from({length:11},(_,i)=>'Place '+i).join('\n');
  nodes['research-form'].events.submit({preventDefault(){}});
  assert.match(nodes['form-error'].textContent, /up to 10 venues/);
  assert.equal(vm.runInNewContext("url('javascript:alert(1)')", ctx),null);
  assert.equal(vm.runInNewContext("url('https://other.example/demo.png',true)", ctx),null);
  assert.equal(vm.runInNewContext("csv('=SUM(A1:A5)')", ctx),'"\'=SUM(A1:A5)"');
  console.log('Actual HTTP server + DOM harness: sample, map input, candidate selection, contacts, photos, JSON/CSV downloads, unknown venue, batch max, URL and CSV safety passed.');
})().catch(err=>{console.error(err);process.exitCode=1;});
