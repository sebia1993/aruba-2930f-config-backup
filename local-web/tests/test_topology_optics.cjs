const {test} = require('node:test');
const assert = require('node:assert/strict');
const {topologyDbm, topologyRxAssessment, topologyRxTrend} = require('../static/topology-optics.js');

test('normalized single dBm measurements preserve zero and reject ambiguous input', () => {
  assert.equal(topologyDbm('0 dBm'),0);
  assert.equal(topologyDbm('+0.75 dBm'),0.75);
  assert.equal(topologyDbm('-1.25 dBm'),-1.25);
  for (const raw of [null,undefined,'','0',0,'<0 dBm','1 mW','1 dBm / 2 dBm','미확인','1.2.3 dBm']) {
    assert.equal(topologyDbm(raw),null);
  }
});

const assess = (rx,limits) => topologyRxAssessment({rx,limits:{rx:limits}});
test('difference compares local RX to a device limit, preferring a crossed alarm to a warning',()=>{
  const limits={low_alarm:-13, low_warning:-11, high_warning:-1, high_alarm:0};
  const warning=assess('-12.40 dBm',limits);
  assert.equal(warning.level,'warning');
  assert.match(warning.text,/1\.40 dB 미달/);
  const alarm=assess('1 dBm',limits);
  assert.equal(alarm.level,'alarm');
  assert.match(alarm.text,/1\.00 dB 초과/);
  assert.equal(assess('-15 dBm',limits).level,'alarm');
  assert.equal(assess('0 dBm',limits).level,'warning');
  assert.equal(assess('-11 dBm',limits).level,'');
  assert.equal(assess('-10 dBm',limits).level,'');
  assert.match(assess('-10 dBm',limits).text,/1\.00 dB/);
  assert.doesNotMatch(assess('-10 dBm',limits).text,/정상/);
  assert.doesNotMatch(assess('-11.001 dBm',limits).text,/0\.00 dB 미달/);
});

test('missing samples, invalid limits and unsupported units cannot imply normal operation',()=>{
  for (const x of [assess('',{low_warning:0}),assess('0 mW',{high_alarm:0}),
    assess('1 dBm',{}),assess('0 dBm',{low_warning:-5,low_alarm:0}),
    assess('-10 dBm',{low_warning:NaN}),topologyRxAssessment()]) {
    assert.equal(x.level,'hold');
    assert.doesNotMatch(x.text,/정상|미달|초과/);
  }
});

const series=(values,latest=values.at(-1))=>topologyRxTrend({
  optic:{rx:latest+' dBm'},rx_history:values.map((v,i)=>['2026-12-30T10:00:0'+i+'Z',v])
});
test('RX history requires current sample and three distinct falling values to establish a decline',()=>{
  assert.equal(series([0]),null);
  assert.equal(series([0, -1],0),null);
  assert.equal(series([null, -1]),null);
  assert.equal(series([0, -0.5]).falling,false);
  assert.equal(series([0, -0.5]).delta,-0.5);
  assert.equal(series([0,-1,-1]).falling,false);
  assert.equal(series([0,-1,-1.2]).falling,true);
  assert.equal(series([-2,-1,0]).delta,1);
});

const {topologyPowerDirections}=require('../static/topology-optics.js');
test('TX priority follows its opposite receiver and a selected current warning keeps its direction',()=>{
  const tx={side:'a',code:'tx',level:'alarm'};
  const rx={side:'a',code:'rx',level:'warning'};
  const history={side:'b',code:'tx',level:'alarm',recent:true};
  for (const items of [[tx,rx,history],[rx,history,tx]]) {
    assert.equal(topologyPowerDirections(items).target,'b');
    assert.equal(topologyPowerDirections(items,tx).target,'b');
    assert.equal(topologyPowerDirections(items,rx).target,'a');
    assert.equal(topologyPowerDirections(items,history).target,'b');
    assert.equal(topologyPowerDirections(items).tx.b,'alarm');
  }
  assert.equal(topologyPowerDirections([{...tx,side:'b'}]).target,'a');
  assert.equal(topologyPowerDirections([tx],{code:'falling',side:'a'}).target,'a');
  assert.equal(topologyPowerDirections([tx,{...rx,level:'alarm'}]).target,'both');
  assert.equal(topologyPowerDirections([history,{side:'a',code:'hpe',level:'warning'}]).target,'');
});
