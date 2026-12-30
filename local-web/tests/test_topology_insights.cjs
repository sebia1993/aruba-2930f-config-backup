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

const {checks} = require('../static/topology-insights.js');
const port=(node,port,patch={})=>({node,port,link:'Up',medium:'fiber',
  optic:{rx:'0 dBm',limits:{rx:{low_warning:-10}}},...patch});
const finding=(code,level='warning',side='a',recent=false)=>({code,side,level,recent,message:code});
const pair=(id,findings,a=port('A',id),b=port('B',id))=>({id,state:'both',a,b,findings});
const checkRows=(edges,issues=[])=>checks({edges,issues},end=>end.mockTrend,
  raw=>raw==='0 dBm'?0:null);

test('current alarms precede low power, discrepancies, insufficient evidence and history',()=>{
  const items=[
    pair('history',[finding('tx','alarm','b',true)]),
    pair('absent',[],port('A','2',{optic:{rx:''}})),
    pair('model',[finding('hpe')]),
    pair('warning',[finding('rx')]),
    pair('alarm',[finding('rx','alarm')])
  ];
  const original=JSON.stringify(items);
  const rows=checkRows(items);
  assert.deepEqual(rows.map(r=>r.kind),['alarm','warning','mismatch','hold','recent']);
  assert.equal(rows[0].item.id,'alarm');
  assert.equal(rows.at(-1).end.node,'B');
  assert.equal(JSON.stringify(items),original);
});

test('distinct parallel links and non-LLDP modules survive port evidence deduplication',()=>{
  const a=port('A','1');
  const f=finding('tx');
  const rows=checkRows([pair('1',[f,finding('speed','warning','')],a),
    pair('2',[finding('speed','warning','')])],[
    {endpoint:a,findings:[f]}, {endpoint:port('Q','9'),findings:[finding('hpe')]}
  ]);
  assert.equal(rows.length,4);
  assert.equal(rows.filter(r=>r.kind==='mismatch').length,3);
  assert.equal(rows.find(r=>r.issue).end.node,'Q');
});

test('missing criteria are not failures and a zero reading with a zero threshold is usable',()=>{
  const a=port('A','1',{optic:{rx:'0 dBm',limits:{rx:{high_alarm:0}}}});
  const b=port('B','2',{optic:{rx:'0 dBm'}});
  const c=port('C','3',{medium:'copper',optic:{type:'1G-T'}});
  const d=port('D','4',{medium:'unknown',optic:null});
  const rows=checkRows([pair('1',[],a,b),pair('2',[],c,d)]);
  assert.equal(rows.length,1);
  assert.equal(rows[0].end,b);
  assert.equal(rows[0].kind,'hold');
  assert.match(rows[0].message,/기준/);
  assert.equal(checkRows([]).length,0);
});

test('continuous RX decline is a trend even without limits, not a device alarm',()=>{
  const a=port('A','1',{mockTrend:{falling:true,delta:-0.5},optic:{rx:'0 dBm'}});
  const b=port('B','2',{mockTrend:{falling:false,delta:-1}});
  const rows=checkRows([pair('1',[],a,b)]);
  assert.deepEqual(rows.map(r=>r.kind),['falling','hold']);
  assert.match(rows[0].message,/0.5/);
  assert.equal(rows[0].end,a);
});

test('unknown media retain detail errors without turning them into optical media',()=>{
  const a=port('A','1',{medium:'unknown',optic_error:'지빅 상세 조회 실패',optic:null});
  const b=port('B','2',{medium:'unknown',optic:null});
  const rows=checkRows([pair('1',[],a,b)],[{endpoint:a}]);
  assert.deepEqual(rows.map(r=>[r.kind,r.message,r.fiber]),[['hold',a.optic_error,false]]);
});

test('an observed alarm on a down port keeps the reading and only suspends directional comparison',()=>{
  const a=port('A','1',{link:'Down'});
  const alarm=finding('rx','alarm');
  const rows=checkRows([pair('1',[alarm],a)]);
  assert.deepEqual(rows.map(r=>r.kind),['alarm','hold']);
  assert.equal(rows[0].finding,alarm);
  assert.match(rows[1].message,/Down.*방향.*비교/);
  assert.doesNotMatch(rows[1].message,/수신 상태 판단/);
});
