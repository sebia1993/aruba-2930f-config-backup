'use strict';

// Only submitting the form requests device I/O. Every view below uses a single snapshot.
window.topologyTools = (() => {
  const page = $('topology'), targets = $('topologyTargets'), fields = $('topologyFields');
  const map = $('topologyMapWrap'), table = $('topologyTable'), detail = $('topologyDetail');
  const time = $('topologyTime'), intro = time.textContent;
  const labels = {both:'양쪽 확인', one:'한쪽 확인', conflict:'정보 불일치'};
  const kinds = {switch:'스위치', ap:'AP', endpoint:'단말'};
  const media = {fiber:'광', copper:'구리선', dac:'DAC', unknown:'매체 미확인'};
  const filters = ['topologySearch','topologyKind','topologyMedium','topologyState'].map($);
  const expanded = new Set(), filterExpanded = new Set(), index = new Map();
  let visible = null;
  let graph = null, nodes = new Map(), edges = new Map(), incident = new Map();
  let selectedNode = null, selectedEdge = null, scene = null, loading = false;
  let useList = false, unavailable = false, generation = 0, restoring = false;
  let listRendered = false, unobserved = false;

  const duplicateNames = new Set();
  const review = topologyReview({
    redraw, filter:filterResults, endpointName, nodeName,
    inspect(edge,issue,finding) {
      if (issue || !visible.edges.includes(edge)) {
        resetFilters();
        filterResults();
      }
      if (issue) showIssue(issue);
      else showEdge(edge.id,finding);
      $('topologyInspector').focus();
    }
  });
  window.topologyExport.bind(() => ({graph,visible}));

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
    scene = visible = graph = null;
    review.clear();
    window.topologyExport.sync();
    selectedNode = selectedEdge = null;
    index.clear(); filterExpanded.clear(); resetFilters();
    $('topologyMatches').textContent = '';
    $('topologyPosition').textContent = '';
    duplicateNames.clear();
    nodes.clear(); edges.clear(); incident.clear(); expanded.clear();
    table.replaceChildren(); detail.replaceChildren();
    $('topologyIssues').ontoggle = null;
    $('topologyIssues').lastElementChild.replaceChildren();
    $('topologySummary').replaceChildren();
    $('topologyResults').hidden = true;
    time.textContent = intro;
    edit(true);
  }
  function nodeName(id,includeAddress=false) {
    const node = nodes.get(id);
    const name = node?.name || node?.ip || '장비 미확인';
    if (!duplicateNames.has(name)) {
      return includeAddress===true && node?.ip && node.ip!==name ? name+' · '+node.ip : name;
    }
    const identity = node.ip && node.ip!==name ? node.ip : node.chassis_id || id;
    return name+' ('+identity+')';
  }
  function endpointName(end) {
    return nodeName(end.node) + ' · ' + (end.port || '포트 미확인');
  }
  function linkInfo(end) {
    return [end.link || '링크 미확인', end.speed, end.interface_type || media[end.medium]].filter(Boolean).join(' · ');
  }
  // A missing measurement must not borrow the module data of the other end.
  function portFacts(end) {
    const node = nodes.get(end.node), optic = end.optic;
    return {
      '장비': nodeName(end.node),
      '관리 IP': node?.ip,
      '입력 위치': review.location(end.node),
      '포트': end.port || '미확인',
      'LLDP 포트 ID': end.port_id === end.port ? '' : end.port_id,
      '링크': end.link || '미확인',
      '속도': end.speed,
      '인터페이스': end.interface_type || media[end.medium],
      '지빅': optic ? [optic.type,topologyOpticId(optic.model)].filter(Boolean).join(' · ') || '종류 미확인'
        : end.medium === 'copper' ? '' : '미확인',
      'HPE 모델 사양': end.hpe_spec?.replace(' nm','\u00a0nm'),
      '파장': optic?.wavelength,
      '커넥터': optic?.connector,
      '지원 매체': optic || end.medium === 'fiber' ? optic?.media || '미확인' : '',
      '지원 거리': optic?.distance,
      '송신 TX': optic?.tx,
      '수신 RX': optic?.rx,
      'TX 기준': review.thresholds(optic?.limits?.tx),
      'RX 기준': review.thresholds(optic?.limits?.rx),
      '일련번호': topologyOpticId(optic?.serial),
      '조회 안내': end.optic_error || node?.error || (node?.external ? 'LLDP 이웃 · 직접 조회 안 함' : '')
    };
  }

  function comparison(a,b) {
    const grid = elem('table',undefined,'topo-compare');
    grid.setAttribute('aria-label', b ? '양쪽 포트 및 지빅 비교' : '포트 상세');
    const columns = b ? [portFacts(a),portFacts(b)] : [portFacts(a)];
    const head = grid.createTHead().insertRow(), body = grid.createTBody();
    for (const name of b ? ['항목','포트 A','포트 B'] : ['항목','확인 결과']) {
      const th = elem('th',name);
      th.scope = 'col';
      head.append(th);
    }
    const missing = value => value == null || value === '';
    for (const key of Object.keys(columns[0])) {
      if (columns.every(col => missing(col[key]))) continue;
      const row = body.insertRow();
      if (key === 'HPE 모델 사양') row.className = 'topo-spec';
      const title = elem('th',key);
      title.scope = 'row';
      row.append(title);
      for (const col of columns) {
        const cell = row.insertCell(), value = col[key];
        if (missing(value) || value === '미확인') {
          cell.textContent = key === '조회 안내' ? '—' : '미확인';
          cell.className = 'topo-missing';
        } else {
          cell.textContent = value;
          if (key === '조회 안내') cell.className = 'one';
        }
      }
    }
    return grid;
  }

  function heading(text, status, color) {
    $('topologyInspector').scrollTop = 0;
    const header = elem('div', undefined, 'topo-detail-title');
    header.append(elem('h2', text), elem('strong', status, color));
    detail.replaceChildren(header);
    $('topologyInspectorTitle').textContent = selectedEdge ? '연결 상세' : '장비 상세';
    $('topologyBrowse').hidden = !selectedEdge;
  }

  function showEdge(id,finding) {
    const edge = edges.get(id);
    if (!edge) return;
    selectedEdge = id; selectedNode = null;
    if (nodes.get(edge.b.node)?.kind !== 'switch') openParents().add(edge.a.node);
    heading(edge.label, labels[edge.state], edge.state);
    const position = visible.edges.indexOf(edge);
    $('topologyPosition').textContent = (position+1) + ' / ' + visible.edges.length;
    $('topologyPrev').disabled = position <= 0;
    $('topologyNext').disabled = position === visible.edges.length - 1;
    detail.append(elem('p', edge.reason, 'topo-reason'));
    review.evidence(detail,edge);
    topologyOpticDetail(detail,edge,endpointName,finding);
    detail.append(comparison(edge.a,edge.b));
    if (edge.a.optic || edge.b.optic) detail.append(elem('p',
      '지원 매체와 거리는 지빅 사양입니다. 설치된 케이블의 실제 등급과 길이는 미확인입니다.', 'hint'));
    selectionChanged();
  }

  function step(direction) {
    const pos = visible.edges.indexOf(edges.get(selectedEdge));
    const next = visible.edges[pos+direction];
    if (next) showEdge(next.id);
    if (document.activeElement === document.body) {
      $(direction > 0 ? 'topologyPrev' : 'topologyNext').focus({preventScroll:true});
    }
  }

  function openParents() {
    return visible === graph ? expanded : filterExpanded;
  }

  function searchText(edge) {
    const text = [edge.label];
    for (const end of [edge.a,edge.b]) {
      const node = nodes.get(end.node);
      text.push(node?.name, node?.ip, node?.model, node?.chassis_id, end.port, end.port_id,
        end.interface_type, end.speed, end.optic?.model, end.optic?.type, end.optic?.serial);
    }
    return text.join(' ').toLowerCase();
  }

  function matchMedium(edge, medium) {
    const ends = [edge.a.medium, edge.b.medium];
    if (medium === 'unknown') return ends.every(value => !value || value === 'unknown');
    return !medium || ends.includes(medium);
  }

  function resetFilters() {
    review.resetScope();
    for (const field of filters) field.value = '';
    $('topologyMore').textContent = '필터';
  }

  function filterResults() {
    if (!graph) return;
    const [query,kind,medium,status] = filters.map(field => field.value.trim().toLowerCase());
    const requested = !!(query || kind || medium || status || review.scope());
    const selected = [kind,medium,status].filter(Boolean).length;
    $('topologyMore').textContent = selected ? '필터 ' + selected : '필터';
    const active = graph.edges.length > 0 && requested;
    visible = graph;
    filterExpanded.clear();
    if (active) {
      const words = query.split(/\s+/);
      const matches = (review.scope() || graph.edges).filter(edge =>
        (!kind || nodes.get(edge.b.node)?.kind === kind) &&
        (!status || edge.state === status) && matchMedium(edge,medium) &&
        words.every(word => index.get(edge.id).includes(word)));
      const ids = new Set();
      for (const edge of matches) {
        ids.add(edge.a.node);
        ids.add(edge.b.node);
        if (nodes.get(edge.b.node)?.kind !== 'switch') filterExpanded.add(edge.a.node);
      }
      visible = {edges:matches, nodes:graph.nodes.filter(n => ids.has(n.id))};
    }
    const count = visible.edges.length;
    $('topologyMatches').textContent = unobserved ? '연결 수 미확인' : '연결 ' + count + ' / ' + graph.edges.length + '개';
    $('topologyClear').disabled = !requested;
    const empty = active && !count;
    $('topologyEmpty').hidden = !empty;
    $('topologyWorkspace').hidden = empty;
    $('topologyJumpDetail').disabled = empty;
    listRendered = false;
    table.replaceChildren();
    const current = edges.get(selectedEdge);
    const next = visible.edges.includes(current) ? current :
      visible.edges.find(e => nodes.get(e.b.node)?.kind === 'switch') || visible.edges[0];
    if (next) showEdge(next.id);
    else {
      selectedEdge = selectedNode = null;
      heading('장비 연결 현황', unobserved ? '연결 수 미확인' : '확인된 연결 없음', 'one');
      detail.append(elem('p', unobserved ? 'LLDP를 확인한 포트가 없습니다. 아래 확인 필요 항목에서 조회 실패 사유를 확인하세요.' :
        '스위치를 선택하면 장비별 조회 결과를 볼 수 있습니다.', 'hint'));
    }
    view(useList);
    window.topologyExport.sync();
  }

  function showNode(id, toggle=false) {
    const node = nodes.get(id);
    if (!node) return;
    selectedNode = id; selectedEdge = null;
    const links = visible === graph ? incident.get(id) || [] :
      visible.edges.filter(e => e.a.node === id || e.b.node === id);
    const children = links.filter(e => e.a.node === id && nodes.get(e.b.node)?.kind !== 'switch');
    if (toggle && node.kind === 'switch' && children.length) {
      const parents = openParents();
      if (parents.has(id)) parents.delete(id); else parents.add(id);
    }
    heading(nodeName(id), node.error ? '조회 실패' : kinds[node.kind], node.error ? 'conflict' : 'both');
    detail.append(elem('p', [node.name !== node.ip && node.ip, node.model,
      node.chassis_id && 'Chassis ID ' + node.chassis_id, node.external && 'LLDP 이웃 · 직접 조회 안 함'
    ].filter(Boolean).join(' · '), 'hint'));
    if (review.location(id)) detail.append(elem('p','입력 위치 · ' + review.location(id),'hint'));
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
      const arrow = e.state === 'both' ? ' ↔ ' : here === e.a ? ' → ' : ' ← ';
      const pick = button('', () => {
        showEdge(e.id);
        $('topologyInspector').focus({preventScroll:true});
      });
      pick.append(elem('b', (here.port || '?') + arrow + endpointName(peer)),
        elem('span', e.label), elem('strong', labels[e.state], e.state));
      group.append(pick);
    }
    if (links.length) {
      if (visible !== graph) detail.append(elem('p', '검색 조건에 맞는 연결만 표시합니다.', 'hint'));
      detail.append(group);
    }
    else if (!node.error) detail.append(elem('p', visible === graph ? '확인된 연결이 없습니다.' :
      '현재 검색 조건에 맞는 연결이 없습니다.', 'hint'));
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
    for (const n of visible.nodes) {
      if (n.kind === 'switch') group.append(button(nodeName(n.id) + (n.error ? ' · 조회 실패' : ''),
        () => showNode(n.id), n.error ? 'conflict' : ''));
    }
    table.replaceChildren(group);
    if (!visible.edges.length) {
      table.append(elem('p', unobserved ? 'LLDP 조회 실패로 연결 수를 알 수 없습니다.' :
        '확인된 연결이 없습니다. 장비별 조회 결과를 확인하세요.', 'empty'));
    } else {
      const grid = elem('table'), head = grid.createTHead().insertRow(), body = grid.createTBody();
      for (const text of ['포트 A', '포트 B', '종류', 'LLDP 확인']) head.append(elem('th', text));
      for (const e of visible.edges) {
        const row = body.insertRow();
        row.dataset.edge = e.id;
        row.toggleAttribute('data-current', e.id === selectedEdge);
        for (const end of [e.a,e.b]) {
          const cell = row.insertCell();
          cell.append(elem('b', endpointName(end)), elem('small', linkInfo(end)));
        }
        const label = row.insertCell();
        label.textContent = e.label;
        if (e.findings?.length) {
          const current=e.findings.filter(f=>!f.recent).length;
          if (current) label.append(elem('small','점검 단서 ' + current,'one'));
          if (current<e.findings.length) label.append(elem('small','최근 이력 ' + (e.findings.length-current)));
        }
        if (review.isFalling(e.id)) label.append(elem('small','↘ 수신 저하','topo-falling'));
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
    review.evidence(detail,item);
    if (item.endpoint) topologyOpticDetail(detail,item,endpointName);
    if (item.endpoint) detail.append(comparison(item.endpoint));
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
    const jump = $('topologyIssueJump');
    jump.hidden = panel.hidden;
    jump.textContent = '확인 필요 ' + entries.length + '건';
    panel.open = !graph.edges.length;
    panel.firstElementChild.textContent = '장비 및 포트 확인 필요 · ' + entries.length + '건';
    list.replaceChildren();
    const draw = () => {
      if (!panel.open || list.childElementCount) return;
      const fragment = document.createDocumentFragment();
      for (const [name,reason,fn] of entries) {
        const pick = button('', () => {
          // An issue may concern a device outside the filtered links.
          if ($('topologyWorkspace').hidden) {
            $('topologyWorkspace').hidden = false;
            map.hidden = table.hidden = true;
          }
          fn();
          $('topologyInspector').focus();
        });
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
    if (!visible?.nodes.length || page.hidden || useList || loading || unavailable) return;
    try {
      if (!scene) {
        loading = true;
        const {createScene} = await import('/static/topology-scene.js');
        if (!visible?.nodes.length || page.hidden || useList) return;
        scene = createScene($('topologyScene'), {
          onNode:id => showNode(id,true), onEdge:showEdge, onError:fallback, onMove:review.move,
          nodeName, isFalling:review.isFalling
        });
      }
      scene.update(visible, {expanded:[...openParents()], selectedNode, selectedEdge,
        theme:document.documentElement.dataset.theme, ...review.layout()});
    } catch { fallback(); }
    finally { loading = false; }
  }
  function view(list) {
    useList = list || unavailable;
    $('topologyMap').disabled = unavailable;
    $('topologyMap').setAttribute('aria-pressed', String(!useList));
    $('topologyList').setAttribute('aria-pressed', String(useList));
    $('topologyFallback').hidden = !unavailable;
    table.hidden = !useList || !visible.nodes.length;
    map.hidden = useList || !visible.nodes.length;
    if (useList) renderList();
    else redraw();
  }
  function display(result, restore=false) {
    generation++;
    graph = result; listRendered = false;
    nodes = new Map(graph.nodes.map(n => [n.id,n]));
    duplicateNames.clear();
    const seen = new Set();
    for (const node of graph.nodes) {
      const name = node.name || node.ip || '장비 미확인';
      if (seen.has(name)) duplicateNames.add(name);
      seen.add(name);
    }
    edges = new Map(graph.edges.map(e => [e.id,e]));
    incident = new Map(graph.nodes.map(n => [n.id,[]]));
    index.clear();
    for (const e of graph.edges) {
      index.set(e.id, searchText(e));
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
    const direct = switches.filter(n => !n.external);
    const failed = direct.filter(n => n.error).length;
    const total = direct.reduce((sum,n) => sum + (n.error ? 0 : n.lldp_total), 0);
    const read = direct.reduce((sum,n) => sum + (n.error ? 0 : n.lldp_read), 0);
    unobserved = !graph.edges.length && !read;
    const targetsLabel = elem('b', '조회 대상 ' + direct.length + '대');
    const discovered = switches.length - direct.length;
    summary.replaceChildren(targetsLabel);
    if (failed) summary.append(elem('span','실패 ' + failed + '대','conflict'));
    if (total > read) {
      summary.append(elem('span','LLDP 조회 성공 ' + read + ' / ' + total + '포트 · 미확인 ' +
        (total - read) + '포트', read ? 'one' : 'conflict'));
    }
    if (discovered) summary.append(elem('span','외부 스위치 ' + discovered + '대'));
    summary.append(elem('span',unobserved ? '스위치 간 LLDP 미확인' : '스위치 간 LLDP','topo-scope'));
    if (!unobserved) {
      for (const [key, label] of Object.entries(labels)) {
        summary.append(elem('span', label + ' ' + links.filter(e => e.state === key).length, 'topo-key ' + key));
      }
    }
    $('topologyResults').hidden = false;
    issues();
    review.display(graph,nodes,edges);
    filterResults();
  }
  function finish(result, cancelled) {
    if (cancelled || !result?.nodes) {
      notify(cancelled ? '구성도 조회를 취소했습니다.' : '구성도 조회 결과가 없습니다.', !cancelled);
      return;
    }
    display(result);
    const failures = result.nodes.filter(n => n.error).length;
    const count = result.nodes.filter(n => !n.external).length;
    const incomplete = result.nodes.some(n => !n.external && n.lldp_read < n.lldp_total);
    const note = unobserved ? ' · LLDP 미확인' : incomplete ? ' · 일부 포트 LLDP 미확인' : '';
    notify('구성도 조회 완료 · 대상 ' + count + '대' + (failures ? ' · 조회 실패 ' + failures + '대' : '') + note,
      unobserved);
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
  filters[0].addEventListener('input', filterResults);
  for (const field of filters.slice(1)) field.addEventListener('change', filterResults);
  $('topologyMore').onclick = event => {
    const toggle = event.currentTarget;
    toggle.setAttribute('aria-expanded', String(toggle.getAttribute('aria-expanded') !== 'true'));
  };
  $('topologyClear').onclick = () => {
    resetFilters();
    filterResults();
    filters[0].focus({preventScroll:true});
  };
  $('topologyIssueJump').onclick = () => {
    const panel = $('topologyIssues');
    panel.open = true;
    panel.firstElementChild.focus();
    panel.scrollIntoView({block:'nearest'});
  };
  $('topologyNext').onclick = () => step(1);
  $('topologyPrev').onclick = () => step(-1);
  $('topologyJumpDetail').onclick = () => $('topologyInspector').focus();
  $('topologyBack').onclick = () => filters[0].focus();
  $('topologyReset').onclick = () => scene?.reset();
  $('topologyMap').onclick = () => view(false);
  $('topologyList').onclick = () => view(true);
  return {sync:syncControls, clear, open, finish, redraw, reconcile};
})();
