'use strict';

// Use the same absence markers in asset groups and port details.
function topologyOpticId(value) {
  const text=(value || '').trim();
  return /^(?:[-0 ]+|\?|n\/a|none|unknown|unsupported)$/i.test(text)?'':text;
}

// Input is normalized by topology_collect. A missing sample, a range, and mW
// are not 0 dBm and are never compared against a dBm threshold.
function topologyDbm(raw) {
  const match=typeof raw==='string' && /^([+-]?\d{1,3}(?:\.\d{1,9})?) dBm$/.exec(raw);
  return match ? Number(match[1]) : null;
}

function topologyDb(value) {
  // Preserve small differences at the collector's precision (up to 9 places).
  let precise=Math.abs(value).toFixed(9);
  const minimum=precise.indexOf('.')+3;
  while (precise.length>minimum && precise.endsWith('0')) precise=precise.slice(0,-1);
  return precise+' dB';
}

function topologyRxAssessment(optic) {
  const rx=topologyDbm(optic?.rx), limits=optic?.limits?.rx;
  if (rx===null) return {level:'hold',text:optic?.rx?'RX 비교 보류':'RX 미수집'};
  const names=['low_alarm','low_warning','high_warning','high_alarm'];
  const keys=names.filter(key=>Object.hasOwn(limits || {},key));
  if (!keys.length) return {level:'hold',text:'RX 기준 없음'};
  if (keys.some((key,i)=>!Number.isFinite(limits[key]) ||
      (i>0 && limits[key]<limits[keys[i-1]]))) {
    return {level:'hold',text:'RX 기준 확인 필요'};
  }
  // A single comparison is about this receiver, never about cable loss.
  // When within the observed limits, show the closest boundary only.
  const bounds=keys.map(key=>{
    const low=key.startsWith('low'), limit=limits[key];
    const difference=low ? rx-limit : limit-rx;
    const kind=key.endsWith('alarm')?'alarm':'warning';
    const severity=difference<0 ? (kind==='alarm'?2:1) : 0;
    const label=(kind==='alarm'?'경보':'주의')+' '+(low?'하한':'상한');
    const relation=difference===0?'동일':low?(difference<0?'미달':'위'):(difference<0?'초과':'아래');
    const margin=(difference===0?'':topologyDb(difference)+' ')+relation;
    return {severity,level:severity?kind:'',gap:Math.abs(difference),
      text:label+' '+limit+' dBm · '+margin};
  });
  return bounds.sort((a,b)=>b.severity-a.severity || a.gap-b.gap)[0];
}

function topologyRxTrend(end) {
  const samples=end?.rx_history;
  if (!Array.isArray(samples) || samples.length<2 ||
      !samples.every(s=>Array.isArray(s) && Number.isFinite(s[1]) &&
        typeof s[0]==='string' && Number.isFinite(Date.parse(s[0])))) return null;
  const last=samples.at(-1)[1], previous=samples.at(-2)[1];
  if (topologyDbm(end.optic?.rx)!==last) return null;
  return {samples, delta:Number((last-previous).toFixed(9)),
    falling:samples.length>=3 && last<previous && previous<samples.at(-3)[1]};
}

// Direction keys identify the receiver. A TX event on A belongs to B's RX row.
function topologyPowerDirections(findings,selected) {
  const tx={}, severity={a:0,b:0};
  let chosen=selected?.code==='falling'?selected.side:'';
  for (const f of findings) {
    if (f.recent || !['a','b'].includes(f.side) || !['tx','rx'].includes(f.code)) continue;
    const receiver=f.code==='rx'?f.side:(f.side==='a'?'b':'a');
    if (f.code==='tx') tx[receiver]=f.level;
    severity[receiver]=Math.max(severity[receiver],f.level==='alarm'?2:1);
    if (f===selected) chosen=receiver;
  }
  const highest=severity.a===severity.b ? (severity.a?'both':'') : severity.a>severity.b?'a':'b';
  return {tx,target:chosen || highest,chosen};
}

if (typeof module!=='undefined') {
  module.exports={topologyDbm,topologyRxAssessment,topologyRxTrend,topologyPowerDirections};
}

function topologyOpticDetail(container,item,endpointName,selected) {
  const ends=item.endpoint?[item.endpoint]:[item.a,item.b];
  if (!ends.some(end=>end?.optic || end?.medium==='fiber')) return;
  const root=elem('section',undefined,'topo-optics');
  root.setAttribute('aria-label','지빅 및 광세기 점검');
  const findings=(item.findings || []).filter(f=>!f.recent);
  const directions=topologyPowerDirections(findings,selected);
  const paired=item.state==='both' && ends.length===2 &&
    ends.every(end=>end.medium==='fiber' && end.link==='Up');
  const specIssue=findings.find(f=>f.code==='hpe');
  const conditional=ends.some(end=>end.hpe_spec?.includes('조건부 MMF'));

  function reading(label,value) {
    const box=elem('div');
    box.append(elem('span',label),elem('b',value || '미수집'));
    return box;
  }

  function flow(i,status) {
    const sender=ends[1-i], receiver=ends[i];
    const row=elem('div',undefined,'topo-optic-flow');
    row.dataset.rx=i?'b':'a';
    const txLevel=directions.tx[row.dataset.rx];
    row.dataset.level=txLevel==='alarm' || status.level==='alarm'?'alarm':txLevel || status.level;
    row.dataset.rxLevel=status.level;
    if (txLevel) row.dataset.txLevel=txLevel;
    if (directions.chosen===row.dataset.rx) row.dataset.selected='true';
    row.setAttribute('role','group');
    row.setAttribute('aria-label',endpointName(sender)+' 송신 → '+endpointName(receiver)+' 수신');
    const txLabel=txLevel?'송신 TX · '+(txLevel==='alarm'?'경보':'주의'):'송신 TX';
    const tx=reading(txLabel,sender.optic?.tx), rx=reading('수신 RX',receiver.optic?.rx);
    const arrow=elem('span',i?'A → B':'A ← B','topo-optic-arrow');
    const note=elem('span',status.level==='hold'?status.text:'RX · '+status.text,'topo-optic-limit');
    row.append(i?tx:rx,arrow,i?rx:tx,note);
    root.append(row);
  }

  // Horizontal positions represent the order of manual reads, not elapsed
  // time. Print the scale and source times too, including for a flat series.
  function trace(samples) {
    const powers=samples.map(s=>s[1]);
    const low=Math.min(...powers), high=Math.max(...powers);
    const ns='http://www.w3.org/2000/svg';
    const svg=document.createElementNS(ns,'svg');
    svg.setAttribute('viewBox','0 0 264 46');
    svg.setAttribute('aria-hidden','true');
    const path=document.createElementNS(ns,'polyline');
    const points=powers.map((v,i)=>{
      const x=5+i*254/(powers.length-1);
      const y=high===low?23:41-36*(v-low)/(high-low);
      const marker=document.createElementNS(ns,'circle');
      marker.setAttribute('cx',x);
      marker.setAttribute('cy',y);
      marker.setAttribute('r',2.7);
      svg.append(marker);
      return x+','+y;
    });
    path.setAttribute('points',points.join(' '));
    svg.prepend(path);
    const figure=elem('figure');
    const range=high===low?'일정 '+high:'최소 '+low+' · 최대 '+high;
    figure.append(svg,elem('figcaption','조회 순서 · '+range+' dBm'));
    return figure;
  }

  function trend(end) {
    const sample=topologyRxTrend(end);
    if (!sample) return;
    const detail=elem('details',undefined,'topo-optic-trend');
    const {samples,delta,falling}=sample;
    const change=delta===0?'변화 없음':topologyDb(delta)+(delta<0?' 하락':' 상승');
    const summary=elem('summary',endpointName(end)+' · RX 직전 대비 '+change);
    if (falling) summary.append(elem('strong','2회 연속 하락'));
    const history=elem('ol');
    for (const [index,[at,power]] of samples.entries()) {
      const row=elem('li');
      const time=elem('time',new Date(at).toLocaleString('ko-KR'));
      time.dateTime=at;
      if (end.rx_history_fallback?.[index]) time.append(' (전체 조회 완료)');
      row.append(time,elem('b',power+' dBm'));
      history.append(row);
    }
    detail.append(summary,elem('div','최근 수동 조회 '+samples.length+'회 · 수신 장비 조회 완료 시각 기준','hint'),
      trace(samples),history);
    root.append(detail);
  }

  // The source belongs to the collector. Never infer a device reading from
  // the presence of a distance string or from a matching HPE product number.
  function origins() {
    const detail=elem('details',undefined,'topo-optic-origins');
    detail.open=!!specIssue || conditional;
    detail.append(elem('summary','지빅 사양 근거'));
    for (const end of ends) {
      const optic=end.optic;
      if (!optic) continue;
      const source=optic.media_source==='device'?'장비 표기':
        optic.media_source==='type'?'규격에서 추정':'출처 미확인';
      const row=elem('div',undefined,'topo-optic-origin');
      const media=optic.media?source+' · '+optic.media:'지원 매체 미확인';
      const hpe=end.hpe_spec || (topologyOpticId(optic.model)?'미등록 모델':'제품번호 미확인');
      row.append(elem('b',endpointName(end)),elem('div',media),elem('div','HPE 사양 · '+hpe));
      detail.append(row);
    }
    if (conditional) detail.append(elem('div','LX의 멀티모드 연결은 광섬유 조건에 따라 모드 조정 패치코드가 필요할 수 있습니다.'));
    detail.append(elem('div','실제 설치된 케이블 종류·등급·길이는 미확인입니다.','hint'));
    root.append(detail);
  }

  if (paired) {
    const a=topologyRxAssessment(item.a.optic), b=topologyRxAssessment(item.b.optic);
    let action='';
    if (directions.target==='both') {
      action='두 방향에서 광세기 기준을 벗어났습니다. 양쪽을 모두 확인하세요.';
    } else if (directions.target) {
      const rx=directions.target==='a'?0:1;
      const route=endpointName(ends[1-rx])+' 송신 → '+endpointName(ends[rx])+' 수신';
      action=directions.chosen?'선택한 단서 · '+route:route+' 방향을 먼저 확인하세요.';
    } else if (specIssue) {
      action='장비가 표시한 지빅 정보와 HPE 사양을 대조하세요.';
    } else if (ends.some(end=>!end.optic?.rx)) {
      action='수신값이 없는 포트는 다음 수동 조회에서 다시 확인하세요.';
    }
    if (action) root.append(elem('strong',action,'topo-optic-action'));
    const names=elem('div',undefined,'topo-optic-names');
    names.append(elem('b','A · '+endpointName(item.a)),elem('b','B · '+endpointName(item.b)));
    root.append(names);
    flow(0,a); flow(1,b);
    for (const end of ends) trend(end);
    if (ends.some(end=>end.rx_history?.length===1)) {
      root.append(elem('div','첫 수신값은 같은 연결을 다시 조회한 뒤 비교합니다.','hint'));
    }
  } else if (ends.some(end=>end.medium==='fiber')) {
    root.append(elem('div','양쪽 LLDP 일치와 양쪽 광 링크 Up이 확인되어야 방향별 비교가 가능합니다.','hint'));
  }
  if (ends.some(end=>end.optic)) origins();
  container.append(root);
}
