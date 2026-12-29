'use strict';

// Undirected LLDP observations only. A leaf is never a transit hop.
function topologyNetwork(graph) {
  const nodes = new Map(graph.nodes.filter(n=>!n.error).map(n=>[n.id,n]));
  const adjacency = new Map([...nodes.keys()].map(id=>[id,[]]));
  const links = graph.edges.filter(e => e.state !== 'conflict' &&
    [e.a,e.b].every(end => nodes.has(end.node) && !/^down$/i.test(end.link)));
  for (const edge of links) {
    const u=edge.a.node, v=edge.b.node;
    adjacency.get(u).push([v,edge]);
    adjacency.get(v).push([u,edge]);
  }
  function traverse(root,skip) {
    const tree = new Map();
    if (nodes.get(root)?.kind !== 'switch' || root === skip) return tree;
    const queue=[root];
    tree.set(root,null);
    for (let i=0; i<queue.length; i++) {
      const id=queue[i];
      for (const [peer,edge] of adjacency.get(id)) {
        if (peer === skip || tree.has(peer)) continue;
        tree.set(peer,{from:id,edge});
        if (nodes.get(peer).kind === 'switch') queue.push(peer);
      }
    }
    return tree;
  }
  function path(root,target) {
    const tree=traverse(root);
    const result=[];
    for (let step=tree.get(target); step; step=tree.get(step.from)) result.push(step.edge);
    return result.reverse();
  }
  function impact(root,cut) {
    if (root === cut || nodes.get(cut)?.kind !== 'switch') return null;
    const before=traverse(root);
    if (!before.has(cut)) return null;
    const after=traverse(root,cut);
    const lost=[...before.keys()].filter(id=>id !== cut && !after.has(id));
    const affected=new Set([cut,...lost]);
    return {lost,edges:links.filter(e=> e.a.node !== e.b.node &&
      before.has(e.a.node) && before.has(e.b.node) &&
      (affected.has(e.a.node) || affected.has(e.b.node)))};
  }
  return {path,impact,links};
}

if (typeof module !== 'undefined') module.exports = {network:topologyNetwork};

// Reading an observation, editing its layout and following a path are all local operations.
function topologyReview({redraw, filter, inspect, endpointName, nodeName}) {
  const tools = document.querySelectorAll('.topo-tools [aria-controls]');
  const start=$('topologyStart'), end=$('topologyEnd'), mode=$('topologyMode');
  const area=$('topologyScope'), results=$('topologyResults'), wide=$('topologyWide');
  const focus=$('topologyFocus'), affected=$('topologyImpact');
  const group=$('topologyGroupNode'), groupFilter=$('topologyGroupFilter');
  const parts=['topologySite','topologyBuilding','topologyFloor'].map($);
  const storageKey='2930f.topology.view';
  const gestures=$('topologyGestures').textContent;
  let graph, nodes, network, scope=null, switches=[];
  let positions=new Map(), draft=null, coords={};
  const locations=new Map();

  function panel(id) {
    for (const tool of tools) {
      const target=document.getElementById(tool.getAttribute('aria-controls'));
      if (!target?.classList.contains('topo-panel') || !results.contains(target)) {
        tool.setAttribute('aria-expanded','false');
        continue;
      }
      target.hidden=target.id !== id;
      tool.setAttribute('aria-expanded', String(!target.hidden));
    }
  }
  for (const tool of tools) {
    tool.querySelector('svg').setAttribute('aria-hidden','true');
    tool.onclick=()=>panel(tool.getAttribute('aria-expanded')==='true' ? null : tool.getAttribute('aria-controls'));
  }

  function thresholds(limits) {
    const names={low_alarm:'하한 경보', low_warning:'하한 주의', high_warning:'상한 주의', high_alarm:'상한 경보'};
    if (!limits) return '';
    return Object.keys(names).filter(k=>Number.isFinite(limits[k]))
      .map(k=>names[k]+' '+limits[k]+' dBm').join(' · ');
  }
  function evidence(detail,item) {
    for (const finding of item.findings || []) {
      if (finding.code==='lldp') continue; // Already shown as the LLDP reason.
      const tag=finding.recent?'최근 이력':finding.level==='alarm'?'경보':'주의';
      const text=(finding.side?'포트 '+finding.side.toUpperCase()+' · ':'')+finding.message;
      const row=elem('p',undefined,'topo-evidence '+(tag==='경보'?'conflict':'one'));
      row.append(elem('strong',tag),document.createTextNode(text));
      detail.append(row);
    }
    const ends=item.endpoint?[item.endpoint]:[item.a,item.b];
    if (ends.some(e=>e?.optic && (e.optic.tx || e.optic.rx) && !e.optic.limits)) {
      detail.append(elem('p','장비 임계값이 없는 측정값은 정상 여부를 판단하지 않습니다.','hint'));
    }
  }
  function row(list,badge,title,reason,onPick,style) {
    const line=onPick ? button('',onPick) : elem('div');
    line.append(elem('b',badge,style),elem('strong',title),elem('span',reason));
    list.append(line);
  }
  function findings() {
    const list=$('topologyFindings').lastElementChild;
    list.replaceChildren();
    const seen=new Set();
    function append(item,issue) {
      for (const f of item.findings || []) {
        const end=issue ? item.endpoint : item[f.side];
        // Port evidence can also appear in the unresolved ports panel.
        // Equal mismatch messages on different links are distinct observations.
        const key=JSON.stringify(end ? ['port',end.node,end.port,f.message] :
          ['edge',item.id,f.code,f.message]);
        if (seen.has(key)) continue;
        seen.add(key);
        const name=end ? endpointName(end) : endpointName(item.a)+' ↔ '+endpointName(item.b);
        const alarm=!f.recent && f.level==='alarm';
        row(list,f.recent?'최근 이력':alarm?'경보':'주의',name,f.message,
          issue?()=>inspect(null,item):()=>inspect(item),alarm?'conflict':'one');
      }
    }
    for (const edge of graph.edges) append(edge,false);
    for (const issue of graph.issues) append(issue,true);
    const count=$('topologyFindingCount');
    count.textContent=seen.size || '';
    $('topologyFindingHint').textContent=(seen.size?'전체 조회 기준입니다. 행을 선택하면 해당 포트로 이동합니다. ':
      '이번 조회에서 확인된 점검 단서가 없습니다. ')+
      '광세기 기준이 없으면 정상 여부를 알 수 없습니다. 최근 이력은 현재 상태와 다를 수 있습니다.';
  }
  function changes(edges) {
    const {state,at,items}=graph.changes || {state:'first',items:[]};
    const list=$('topologyChanges').lastElementChild;
    list.replaceChildren();
    const names={added:'신규',removed:'사라짐',changed:'변경',unknown:'판단 보류'};
    for (const item of items) {
      const edge=edges.get(item.edge);
      row(list,names[item.kind],item.name,item.message,edge?()=>inspect(edge):null,
        item.kind==='added'?'both':item.kind==='unknown'?'topo-muted':'one');
    }
    const evidence=items.filter(item=>item.kind!=='unknown').length;
    const pending=items.length-evidence;
    $('topologyChangeCount').textContent=evidence || (pending || state==='partial'?'보류':'');
    $('topologyChangeHint').textContent=state==='first'?'같은 세션에서 같은 대상을 다시 조회하면 직전 결과와 비교합니다.':
      state==='scope'?'조회 대상이 달라 비교하지 않았습니다. 같은 대상으로 다시 조회하세요.':
      new Date(at).toLocaleString('ko-KR')+' 대비 · '+
      (state==='partial'?'일부 조회 불완전 · ':'')+
      (evidence?'변경 '+evidence+'건':state==='partial' || pending?'변경 판단 보류':'확인된 변경 없음')+
      (pending?(evidence?' · 판단 보류 ':' ')+pending+'건':'');
  }

  function resetScope() {
    scope=null;
    area.hidden=true;
    area.firstElementChild.textContent='';
    groupFilter.value='';
    focus.value='';
    affected.hidden=true;
    affected.open=false;
    affected.lastElementChild.replaceChildren();
    affected.firstElementChild.textContent='';
  }
  function limit(edges,caption) {
    scope=edges;
    area.hidden=false;
    const one=edges.filter(e=>e.state==='one').length;
    area.firstElementChild.textContent=caption+(one?' · 한쪽 확인 '+one+'개 포함':'');
    filter();
  }
  $('topologyUnscope').onclick=()=>{resetScope(); filter();};
  focus.onchange=()=>{
    const id=focus.value;
    resetScope();
    if (!id) return filter();
    focus.value=id;
    limit(graph.edges.filter(e=>e.a.node===id || e.b.node===id),nodeName(id)+' · 모든 인접 연결');
  };
  function options(select,items,prompt) {
    const keep=select.value;
    const fragment=document.createDocumentFragment();
    fragment.append(new Option(prompt,''));
    for (const item of items) {
      const extra=item.ip && item.ip !== item.name ? ' · '+item.ip : '';
      fragment.append(new Option(nodeName(item.id)+extra,item.id));
    }
    select.replaceChildren(fragment);
    if (items.some(n=>n.id===keep)) select.value=keep;
  }
  function ends() {
    const near=mode.value==='near', impact=mode.value==='impact';
    $('topologyEndLabel').hidden=near;
    $('topologyEndLabel').firstElementChild.textContent=impact?'제외할 스위치':'도착 장비';
    const choices=near || !start.value?[]:graph.nodes.filter(n=>n.id!==start.value && !n.error && (!impact || n.kind==='switch'));
    options(end,choices,'장비 선택');
    end.disabled=!start.value;
    valid();
  }
  function valid() { $('topologyTrace').disabled=!start.value || (mode.value!=='near' && !end.value); }
  start.onchange=mode.onchange=ends;
  end.onchange=valid;
  $('topologyTrace').onclick=()=>{
    const a=start.value, b=end.value;
    resetScope();
    if (mode.value==='near') {
      const rows=network.links.filter(e=>e.a.node===a || e.b.node===a);
      limit(rows,nodeName(a)+' · 직접 연결 '+rows.length+'개');
    } else if (mode.value==='impact') {
      const result=network.impact(a,b);
      if (!result) return limit([],'선택한 두 스위치 사이에 분석 가능한 연결이 없습니다.');
      const names=result.lost.map(nodeName);
      limit(result.edges,nodeName(a)+' 기준 · '+nodeName(b)+' 제외 시 경로가 사라질 수 있는 장비 '+
        names.length+'대'+(names.length && names.length<=3?' · '+names.join(', '):'')+
        ' · 제외 스위치의 인접 연결도 표시');
      if (names.length) {
        affected.hidden=false;
        const summary=[];
        for (const [kind,label] of [['switch','스위치'],['ap','AP'],['endpoint','단말']]) {
          const group=result.lost.filter(id=>nodes.get(id).kind===kind);
          if (!group.length) continue;
          summary.push(label+' '+group.length+'대');
          affected.lastElementChild.append(elem('b',label),
            elem('span',group.map(id=>nodeName(id)+(nodes.get(id).ip && nodes.get(id).ip!==nodeName(id)?' ('+nodes.get(id).ip+')':'')).join(', ')));
        }
        affected.firstElementChild.textContent='영향 후보 전체 · '+summary.join(' · ');
      }
    } else {
      const path=network.path(a,b);
      const steps=[a];
      for (const edge of path) steps.push(steps.at(-1)===edge.a.node ? edge.b.node : edge.a.node);
      limit(path,path.length?'추정 최단 경로 · '+steps.map(nodeName).join(' → '):'두 장비 사이에 분석 가능한 연결이 없습니다.');
    }
  };

  // Store only user-entered annotations and coordinates, indexed by the
  // switch order and bound to this tab's exact server-side snapshot.
  // A failed switch has its own temporary entry. Its old annotation stays
  // hidden until the server confirms the same chassis at the same address.
  const identity=n=>n.external?'external:'+n.chassis_id:n.layout_key || 'switch:'+n.id;
  function keys(n) {
    return n.pending_layout_key ? [identity(n),n.pending_layout_key] : [identity(n)];
  }
  const location=id=>locations.get(identity(nodes.get(id)))?.filter(Boolean).join(' / ') || '';
  function remember() {
    try {
      const data=switches.map(n=>keys(n).flatMap(key=>[positions.get(key),locations.get(key)]));
      if (graph.jobId) sessionStorage.setItem(storageKey,JSON.stringify({id:graph.jobId,data}));
    } catch { notify('브라우저 저장소를 사용할 수 없어 이 화면에서만 적용합니다.',true); }
  }
  function restore() {
    try {
      const saved=JSON.parse(sessionStorage.getItem(storageKey));
      if (!graph.jobId || saved?.id!==graph.jobId) return;
      switches.forEach((n,i)=>keys(n).forEach((key,j)=>{
        const xy=saved.data[i]?.[2*j], group=saved.data[i]?.[2*j+1];
        if (Array.isArray(xy) && xy.length===2 && xy.every(x=>Number.isFinite(x) && x>=0 && x<=1))
          positions.set(key,xy);
        if (Array.isArray(group) && group.length===3 && group.every(x=>typeof x==='string' && x.length<=32))
          locations.set(key,group);
      }));
    } catch { /* A blocked or stale browser store must not hide the topology. */ }
  }
  function groupInputs() {
    const values=group.value ? locations.get(identity(nodes.get(group.value))) : null;
    parts.forEach((field,i)=>{field.value=values?.[i] || '';field.disabled=!group.value;});
    $('topologySaveGroup').disabled=!group.value;
  }
  function groupOptions() {
    groupFilter.replaceChildren(new Option('모든 위치',''));
    const options=new Map();
    for (const n of switches) {
      const path=locations.get(identity(n));
      if (!path) continue;
      path.forEach((part,i)=>{
        if (!part) return;
        const prefix=path.slice(0,i+1);
        options.set(JSON.stringify(prefix),['사업장','건물','층'][i]+' · '+prefix.filter(Boolean).join(' / '));
      });
    }
    for (const [key,text] of options) groupFilter.add(new Option(text,key));
    groupFilter.disabled=!options.size;
  }
  group.onchange=groupInputs;
  $('topologySaveGroup').onclick=()=>{
    const key=identity(nodes.get(group.value)), values=parts.map(field=>field.value.trim());
    if (values.some(Boolean)) locations.set(key,values); else locations.delete(key);
    remember();
    resetScope(); groupOptions(); filter();
    $('topologyGroupHint').textContent=nodeName(group.value)+' · '+(location(group.value) || '위치 해제')+
      ' · 이 탭의 현재 세션에서만 유지됩니다.';
  };
  groupFilter.onchange=()=>{
    if (!groupFilter.value) { resetScope(); filter(); return; }
    const selection=groupFilter.value;
    resetScope();
    groupFilter.value=selection;
    const prefix=JSON.parse(selection);
    const ids=new Set(switches.filter(n=>{
      const group=locations.get(identity(n));
      return group && prefix.every((part,i)=>part===group[i]);
    }).map(n=>n.id));
    limit(graph.edges.filter(e=>ids.has(e.a.node) || ids.has(e.b.node)),
      groupFilter.selectedOptions[0].text+' · 스위치 '+ids.size+'대의 연결');
  };
  function edit(next) {
    draft=next;
    coords={};
    for (const n of switches) {
      const value=(draft || positions).get(identity(n));
      if (value) coords[n.id]=value;
    }
    $('topologySaveLayout').hidden=$('topologyAuto').hidden=!draft;
    $('topologyArrange').textContent=draft?'편집 취소':'배치 편집';
    $('topologyLayoutNote').textContent=draft?'현재 탭·세션에 저장 · 실제 위치와 무관':
      (Object.keys(coords).length?'사용자 배치':'연결 기준 자동 배치')+' · 실제 위치 미확인';
    $('topologyGestures').textContent=draft?
      '스위치나 이름표를 끌거나 이름표에서 방향키로 이동 · Shift로 크게 이동':gestures;
  }
  $('topologyArrange').onclick=()=>{edit(draft?null:new Map(positions)); redraw();};
  $('topologySaveLayout').onclick=()=>{positions=draft; edit(null); remember(); redraw();};
  $('topologyAuto').onclick=()=>{edit(new Map()); redraw();};
  function layout() { return {positions:coords,editing:!!draft}; }
  function move(id,xy) {
    if (!draft || !nodes.has(id)) return;
    coords[id]=xy;
    draft.set(identity(nodes.get(id)),xy);
  }

  function screen(full) {
    results.classList.toggle('topo-wide',full);
    wide.setAttribute('aria-pressed',String(full));
    wide.querySelector('span').textContent=full?'화면 복귀':'전체 화면';
    for (const id of ['topologyForm','statusBar']) $(id).inert=full;
    for (const el of document.querySelectorAll('.sidebar, main>.topbar')) el.inert=full;
  }
  wide.onclick=()=>screen(!results.classList.contains('topo-wide'));
  document.addEventListener('keydown',event=>{
    if (event.key!=='Escape' || !results.classList.contains('topo-wide')) return;
    if (draft && !$('topologyMapWrap').hidden) {
      edit(null); redraw(); $('topologyArrange').focus();
    } else {
      // The list hides the editing controls. Keep the draft for the map.
      screen(false); wide.focus();
    }
  });
  window.addEventListener('hashchange',()=>{ if (results.classList.contains('topo-wide')) screen(false); });
  const groupHint=$('topologyGroupHint').textContent;
  function clear() {
    if (results.classList.contains('topo-wide')) screen(false);
    graph=nodes=network=null; switches=[];
    positions.clear(); locations.clear();
    edit(null); panel(null); resetScope();
    focus.replaceChildren(); start.replaceChildren(); end.replaceChildren(); group.replaceChildren(); groupFilter.replaceChildren();
    groupInputs();
    $('topologyGroupHint').textContent=groupHint;
    $('topologyChanges').lastElementChild.replaceChildren();
    $('topologyFindings').lastElementChild.replaceChildren();
    for (const key of ['ChangeCount','FindingCount','ChangeHint','FindingHint']) $('topology'+key).textContent='';
    try { sessionStorage.removeItem(storageKey); } catch { /* storage may be unavailable */ }
  }
  function display(result,index,edges) {
    const restoreView=!graph;
    graph=result; nodes=index; network=topologyNetwork(graph);
    switches=graph.nodes.filter(n=>n.kind==='switch');
    if (restoreView) restore();
    else {
      const current=new Set(switches.flatMap(keys));
      for (const map of [positions,locations]) for (const key of map.keys()) if (!current.has(key)) map.delete(key);
      remember();
    }
    edit(null); resetScope();
    findings(); changes(edges);
    // An external neighbor ID can denote a different device on the next read.
    start.value=end.value=group.value='';
    focus.hidden=switches.length<=24;
    options(focus,focus.hidden?[]:switches,'스위치 중심 보기');
    options(start,switches.filter(n=>!n.error),'기준 선택');
    ends();
    options(group,switches,'장비 선택');
    groupInputs(); groupOptions();
    $('topologyGroupHint').textContent=groupHint;
  }
  return {clear,display,resetScope,scope:()=>scope,move,layout,thresholds,location,evidence};
}
