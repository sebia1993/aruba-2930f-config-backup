const {test} = require('node:test');
const assert = require('node:assert/strict');
const {network} = require('../static/topology-insights.js');
const edge = (a,b,state='both',link='Up') => ({id:a+'-'+b, a:{node:a,link}, b:{node:b}, state});
const nodes = ['A','B','C','D','E','F','AP','PC'].map(id=>({id,kind:id==='AP'?'ap':id==='PC'?'endpoint':'switch'}));
const graph = {nodes,edges:[edge('A','B'),edge('A','C'),edge('B','D'),edge('C','D'),edge('B','AP','one'),edge('C','PC','one'),edge('B','E','conflict'),edge('B','F','both','Down'),edge('F','PC','one')]};
test('reachable path, ambiguity, no traversal through endpoints, contradictions or down links',()=>{
  const view = network(graph);
  assert.deepEqual(view.path('A','AP').map(e=>e.id),['A-B','B-AP']);
  for (const target of ['F','E','A','missing']) assert.deepEqual(view.path('A',target),[]);
  assert.deepEqual(view.path('A','D').map(e=>e.id),['A-B','B-D']);
});
test('removing a switch only counts newly unreachable devices and retains alternative paths',()=>{
  const view=network(graph);
  assert.deepEqual(view.impact('A','B').lost,['AP']);
  assert.deepEqual(view.impact('A','C').lost,['PC']);
  assert.equal(view.impact('A','F'),null);
  assert.equal(view.impact('A','AP'),null);
  assert.equal(view.impact('A','A'),null);
  assert.deepEqual(view.impact('A','D').lost,[]);
});
test('parallel edges, loop and multi-hop impact exclude the cut switch',()=>{
  const view=network({nodes,edges:[edge('A','B'),edge('B','A'),edge('B','B'),edge('B','D'),edge('D','AP','one')]});
  assert.deepEqual(view.impact('A','B').lost,['D','AP']);
  assert.deepEqual(view.impact('A','B').edges.map(e=>e.id),['A-B','B-A','B-D','D-AP']);
});
test('large synthetic inventory and failed node',()=>{
  const many=Array.from({length:300},(_,id)=>({id:String(id),kind:'switch'}));
  const edges=many.slice(1).map((n,i)=>edge(String(i),n.id));
  for(let i=0;i<5000;i++) {
    const id='ap'+i;
    many.push({id,kind:'ap'});edges.push(edge(String(i%300),id,'one'));
  }
  const search=network({nodes:many,edges});
  assert.equal(search.path('0','ap299').length,300);
  assert.equal(search.impact('0','298').lost.length,33);
  many[1].error='timeout';
  assert.deepEqual(network({nodes:many,edges}).path('0','ap299'),[]);
});
