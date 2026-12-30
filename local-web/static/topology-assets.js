'use strict';

// Both the peer list and unresolved observations can describe the same cage.
// Never count an LLDP-only neighbor or assume an empty SFP cage has a module.
function topologyAssets(panel, inspect, endpointName) {
  const badge = $('topologyAssetCount');
  const pageSize = 25;
  const order = new Intl.Collator('ko', {numeric:true, sensitivity:'base'});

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
    let unlisted = 0, unknown = 0;
    function collect(end,edge,issue) {
      const node = available.get(end?.node);
      if (!node || !end.port) return;
      const key = JSON.stringify([end.node,end.port]);
      if (end.optic_error) errors.add(key);
      const optic = end.optic;
      if (!optic || seen.has(key)) return;
      seen.add(key);
      const sku = topologyOpticId(optic.model).toUpperCase();
      if (sku) {
        models.set(sku,(models.get(sku) || 0) + 1);
        if (!end.hpe_spec) unlisted++;
      } else unknown++;
      const name = endpointName(end);
      const text = [name,node.ip,sku,optic.type,topologyOpticId(optic.serial)].join(' ').toLowerCase();
      records.push({end,edge,issue,sku,name,text,ip:node.ip});
    }
    for (const edge of graph.edges) {
      collect(edge.a,edge,null);
      collect(edge.b,edge,null);
    }
    for (const issue of graph.issues) collect(issue.endpoint,null,issue);
    records.sort((a,b) => order.compare(a.name,b.name) || order.compare(a.ip,b.ip));

    const gaps = [];
    if (failed) gaps.push('장비 실패 ' + failed + '대');
    if (incomplete) gaps.push('목록 불완전 ' + incomplete + '대');
    if (errors.size) gaps.push('상세 오류 ' + errors.size + '포트');
    const unavailable = !records.length && (!available.size || gaps.length);
    badge.textContent = unavailable ? '미확인' : String(records.length);
    const summary = elem('div',undefined,'asset-summary');
    summary.id = 'topologyAssetSummary';
    summary.append(elem('strong',unavailable ? '지빅 수 미확인' :
      '전체 조회에서 확인한 지빅 ' + records.length + '개'));
    if (records.length) {
      summary.append(elem('span','확인 모델 ' + models.size + '종'),
        elem('span','HPE 사양표 미등록 ' + unlisted + '개',unlisted ? 'one' : ''),
        elem('span','모델 미확인 ' + unknown + '개',unknown ? 'one' : ''));
    }
    if (gaps.length) summary.append(elem('span','일부 미확인 · ' + gaps.join(' · '),'one'));
    panel.append(summary);
    if (!records.length) return;

    const groups = [...models].sort(([a,n],[b,m]) => m - n || order.compare(a,b));
    if (groups.length) {
      const top = groups.slice(0,4).map(([sku,n]) => sku + ' ' + n + '개');
      if (groups.length > 4) top.push('외 ' + (groups.length - 4) + '종');
      summary.append(elem('span',top.join(' · '),'hint'));
    }
    const model = elem('select');
    model.id = 'topologyAssetModel';
    model.add(new Option('전체 모델 · ' + records.length + '개',''));
    if (unlisted) model.add(new Option('HPE 사양표 미등록 · ' + unlisted + '개','unlisted'));
    if (unknown) model.add(new Option('모델 미확인 · ' + unknown + '개','unknown'));
    for (const [sku,count] of groups) {
      model.add(new Option(sku + ' · ' + count + '개','model:' + sku));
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

    let page = 0, matches;
    function render(index) {
      page = index;
      const start = page * pageSize;
      const slice = matches.slice(start,start + pageSize);
      status.textContent = matches.length ?
        (start+1) + '–' + (start+slice.length) + ' / ' + matches.length + '개 · 포트를 선택하면 상세로 이동합니다.' :
        '검색 결과가 없습니다. 모델이나 검색어를 변경하세요.';
      prev.hidden = next.hidden = matches.length <= pageSize;
      prev.disabled = page === 0;
      next.disabled = start + slice.length >= matches.length;
      const rows = document.createDocumentFragment();
      for (const {end,name,ip,edge,issue,sku} of slice) {
        const optic = end.optic;
        const row = button('',()=>inspect(edge,issue));
        const port = elem('span',name);
        port.append(elem('small',ip + ' · ' + (end.link || '링크 미확인')));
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
      const words = search.value.trim().toLowerCase().split(/\s+/);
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
