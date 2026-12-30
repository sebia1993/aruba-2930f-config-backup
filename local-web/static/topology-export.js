'use strict';

// The WebGL canvas omits HTML labels and collapsed neighbours. Render a separate,
// logical link diagram from the same filtered snapshot, even in list-only mode.
window.topologyExport = (() => {
  const states = {both:'양쪽 확인', one:'한쪽 확인', conflict:'정보 불일치'};
  const tones = {both:'#08725e', one:'#875300', conflict:'#a42f45'};
  const title = '네트워크 구성도 · 논리 연결';
  const note = 'LLDP 확인은 링크 상태와 다릅니다. 실제 위치와 케이블 등급·길이는 미확인입니다.';
  const pngLimit = 64; // Keep the bitmap under 8,192 px per side and 11 megapixels.
  let read, pending, status;

  function caption({graph, visible}) {
    return new Date(graph.observedAt).toLocaleString('ko-KR') +
      '  수동 조회   ·   연결 ' + visible.edges.length + ' / ' + graph.edges.length + '개';
  }

  function endpoint(nodes, end) {
    const node = nodes.get(end.node);
    const label = node.name || node.ip || '장비 미확인';
    const lines = [
      label + '  ·  ' + (end.port || '포트 미확인'),
      [node.ip !== label && node.ip, end.link || '링크 미확인', end.speed, end.optic?.model]
        .filter(Boolean).join('  ·  ')
    ];
    if (end.hpe_spec) lines.push('HPE 모델 사양 · ' + end.hpe_spec);
    const value = v => v == null || v === '' ? '미확인' : v;
    if (end.optic || end.medium === 'fiber') {
      lines.push('TX ' + value(end.optic?.tx) + '    RX ' + value(end.optic?.rx));
    } else if (node.external) lines.push('LLDP 이웃 · 직접 조회 안 함');
    if (end.optic_error || node.error) lines.push(end.optic_error || node.error);
    return lines;
  }

  async function printReport(view, nodes) {
    const report = elem('section');
    report.id = 'topologyPrint';
    const table = elem('table'), header = table.createTHead().insertRow(), rows = table.createTBody();
    for (const label of ['포트 A','LLDP 및 진단 근거','포트 B']) {
      const cell = elem('th', label);
      cell.scope = 'col';
      header.append(cell);
    }
    for (const edge of view.visible.edges) {
      const row = rows.insertRow();
      const middle = [edge.label + ' · ' + states[edge.state], edge.reason];
      for (const f of edge.findings || []) {
        if (f.code === 'lldp' && f.message === edge.reason) continue;
        const level = f.recent ? '최근 이력' : f.level === 'alarm' ? '경보' : '주의';
        middle.push([f.side?.toUpperCase(),level,f.message].filter(Boolean).join(' · '));
      }
      for (const [first,...rest] of [endpoint(nodes,edge.a), middle, endpoint(nodes,edge.b)]) {
        const cell = row.insertCell();
        cell.append(elem('b', first));
        for (const line of rest) cell.append(elem('div', line));
      }
    }
    report.append(elem('h1',title), elem('p',caption(view)), elem('p',note), table);
    if (!await current(view)) return;
    document.body.append(report);
    try { window.print(); }
    finally { report.remove(); }
  }

  async function diagram(view, nodes) {
    const edges = view.visible.edges;
    const canvas = elem('canvas');
    canvas.width = 1320;
    canvas.height = 158 + edges.length * 124;
    try {
      const ctx = canvas.getContext('2d');
      if (!ctx) throw new Error('PNG를 만들 수 없습니다. 인쇄·PDF 또는 Excel을 이용하세요.');
      const ink = '#122e40', muted = '#455e70';
      function text(value,x,y,width,size,color,bold=false) {
        ctx.font = (bold ? 'bold ' : '') + size + 'px "Segoe UI","Malgun Gothic",sans-serif';
        ctx.fillStyle = color;
        ctx.fillText(value,x,y,width);
      }
      ctx.fillStyle = '#fff';
      ctx.fillRect(0,0,canvas.width,canvas.height);
      text(title,36,54,690,32,ink,true);
      text(caption(view),760,52,524,18,muted);
      text(note,36,92,1220,18,muted);
      edges.forEach((edge,i) => {
        const y = 122 + i*124, tone = tones[edge.state];
        for (const [x,end] of [[36,edge.a],[824,edge.b]]) {
          ctx.fillStyle = '#eef4f7';
          ctx.beginPath();
          ctx.roundRect(x,y,460,110,14);
          ctx.fill();
          const lines = endpoint(nodes,end);
          const step = lines.length > 4 ? 20 : 24;
          lines.forEach((line,j) => text(line,x+18,y+62+(j-(lines.length-1)/2)*step,
            424,j ? 17 : 21,j ? muted : ink,!j));
        }
        ctx.save();
        ctx.strokeStyle = tone;
        ctx.lineWidth = 3;
        ctx.setLineDash(edge.state === 'both' ? [] : edge.state === 'one' ? [10,7] : [3,5]);
        ctx.beginPath();
        ctx.moveTo(496,y+55);
        ctx.lineTo(824,y+55);
        ctx.stroke();
        ctx.textAlign = 'center';
        text(edge.label,660,y+36,290,20,ink,true);
        const count = edge.findings?.length;
        text('LLDP ' + states[edge.state] + (count ? '  ·  진단 ' + count + '건' : ''),
          660,y+86,300,18,tone,true);
        ctx.restore();
      });
      const image = await new Promise(resolve => canvas.toBlob(resolve,'image/png'));
      if (!image) throw new Error('PNG를 만들지 못했습니다. 연결 범위를 줄여 주세요.');
      return image;
    } finally { canvas.width = canvas.height = 0; }
  }

  async function workbook({graph, visible}, signal) {
    const response = await fetch('/api/topology/export', {
      method:'POST', credentials:'same-origin', signal,
      headers:{'Content-Type':'application/json', 'X-Local-Token':ui.token},
      body:JSON.stringify({jobId:graph.jobId, edgeIds:visible.edges.map(edge => edge.id)})
    });
    if (!response.ok) throw new Error('Excel을 만들지 못했습니다. 현재 세션과 조회 결과를 확인하세요.');
    return response.blob();
  }

  function sync(message = '') {
    const {graph,visible} = read();
    if (pending && (pending.graph !== graph || pending.visible !== visible)) {
      pending.controller.abort();
      pending = null;
    }
    status.textContent = message;
    const count = visible?.edges.length || 0;
    const disabled = !graph?.jobId || !count || !!pending || !ui.session.active;
    $('topologyPng').disabled = $('topologyPdf').disabled = $('topologyExcel').disabled = disabled;
  }

  // The local monitor reads server state without querying a switch. A different tab
  // may close the session or replace the snapshot between polls, even for the same user.
  async function current(request) {
    if (pending !== request || !ui.session.active) return false;
    const state = await api('/api/monitor',undefined,undefined,10000);
    if (pending !== request || !ui.session.active) return false;
    if (state.session?.active && state.topologyJobId === request.graph.jobId) return true;
    window.topologyTools.reconcile(null);
    window.powerMonitoring.wake();
    notify('세션 또는 조회 결과가 변경되어 내보내기를 취소했습니다.',true);
    return false;
  }

  async function save(format) {
    const view = read();
    if (!view.graph?.jobId || !view.visible?.edges.length || pending || !ui.session.active) return;
    if (format === 'png' && view.visible.edges.length > pngLimit) {
      status.textContent = 'PNG 한 장에는 연결 64개까지 담을 수 있습니다. 필터를 좁히거나 인쇄·PDF 또는 Excel을 이용하세요.';
      return;
    }
    const focus = document.activeElement;
    const request = {...view,controller:new AbortController()};
    pending = request;
    let message = '';
    sync(format === 'pdf' ? '' : '내보낼 파일을 준비하고 있습니다.');
    try {
      if (format !== 'xlsx' && !await current(request)) return;
      const nodes = new Map(view.visible.nodes.map(node => [node.id,node]));
      if (format === 'pdf') return await printReport(request,nodes);
      const blob = format === 'png' ? await diagram(view,nodes)
        : await workbook(view,request.controller.signal);
      if (!await current(request)) return;
      const a = elem('a');
      a.download = 'topology-' + view.graph.observedAt.replace(/[^0-9]/g,'').slice(0,14) + 'Z.' + format;
      const url = URL.createObjectURL(blob);
      a.href = url;
      try { a.click(); }
      finally { setTimeout(() => URL.revokeObjectURL(url),1000); }
    } catch (error) {
      message = error instanceof TypeError ? '내보내기에 실패했습니다. 연결과 세션을 확인하세요.' :
        error.message || '내보내기를 완료하지 못했습니다.';
    } finally {
      if (pending === request) {
        pending = null;
        sync(message);
        if (document.activeElement === document.body) focus?.focus({preventScroll:true});
      }
    }
  }

  function bind(currentView) {
    read = currentView;
    if (!status) {
      status = elem('p',undefined,'topo-export-status');
      status.setAttribute('role','status');
      $('topologyExports').append(status);
    }
    $('topologyPng').onclick = () => save('png');
    $('topologyPdf').onclick = () => save('pdf');
    $('topologyExcel').onclick = () => save('xlsx');
    sync();
  }
  return {bind,sync};
})();
