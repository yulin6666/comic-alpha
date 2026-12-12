import test from 'node:test';
import assert from 'node:assert/strict';
import {BranchReader} from '../static/branch-reader.mjs';

const book={interaction:{version:1,startPageId:'a',pageIds:['a','b','c'],nodes:{
  a:{ending:false,choices:[{id:'A',text:'第一条路',targetPageId:'b'},{id:'B',text:'第二条路',targetPageId:'c'}]},
  b:{ending:true,choices:[]},c:{ending:true,choices:[]}}}};
test('reader follows the chosen edge and back restores the actual reading path',()=>{
  const r=new BranchReader(book);
  assert.equal(r.choose(1),2);assert.equal(r.node.ending,true);
  assert.throws(()=>r.choose(0),/unavailable/);
  assert.equal(r.back(),0);assert.equal(r.choose(0),1);
  assert.equal(r.restart(),0);assert.equal(r.history.length,0);
});
test('non-first entry pages work and legacy linear storyboards stay supported',()=>{
  const modified=structuredClone(book);modified.interaction.startPageId='c';
  assert.equal(new BranchReader(modified).index,2);
  const legacy=new BranchReader({pages:[{},{}]});assert.equal(legacy.enabled,false);assert.equal(legacy.index,0);
});
test('three choices and ending replay retain the intended path without reading another ending',()=>{
  const extended=structuredClone(book);const g=extended.interaction;
  g.version=2;g.pageIds.push('d');g.nodes.d={ending:true,choices:[],replay:[{id:'R1',text:'重选结局',targetPageId:'a'}]};
  g.nodes.a.choices.push({id:'C',text:'第三个结局',targetPageId:'d'});
  const reader=new BranchReader(extended);
  assert.equal(reader.choose(2),3);assert.equal(reader.node.ending,true);
  assert.equal(reader.replay(0),0);assert.equal(reader.history.length,0);
  assert.equal(reader.choose(1),2);
});
test('dynamic ending replay returns to the actually visited variant',()=>{
  const source={interaction:{version:2,startPageId:'P01',pageIds:['P01','P02-A','P02-B','P03-A'],nodes:{
    P01:{ending:false,choices:[{id:'A',text:'A','targetPageId':'P02-A'},{id:'B',text:'B','targetPageId':'P02-B'}]},
    'P02-A':{ending:false,choices:[{id:'A',text:'继续','targetPageId':'P03-A'}]},
    'P02-B':{ending:false,choices:[{id:'A',text:'继续','targetPageId':'P03-A'}]},
    'P03-A':{ending:true,choices:[],replay:[{id:'R1',text:'换个结局',action:'previous'}]}
  }}};
  const reader=new BranchReader(source);
  assert.equal(reader.choose(1),2);assert.equal(reader.choose(0),3);
  assert.equal(reader.replay(0),2);assert.deepEqual(reader.history,[0]);
});
