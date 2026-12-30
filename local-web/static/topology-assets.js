'use strict';

// Both the peer list and unresolved observations can describe the same cage.
// Never count an LLDP-only neighbor or assume an empty SFP cage has a module.
function topologyAssets(panel, inspect, endpointName) {
  const badge = $('topologyAssetCount');
  const pageSize = 25;
  const order = new Intl.Collator('ko', {numeric:true, sensitivity:'base'});

  // Match only complete unicast MAC addresses in the LLDP formats accepted
  // by topology_graph. Opaque chassis identifiers can flag a possible alias
  // but must not establish that two observations describe the same switch.
  function chassisMac(id) {
    if (!/^(?:[\da-f]{12}|[\da-f]{6}-[\da-f]{6}|(?:[\da-f]{4}\.){2}[\da-f]{4}|(?:[\da-f]{2}[-: ]){5}[\da-f]{2})$/i.test(id)) return '';
    const mac = id.replace(/[-:. ]/g,'').toLowerCase();
    return mac !== '000000000000' && !(parseInt(mac.slice(0,2),16) & 1) ? mac : '';
  }

  function clear() {
    panel.replaceChildren();
    badge.textContent = '';
  }

  function display(graph) {
    clear();
    const devices = graph.nodes.filter(n => !n.external && n.kind === 'switch');
    const available = new Map(devices.filter(n => !n.error).map(n => [n.id,n]));
    const failed = devices.length - available.size;
    const incomplete = devices.filter(n => !n.error &&
      n.warnings?.some(w => w.includes('지빅 목록'))).length;
    const seen = new Set(), errors = new Set(), models = new Map(), records = [];
    const slots = new Map();
    let unlisted = 0, unknown = 0, merged = 0, uncertain = 0;
    function collect(end,edge,issue) {
      const node = available.get(end?.node);
      if (!node || !end.port) return;
      const key = JSON.stringify([end.node,end.port]);
      if (end.optic_error) errors.add(key);
      const optic = end.optic;
      if (!optic || seen.has(key)) return;
      seen.add(key);
      const sku = topologyOpticId(optic.model).toUpperCase();
      const serial = topologyOpticId(optic.serial);
      const name = endpointName(end);
      const text = [name,node.ip,sku,optic.type,serial].join(' ').toLowerCase();
      const chassis = topologyOpticId(node.chassis_id);
      const kind = (node.chassis_type || '').replace(/[- _]/g,'').toLowerCase();
      const mac = !kind || kind==='mac' || kind==='macaddress' ? chassisMac(chassis) : '';
      const slot = JSON.stringify([mac ? 'mac' : chassis ? 'id' : 'ip',
        mac || chassis || node.id, end.port.toUpperCase()]);
      if (!slots.has(slot)) slots.set(slot,[]);
      slots.get(slot).push({end,edge,issue,sku,serial,name,text,ip:node.ip,mac});
    }
    function add(sources,ambiguous=false) {
      const {sku,end} = sources[0];
      if (sku) {
        models.set(sku,(models.get(sku) || 0) + 1);
        if (!end.hpe_spec) unlisted++;
      } else unknown++;
      records.push({sources,ambiguous,sku,end,text:sources.map(s=>s.text).join(' ')});
    }
    for (const edge of graph.edges) {
      collect(edge.a,edge,null);
      collect(edge.b,edge,null);
    }
    for (const issue of graph.issues) collect(issue.endpoint,null,issue);
    for (const sources of slots.values()) {
      const first = sources[0];
      if (sources.length === 1) add(sources);
      else if (first.mac && first.sku && first.serial && sources.every(s =>
        s.mac === first.mac && !s.end.optic_error && s.sku === first.sku && s.serial === first.serial)) {
        merged++;
        add(sources);
      } else {
        uncertain++;
        for (const source of sources) add([source],true);
      }
    }
    records.sort((left,right) => {
      const a = left.sources[0], b = right.sources[0];
      return order.compare(a.name,b.name) || order.compare(a.ip,b.ip);
    });

    const gaps = [];
    if (failed) gaps.push('장비 실패 ' + failed + '대');
    if (incomplete) gaps.push('목록 불완전 ' + incomplete + '대');
    if (errors.size) gaps.push('상세 오류 ' + errors.size + '포트');
    const unavailable = uncertain > 0 || (!records.length && (!available.size || gaps.length));
    const unit = uncertain ? '건' : '개';
    badge.textContent = unavailable ? '미확인' : String(records.length);
    const summary = elem('div',undefined,'asset-summary');
    summary.id = 'topologyAssetSummary';
    summary.append(elem('strong',unavailable ? '지빅 수 미확인' :
      '전체 조회에서 확인한 지빅 ' + records.length + '개'));
    if (merged) summary.append(elem('span','여러 관리 주소에서 확인한 ' + merged + '개 포트는 한 번씩 집계했습니다.'));
    if (uncertain) summary.append(elem('span','중복 확인 필요 ' + uncertain +
      '포트 · 수량을 확정할 수 없어 관측 건수로 표시합니다.','one'));
    if (records.length) {
      summary.append(elem('span','확인 모델 ' + models.size + '종'),
        elem('span','HPE 사양표 미등록 ' + unlisted + unit,unlisted ? 'one' : ''),
        elem('span','모델 미확인 ' + unknown + unit,unknown ? 'one' : ''));
    }
    if (gaps.length) summary.append(elem('span','일부 미확인 · ' + gaps.join(' · '),'one'));
    panel.append(summary);
    if (!records.length) return;

    const groups = [...models].sort(([a,n],[b,m]) => m - n || order.compare(a,b));
    if (groups.length) {
      const top = groups.slice(0,4).map(([sku,n]) => sku + ' ' + n + unit);
      if (groups.length > 4) top.push('외 ' + (groups.length - 4) + '종');
      summary.append(elem('span',top.join(' · '),'hint'));
    }
    const model = elem('select');
    model.id = 'topologyAssetModel';
    model.add(new Option('전체 모델 · ' + records.length + unit,''));
    if (unlisted) model.add(new Option('HPE 사양표 미등록 · ' + unlisted + unit,'unlisted'));
    if (unknown) model.add(new Option('모델 미확인 · ' + unknown + unit,'unknown'));
    for (const [sku,count] of groups) {
      model.add(new Option(sku + ' · ' + count + unit,'model:' + sku));
    }
    const search = elem('input');
    search.id = 'topologyAssetSearch';
    search.type = 'search';
    search.autocomplete = 'off';
    search.placeholder = '장비명, IP, 포트, 모델, 일련번호';
    const controls = elem('div',undefined,'topo-line');
    const selectLabel = elem('label','모델별 수량'), searchLabel = elem('label','지빅 검색');
    selectLabel.append(model);
    searchLabel.append(search);
    controls.append(selectLabel,searchLabel);

    const list = elem('div');
    list.id = 'topologyAssetList';
    const pager = elem('div',undefined,'asset-page');
    const status = elem('span',undefined,'hint');
    status.setAttribute('role','status');
    const prev = button('이전 페이지',()=>render(page-1));
    const next = button('다음 페이지',()=>render(page+1));
    pager.append(status,prev,next);
    panel.append(controls,pager,list);

    let page = 0, matches, words;
    function render(index) {
      page = index;
      const start = page * pageSize;
      const slice = matches.slice(start,start + pageSize);
      status.textContent = matches.length ?
        (start+1) + '–' + (start+slice.length) + ' / ' + matches.length + unit + ' · 포트를 선택하면 상세로 이동합니다.' :
        '검색 결과가 없습니다. 모델이나 검색어를 변경하세요.';
      prev.hidden = next.hidden = matches.length <= pageSize;
      prev.disabled = page === 0;
      next.disabled = start + slice.length >= matches.length;
      const rows = document.createDocumentFragment();
      for (const {sources,ambiguous,sku} of slice) {
        // If a management address is searched, open that observation's detail.
        const selected = sources.find(s=>words.includes(s.ip)) ||
          sources.find(s=>words.every(w=>s.text.includes(w))) || sources[0];
        const {end,name,ip,edge,issue} = selected;
        const optic = end.optic;
        const row = button('',()=>inspect(edge,issue));
        const port = elem('span',name);
        port.append(elem('small',(name.includes(ip) ? '' : ip + ' · ') + (end.link || '링크 미확인')));
        for (const source of sources) {
          if (source !== selected) port.append(elem('small','추가 주소 ' + source.ip));
        }
        if (ambiguous) port.append(elem('small','중복 확인 필요','one'));
        const part = elem('span',sku || '모델 미확인');
        part.append(elem('small',optic.type || '규격 미확인'));
        const serial = elem('span','일련번호');
        serial.append(elem('small',topologyOpticId(optic.serial) || '미확인'));
        const source = elem('span',end.hpe_spec ? 'HPE · ' + end.hpe_spec : (sku ? 'HPE 사양표 미등록' : '사양 대조 보류'),
          end.hpe_spec ? 'both' : 'one');
        if (end.optic_error) source.append(elem('small',end.optic_error,'one'));
        row.append(port,part,serial,source);
        rows.append(row);
      }
      list.replaceChildren(rows);
      list.scrollTop = 0;
    }
    function filter() {
      words = search.value.trim().toLowerCase().split(/\s+/);
      const selection = model.value;
      matches = records.filter(r => {
        if (selection === 'unlisted') {
          if (!r.sku || r.end.hpe_spec) return false;
        } else if (selection === 'unknown') {
          if (r.sku) return false;
        } else if (selection && selection !== 'model:' + r.sku) return false;
        return words.every(word=>r.text.includes(word));
      });
      render(0);
    }
    search.oninput = model.onchange = filter;
    filter();
  }
  return {display,clear};
}
