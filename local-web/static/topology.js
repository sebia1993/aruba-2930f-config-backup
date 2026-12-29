'use strict';

// Only submitting the form requests device I/O. Every view below uses a single snapshot.
window.topologyTools = (() => {
  const page = $('topology'), targets = $('topologyTargets'), fields = $('topologyFields');
  const map = $('topologyMapWrap'), table = $('topologyTable'), detail = $('topologyDetail');
  const time = $('topologyTime'), intro = time.textContent;
  const labels = {both:'양쪽 확인', one:'한쪽 확인', conflict:'정보 불일치'};
  const kinds = {switch:'스위치', ap:'AP', endpoint:'단말'};
  const media = {fiber:'광', copper:'구리선', dac:'DAC', unknown:'매체 미확인'};
  const expanded = new Set();
  let graph = null, nodes = new Map(), edges = new Map(), incident = new Map();
  let selectedNode = null, selectedEdge = null, scene = null, loading = false;
  let useList = false, unavailable = false, generation = 0, restoring = false;
  let listRendered = false;

  function countTargets() {
    const n = targets.value.split(/\r?\n/).filter(s => s.trim()).length;
    $('topologyCount').textContent = '입력 ' + n + '대';
  }
  function edit(show) {
    fields.hidden = !show;
    $('topologyEdit').hidden = !graph;
    $('topologyEdit').setAttribute('aria-expanded', String(show));
    $('topologyEdit').textContent = show ? '편집 취소' : '대상 편집';
    $('topologyQuery').textContent = show ? '구성도 조회' : '다시 조회';
  }
  function syncControls() {
    targets.readOnly = ui.busy;
    $('topologyEdit').disabled = ui.busy;
    $('topologyQuery').disabled = ui.busy || !ui.token;
  }
  function clear() {
    generation++;
    if (graph && fields.hidden) { targets.value = ''; countTargets(); }
    scene?.destroy();
    scene = graph = null;
    nodes.clear(); edges.clear(); incident.clear(); expanded.clear();
    table.replaceChildren(); detail.replaceChildren();
    $('topologyIssues').ontoggle = null;
    $('topologyIssues').lastElementChild.replaceChildren();
    $('topologySummary').replaceChildren();
    $('topologyResults').hidden = true;
    time.textContent = intro;
    edit(true);
  }
  function nodeName(id) {
    const node = nodes.get(id);
    return node?.name || node?.ip || '장비 미확인';
  }
  function endpointName(end) {
    return nodeName(end.node) + ' · ' + (end.port || '포트 미확인');
  }
  function linkInfo(end) {
    return [end.link || '링크 미확인', end.speed, end.interface_type || media[end.medium]].filter(Boolean).join(' · ');
  }
  function endpointCard(end) {
    const wrapper = elem('div', undefined, 'topo-end'), node = nodes.get(end.node);
    wrapper.append(elem('b', endpointName(end)), elem('small',
      [node?.ip !== node?.name && node?.ip, linkInfo(end)].filter(Boolean).join(' · ')));
    const optic = end.optic, values = elem('dl');
    function value(label, text) {
      if (text) values.append(elem('dt', label), elem('dd', text));
    }
    if (end.port_id !== end.port) value('LLDP 포트 ID', end.port_id);
    if (optic) {
      value('지빅', [optic.type, optic.model].filter(Boolean).join(' · ') || '종류 미확인');
      value('파장 / 커넥터', [optic.wavelength, optic.connector].filter(Boolean).join(' · '));
      value('지원 매체', optic.media || '미확인');
      value('지원 거리', optic.distance);
      value('송신 (TX)', optic.tx);
      value('수신 (RX)', optic.rx);
      value('일련번호', optic.serial);
    } else if (end.medium !== 'copper' && !end.optic_error) {
      value('지빅', '미확인');
    }
    value('조회 안내', end.optic_error || node?.error);
    wrapper.append(values);
    return wrapper;
  }
  function heading(text, status, color) {
    const header = elem('div', undefined, 'topo-detail-title');
    header.append(elem('h2', text), elem('strong', status, color));
    detail.replaceChildren(header);
  }
  function showEdge(id) {
    const edge = edges.get(id);
    if (!edge) return;
    selectedEdge = id; selectedNode = null;
    heading('선택 구간', labels[edge.state], edge.state);
    const pair = elem('div', undefined, 'topo-pair');
    pair.append(endpointCard(edge.a), elem('b', edge.label, 'topo-span ' + edge.state), endpointCard(edge.b));
    detail.append(pair, elem('p', edge.reason));
    if (edge.a.optic || edge.b.optic) detail.append(elem('p',
      '지원 매체와 거리는 지빅 사양입니다. 설치된 케이블의 실제 등급과 길이는 미확인입니다.', 'hint'));
    selectionChanged();
  }
  function showNode(id) {
    const node = nodes.get(id);
    if (!node) return;
    selectedNode = id; selectedEdge = null;
    const links = incident.get(id) || [];
    const children = links.filter(e => e.a.node === id && nodes.get(e.b.node)?.kind !== 'switch');
    if (node.kind === 'switch' && children.length) {
      if (expanded.has(id)) expanded.delete(id); else expanded.add(id);
    }
    heading(nodeName(id), node.error ? '조회 실패' : kinds[node.kind], node.error ? 'conflict' : 'both');
    detail.append(elem('p', [node.name !== node.ip && node.ip, node.model,
      node.chassis_id && 'Chassis ID ' + node.chassis_id, node.external && 'LLDP 이웃 · 직접 조회 안 함'
    ].filter(Boolean).join(' · '), 'hint'));
    if (node.error) detail.append(elem('p', node.error, 'conflict'));
    if (node.detail_retries) {
      const {optic, lldp} = node.detail_retries;
      detail.append(elem('p', optic || lldp
        ? '일괄 조회 후 개별 재조회 · 지빅 ' + optic + '개 포트 · LLDP ' + lldp + '개 포트'
        : '일괄 조회 완료 · 개별 재조회 없음', 'hint'));
    }
    for (const note of node.warnings || []) detail.append(elem('p', note, 'one'));
    const group = elem('div', undefined, 'topo-values');
    for (const e of links) {
      const [here, peer] = e.a.node === id ? [e.a, e.b] : [e.b, e.a];
      group.append(button((here.port || '?') + ' ↔ ' + endpointName(peer) + ' · ' + e.label, () => showEdge(e.id)));
    }
    if (links.length) detail.append(group);
    else if (!node.error) detail.append(elem('p', '확인된 연결이 없습니다.', 'hint'));
    selectionChanged();
  }
  function selectionChanged() {
    for (const row of table.querySelectorAll('tr[data-edge]')) {
      row.toggleAttribute('data-current', row.dataset.edge === selectedEdge);
    }
    redraw();
  }
  function renderList() {
    if (listRendered) return;
    const group = elem('div', undefined, 'topo-values');
    for (const n of nodes.values()) {
      if (n.kind === 'switch') group.append(button(nodeName(n.id) + (n.error ? ' · 조회 실패' : ''),
        () => showNode(n.id), n.error ? 'conflict' : ''));
    }
    table.replaceChildren(group);
    if (!graph.edges.length) {
      table.append(elem('p', '확인된 연결이 없습니다. 장비별 조회 결과를 확인하세요.', 'empty'));
    } else {
      const grid = elem('table'), head = grid.createTHead().insertRow(), body = grid.createTBody();
      for (const text of ['포트 A', '포트 B', '종류', 'LLDP 확인']) head.append(elem('th', text));
      for (const e of graph.edges) {
        const row = body.insertRow();
        row.dataset.edge = e.id;
        row.toggleAttribute('data-current', e.id === selectedEdge);
        for (const end of [e.a,e.b]) {
          const cell = row.insertCell();
          cell.append(elem('b', endpointName(end)), elem('small', linkInfo(end)));
        }
        row.insertCell().textContent = e.label;
        const pick = button(labels[e.state], () => showEdge(e.id), e.state);
        pick.setAttribute('aria-label', endpointName(e.a) + ' / ' + endpointName(e.b) + ' · ' + labels[e.state]);
        row.insertCell().append(pick);
      }
      table.append(grid);
    }
    listRendered = true;
  }
  function showIssue(item) {
    selectedEdge = null; selectedNode = item.node;
    heading('포트 상세', '상대 미확인', 'one');
    if (item.endpoint) detail.append(endpointCard(item.endpoint));
    detail.append(elem('p', item.reason));
    for (const n of item.neighbors || []) detail.append(elem('p',
      [n.name, n.chassis_id, n.port_id && '포트 ID ' + n.port_id].filter(Boolean).join(' · '), 'hint'));
    selectionChanged();
    detail.scrollIntoView({block:'nearest'});
  }
  function issues() {
    const panel = $('topologyIssues'), list = panel.lastElementChild;
    const entries = [];
    for (const node of nodes.values()) {
      if (node.error) entries.push([nodeName(node.id),node.error,()=>showNode(node.id)]);
      for (const w of node.warnings || []) entries.push([nodeName(node.id),w,()=>showNode(node.id)]);
    }
    for (const item of graph.issues) {
      entries.push([nodeName(item.node) + ' · ' + item.interface,item.reason,()=>showIssue(item)]);
    }
    panel.hidden = entries.length === 0;
    panel.open = !graph.edges.length;
    panel.firstElementChild.textContent = '장비 및 포트 확인 필요 · ' + entries.length + '건';
    list.replaceChildren();
    const draw = () => {
      if (!panel.open || list.childElementCount) return;
      const fragment = document.createDocumentFragment();
      for (const [name,reason,fn] of entries) {
        const pick = button('', fn);
        pick.append(elem('b', name), elem('span', reason));
        fragment.append(pick);
      }
      list.append(fragment);
    };
    panel.ontoggle = draw;
    draw();
  }
  function fallback() {
    unavailable = true;
    scene?.destroy(); scene = null;
    $('topologyScene').replaceChildren();
    if (graph) view(true);
  }
  async function redraw() {
    if (!graph || page.hidden || useList || loading || unavailable) return;
    try {
      if (!scene) {
        loading = true;
        const {createScene} = await import('/static/topology-scene.js');
        if (!graph || page.hidden || useList) return;
        scene = createScene($('topologyScene'), {onNode:showNode, onEdge:showEdge, onError:fallback});
      }
      scene.update(graph, {expanded:[...expanded], selectedNode, selectedEdge,
        theme:document.documentElement.dataset.theme});
    } catch { fallback(); }
    finally { loading = false; }
  }
  function view(list) {
    useList = list || unavailable;
    $('topologyMap').disabled = unavailable;
    $('topologyMap').setAttribute('aria-pressed', String(!useList));
    $('topologyList').setAttribute('aria-pressed', String(useList));
    $('topologyFallback').hidden = !unavailable;
    table.hidden = !useList;
    map.hidden = useList;
    if (useList) renderList();
    else {
      const e = edges.get(selectedEdge);
      if (e && nodes.get(e.b.node)?.kind !== 'switch') expanded.add(e.a.node);
      redraw();
    }
  }
  function display(result, restore=false) {
    generation++;
    graph = result; listRendered = false;
    nodes = new Map(graph.nodes.map(n => [n.id,n]));
    edges = new Map(graph.edges.map(e => [e.id,e]));
    incident = new Map(graph.nodes.map(n => [n.id,[]]));
    for (const e of graph.edges) {
      incident.get(e.a.node).push(e);
      if (e.a.node !== e.b.node) incident.get(e.b.node).push(e);
    }
    selectedNode = selectedEdge = null;
    expanded.clear();
    table.replaceChildren();
    const dirty = restore && targets.value.trim() && targets.value.trim() !== result.targets;
    if (!dirty) targets.value = result.targets;
    countTargets();
    edit(!!dirty);
    time.textContent = '마지막 수동 조회 ' + new Date(graph.observedAt).toLocaleString('ko-KR');
    const switches = graph.nodes.filter(n => n.kind === 'switch');
    const links = graph.edges.filter(e => nodes.get(e.b.node)?.kind === 'switch');
    const summary = $('topologySummary');
    summary.replaceChildren(elem('b', '스위치 ' + switches.length + '대'));
    for (const [key, label] of Object.entries(labels)) {
      summary.append(elem('span', label + ' ' + links.filter(e => e.state === key).length, key));
    }
    $('topologyResults').hidden = false;
    issues();
    view(useList);
    if (links.length) showEdge(links[0].id);
    else {
      heading('장비 연결 현황', '스위치 간 연결 미확인', 'one');
      detail.append(elem('p', '스위치를 선택하면 확인된 이웃과 조회 결과를 볼 수 있습니다.', 'hint'));
    }
  }
  function finish(result, cancelled) {
    if (cancelled || !result?.nodes) {
      notify(cancelled ? '구성도 조회를 취소했습니다.' : '구성도 조회 결과가 없습니다.', !cancelled);
      return;
    }
    display(result);
    const failures = result.nodes.filter(n => n.error).length;
    const count = result.nodes.filter(n => !n.external).length;
    notify('구성도 조회 완료 · 대상 ' + count + '대' + (failures ? ' · 조회 실패 ' + failures + '대' : ''),
      failures === count);
  }
  function reconcile(jobId) {
    if (jobId === undefined || jobId === (graph?.jobId || null)) return;
    if (graph) clear();
    if (jobId && !page.hidden) open();
  }
  async function open() {
    if (!ui.token || !ui.session.active || page.hidden) return;
    if (graph) { redraw(); return; }
    if (restoring) return;
    restoring = true;
    const ticket = generation;
    try {
      const {snapshot} = await api('/api/topology');
      if (snapshot && generation === ticket && ui.session.active) display(snapshot,true);
    } catch (error) {
      if (!page.hidden && generation === ticket) notify(error.message,true);
    } finally { restoring = false; }
  }
  $('topologyEdit').onclick = () => {
    const show = fields.hidden;
    if (!show) { targets.value = graph.targets; countTargets(); }
    edit(show);
    if (show) targets.focus();
  };
  targets.addEventListener('input',countTargets);
  form('topologyForm', () => {
    if (ui.busy || !ui.token) return;
    if (!targets.value.trim()) { targets.value = ''; edit(true); targets.reportValidity(); return; }
    const text = targets.value;
    withSshAccount(() => {
      if (page.hidden) return;
      generation++;
      return run('topology.query', {targets:text});
    });
  });
  $('topologyReset').onclick = () => scene?.reset();
  $('topologyMap').onclick = () => view(false);
  $('topologyList').onclick = () => view(true);
  return {sync:syncControls, clear, open, finish, redraw, reconcile};
})();
