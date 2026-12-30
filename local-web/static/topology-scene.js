// The same orthographic projection drives the WebGL hardware and the accessible
// HTML labels. Cable paths sit behind the models and keep their width on zoom.
import {
  BoxGeometry, BufferAttribute, Color, CylinderGeometry, DirectionalLight,
  HemisphereLight, InstancedMesh, Matrix4, MeshLambertMaterial, OrbitControls,
  OrthographicCamera, Scene, Vector3, WebGLRenderer, mergeGeometries,
} from './three.min.js';

const STATES = {both: '양쪽 확인', one: '한쪽 확인', conflict: '⚠ 불일치'};
const CSS = `
.topo-world {
  --both: #54d9bf; --one: #ffcb79; --conflict: #ff98aa;
  --mesh: #3a627944; --label: #102335; --sub: #b0c7d6;
  position:absolute; inset:0; overflow:hidden; isolation:isolate;
  touch-action:none; user-select:none; cursor:grab;
  background:radial-gradient(ellipse at 50% 10%,#21ada612,transparent 65%),
             radial-gradient(var(--mesh) .9px,transparent 1px) center/18px 18px,var(--bg);
}
.topo-world.light {
  --both:#077d6c; --one:#98580a; --conflict:#b12a43;
  --mesh:#b8cdda88; --label:#fff; --sub:#486076;
}
.topo-world > canvas, .topo-world > svg {position:absolute; inset:0; width:100%; height:100%; display:block}
.topo-world > canvas {pointer-events:none;filter:drop-shadow(0 5px 4px #06142733)}
.topo-world [data-state="both"] {--wire:var(--both)}
.topo-world [data-state="one"] {--wire:var(--one)}
.topo-world [data-state="conflict"] {--wire:var(--conflict)}
.topo-world .cable {fill:none;stroke:var(--wire);stroke-width:2.5;stroke-linecap:round;pointer-events:none}
.topo-world .cable[data-state="one"] {stroke-dasharray:5 7}
.topo-world .cable[data-state="conflict"] {stroke-dasharray:12 5 2 5}
.topo-world .cable.chosen {stroke-width:4;filter:drop-shadow(0 0 4px var(--wire))}
.topo-world.dense .cable:not(.chosen) {opacity:.47;stroke-width:1.3}
.topo-world .cable:has(+ .wire-hit:hover) {opacity:1;stroke-width:4}
.topo-world .wire-hit {stroke:transparent;fill:none;stroke-width:15;cursor:pointer;pointer-events:stroke}
.topo-world button {
  position:absolute;top:0;left:0;display:flex;align-items:center;gap:5px;min-height:27px;
  border:1px solid var(--line);padding:4px 8px;white-space:nowrap;line-height:1.25;
  font-size:12px;font-weight:650;background:var(--label);color:var(--ink);border-radius:7px;
  max-width:var(--tag-width);box-shadow:0 2px 5px #06142714;cursor:pointer;
}
.topo-world button b {display:block;white-space:nowrap;font-weight:inherit;overflow:hidden;text-overflow:ellipsis}
.topo-world button small {font-size:11px;line-height:1.3;color:var(--teal);font-weight:600}
.topo-world button[data-error] small {color:var(--bad)}
.topo-world .link-tag {display:grid;grid-template-columns:minmax(0,1fr);gap:1px;border-color:var(--wire);color:var(--wire);min-width:76px}
.topo-world .link-tag small {color:var(--sub);overflow:hidden;text-overflow:ellipsis}
.topo-world .link-tag.short small:last-child {display:none}
.topo-world button.chosen, .topo-world button:focus-visible {
  z-index:1;outline:2px solid var(--wire,var(--teal));outline-offset:2px;
  background:color-mix(in srgb,var(--wire,var(--teal)) 10%,var(--label));
}
.topo-world button:hover:not(:disabled) {background:var(--hover);z-index:2}
.topo-world.editing button[data-switch] {cursor:move;border-style:dashed;border-color:var(--teal)}
.topo-world.editing button[data-switch]:focus {z-index:3;outline:2px solid var(--teal);outline-offset:2px}
.topo-world.dragging {cursor:move}
`;

// Model components are assembled once per class, then instanced across devices.
// The front-panel geometry is representative, not a reading of physical LEDs.
function hardware(kind) {
  const parts = [];
  function part(geometry, hex, x, y, z) {
    const color = new Color(hex);
    const values = new Float32Array(geometry.attributes.position.count * 3);
    for (let i=0; i<values.length; i+=3) color.toArray(values, i);
    geometry.setAttribute('color', new BufferAttribute(values, 3));
    parts.push(geometry.translate(x, y, z));
  }
  const box = (hex, x,y,z, w,h,d) => part(new BoxGeometry(w,h,d), hex, x,y,z);
  const disc = (hex, y, r, h) => part(new CylinderGeometry(r,r,h,32), hex, 0,y,0);
  if (kind === 'switch') {
    box(0xacbfd0, 0,0,0, 3.32,.51,1.28);
    box(0xd7e6f1, 0,.26,0, 3.34,.08,1.3);
    box(0x193349, 0,-.038,.646, 3.32,.48,.045);
    box(0x35c5ad, 0,.178,.676, 3.29,.045,.015);
    for (let row=0; row<2; row++) {
      for (let col=0; col<12; col++) {
        const x = -1.21+col*.165+Math.floor(col/4)*.052;
        const y = .031-row*.165;
        box(0x8aa4ba, x,y,.68, .153,.135,.022);
        box(0x091521, x,y,.697, .117,.096,.015);
      }
      box(0x66e0bd, -1.49,.01-row*.098,.68, .109,.041,.015);
    }
    for (let i=0;i<4;i++) {
      box(0xa3bfd1, .94+i*.172,-.036,.684, .154,.192,.032);
      box(0x0b1822, .94+i*.172,-.036,.706, .117,.132,.016);
    }
    for (const sign of [-1,1]) {
      for (let i=0; i<8; i++) box(0x3e5766, sign*1.66,0,-.43+i*.09, .014,.22,.035);
      for (let i=0; i<5; i++) box(0x839db2, sign*(.88+i*.082),.3,-.115, .028,.009,.35);
    }
  } else if (kind === 'ap') {
    disc(0x6b859d,-.12,.82,.19);
    part(new CylinderGeometry(.74,.85,.21,32),0xe6f3fd,0,.056,0);
    disc(0xb3c9d9,.16,.56,.016);
    disc(0xe6f3fa,.17,.53,.03);
    box(0x13977e,0,.193,.28,.24,.02,.069);
  } else {
    box(0x96b6cb,0,-.36,0,1.5,.1,.85);
    box(0x36506a,0,-.29,.015,1.21,.05,.42);
    box(0x213b54,0,.1,-.35,1.5,1.04,.105);
    box(0x60b9cf,0,.1,-.293,1.31,.84,.022);
  }
  const model = mergeGeometries(parts);
  for (const part of parts) part.dispose();
  return model.rotateY(-.24);
}

// Preserve disconnected devices and parallel links. Start each component with
// its most-connected switch; each successive row is one hop farther away.
function topology(graph, expanded, aspect) {
  const switches = graph.nodes.filter(n => n.kind === 'switch');
  const ids = new Set(switches.map(n => n.id));
  const neighbors = new Map(switches.map(n => [n.id, new Set()]));
  const children = new Map(switches.map(n => [n.id, new Set()]));
  for (const {a,b} of graph.edges) {
    if (!ids.has(b.node)) {
      children.get(a.node)?.add(b.node);
    } else {
      neighbors.get(a.node)?.add(b.node);
      neighbors.get(b.node)?.add(a.node);
    }
  }
  const roots = switches.slice().sort((a,b) =>
    neighbors.get(b.id).size - neighbors.get(a.id).size || Number(a.external)-Number(b.external));
  const layers = [], seen = new Set(), parent = new Map();
  for (const root of roots) {
    if (seen.has(root.id)) continue;
    seen.add(root.id);
    const queue = [[root.id,0]];
    for (const [id,depth] of queue) {
      (layers[depth] ??= []).push(id);
      const next = [...(neighbors.get(id) || [])];
      if (expanded.has(id)) next.push(...(children.get(id) || []));
      for (const child of next) {
        if (seen.has(child)) continue;
        parent.set(child,id);
        seen.add(child);
        queue.push([child,depth+1]);
      }
    }
  }

  // Wrap wide layers, including sites with no LLDP adjacencies.
  const wrap = Math.max(3, Math.ceil(Math.sqrt(seen.size * aspect)));
  const rows = [];
  for (const layer of layers) {
    for (let i=0; i<layer.length; i+=wrap) rows.push(layer.slice(i,i+wrap));
  }
  const columns = Math.max(1, ...rows.map(row => row.length));
  const positions = new Map();
  rows.forEach((row,y) => row.forEach((id,x) => {
    const step = row.length>1 ? (columns-1)/(row.length-1) : 1;
    const col = row.length===1 ? (positions.get(parent.get(id))?.x ?? 0) : (x-(row.length-1)/2)*step;
    positions.set(id, new Vector3(col,0,y-(rows.length-1)/2));
  }));
  const nodes = graph.nodes.filter(n => positions.has(n.id));
  const edges = graph.edges.filter(e => positions.has(e.a.node) && positions.has(e.b.node));
  return {nodes,edges,positions,columns,rows:rows.length,children};
}

function label(id, name, detail, handler) {
  const el = document.createElement('button');
  el.type = 'button';
  el.title = [name,detail].filter(Boolean).join(' · ');
  const title = document.createElement('b');
  title.textContent = name;
  el.append(title);
  if (detail) {
    const text = document.createElement('small');
    text.textContent = detail;
    el.append(text);
  }
  el.addEventListener('pointerdown', event => event.stopPropagation());
  el.addEventListener('click', () => handler(id));
  return el;
}

// Routed in display pixels so parallel connections stay distinguishable.
function curve(wire, a, b, width, height) {
  // A quadratic cable's midpoint moves by half the control point offset.
  // Compress all lanes together on resize so the outer paths remain selectable.
  const available = Math.max(1,Math.min(width,height)-16);
  const offset = wire.lane * Math.min(132,available/wire.outer);
  // A patch between two different ports on one switch is still an edge.
  if (a===b) {
    const reach = Math.min(170,a.rx+77+Math.abs(offset)*.32);
    const rise = (a.y<height/2?1:-1)*Math.min(186,a.ry+131);
    const path = `M${a.x} ${a.y} c${-reach} ${rise} ${reach} ${rise} 0 0`;
    wire.line.setAttribute('d',path);
    wire.hit.setAttribute('d',path);
    return t => ({
      x:a.x+3*(1-t)*t*(2*t-1)*reach,
      y:a.y+3*(1-t)*t*rise,
    });
  }
  const dx = b.x-a.x, dy = b.y-a.y;
  const length = Math.hypot(dx,dy) || 1;
  const bend = Math.abs(dy) < 30 ? -Math.sign(dx)*Math.min(90,length*.36) : 0;
  const scale = (bend+offset)/length;
  // In narrow windows fan out before the label so adjacent branches do not
  // compete for the same space just below their common switch.
  const spread = Math.abs(dy)>100 ? Math.min(.73,Math.max(0,1.9-Math.abs(dx)/116)) : 0;
  const cx = (a.x+b.x)/2 - dy*scale + Math.sign(dy)*dx*spread;
  const cy = (a.y+b.y)/2 + dx*scale;
  const path = `M${a.x} ${a.y} Q${cx} ${cy} ${b.x} ${b.y}`;
  wire.line.setAttribute('d',path);
  wire.hit.setAttribute('d',path);
  return t => {
    const u = 1-t;
    return {x:u*u*a.x+2*u*t*cx+t*t*b.x, y:u*u*a.y+2*u*t*cy+t*t*b.y};
  };
}

export function createScene(container, callbacks) {
  const canvas = document.createElement('canvas');
  const context = canvas.getContext('webgl2',{alpha:true,antialias:true});
  if (!context) throw new Error('WebGL 2 미지원');
  const renderer = new WebGLRenderer({canvas,context,alpha:true,antialias:true});
  renderer.setPixelRatio(Math.min(window.devicePixelRatio||1,2));
  const viewport = document.createElement('div');
  viewport.className = 'topo-world';
  const style = document.createElement('style');
  style.textContent = CSS;
  const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('aria-hidden','true');
  canvas.setAttribute('aria-hidden','true');
  const labels = document.createElement('div');
  viewport.append(style,svg,canvas,labels);
  container.append(viewport);

  const scene = new Scene();
  const camera = new OrthographicCamera(-1,1,1,-1,.1,10000);
  const controls = new OrbitControls(camera,viewport);
  controls.minPolarAngle = .08;
  controls.maxPolarAngle = Math.PI*.38;
  controls.zoomToCursor = true;
  const key = new DirectionalLight(0xfffaff,1.85);
  key.position.set(-4,8,5);
  scene.add(key,new HemisphereLight(0xe8f5ff,0xb4c9e0,1.74));
  const material = new MeshLambertMaterial();
  material.vertexColors = true;
  const models = new Map();
  let meshes = [], nodes = [], wires = [], frame = 0, ended = false;
  let graph, state, layout, width = 0, height = 0, fit = 0;
  let restoreNode, drag, editedPress;
  let spanX = 0, spanZ = 0, gapX = 0, gapZ = 0;

  function clearMeshes() {
    for (const mesh of meshes) {
      scene.remove(mesh);
      mesh.dispose();
    }
    meshes = [];
  }

  function rebuild(expanded) {
    // Expanding a switch replaces its label. Restore keyboard focus only
    // after placement, and only if the user hasn't moved on in the meantime.
    restoreNode = labels.contains(document.activeElement) ? document.activeElement.dataset.nodeId : null;
    clearMeshes();
    labels.replaceChildren();
    svg.replaceChildren();
    layout = topology(graph,expanded,viewport.clientWidth/viewport.clientHeight||1);
    const byKind = new Map();
    const byId = new Map();
    nodes = layout.nodes.map(node => {
      const {id,kind,error} = node;
      if (!byKind.has(kind)) byKind.set(kind,[]);
      const point = layout.positions.get(id);
      byKind.get(kind).push(point);
      const count = layout.children.get(id)?.size;
      const detail = error ? '조회 실패' : count ? (expanded.has(id)?'− ':'＋ ')+count : '';
      const tag = label(id,callbacks.nodeName?.(id) || node.name || node.ip || '이름 미확인',detail,callbacks.onNode);
      tag.dataset.nodeId = id;
      if (kind==='switch') tag.dataset.switch = '';
      if (error) tag.dataset.error = '';
      if (count) tag.setAttribute('aria-expanded',expanded.has(id));
      labels.append(tag);
      const entry = {id,kind,tag,point,grid:point.clone()};
      byId.set(id,entry);
      return entry;
    });
    for (const [kind,points] of byKind) {
      if (!models.has(kind)) models.set(kind,hardware(kind));
      const mesh = new InstancedMesh(models.get(kind),material,points.length);
      mesh.userData.points = points;
      scene.add(mesh);
      meshes.push(mesh);
    }
    const parallel = new Map();
    wires = layout.edges.map(edge => {
      const {id,a,b,state:status} = edge;
      const line = document.createElementNS(svg.namespaceURI,'path');
      line.classList.add('cable');
      line.dataset.state = status;
      const hit = document.createElementNS(svg.namespaceURI,'path');
      hit.classList.add('wire-hit');
      hit.dataset.wireId = id;
      svg.append(line,hit);
      const arrow = status==='both'?' ↔ ':' → ';
      const ports = (a.port||'?')+arrow+(b.port||'?');
      const tag = label(id,edge.label || '매체 미확인',ports,callbacks.onEdge);
      tag.className = 'link-tag';
      tag.dataset.edgeId = id;
      tag.dataset.state = status;
      const caption = document.createElement('small');
      caption.textContent = STATES[status];
      const source = byId.get(a.node), target = byId.get(b.node);
      tag.title = [source.tag.firstChild.textContent+' '+(a.port||'?')+arrow+
        target.tag.firstChild.textContent+' '+(b.port||'?'),edge.label,caption.textContent].join(' · ');
      if (edge.findings?.length) {
        tag.title += ' · ' + edge.findings.map(item => item.message).join(' · ');
      }
      if (edge.findings?.some(item => !item.recent)) {
        const level = edge.findings.some(item => !item.recent && item.level==='alarm') ? 'alarm' : 'warning';
        for (const item of [tag,line]) {
          item.classList.add('topo-flagged');
          item.dataset.findingLevel = level;
        }
      }
      if (callbacks.isFalling?.(id)) {
        const trend = document.createElement('small');
        trend.className = 'topo-falling';
        trend.textContent = '↘ 수신 저하';
        tag.append(trend);
        tag.title += ' · 수신 저하';
      }
      tag.setAttribute('aria-label',tag.title);
      if (target.kind !== 'switch') tag.classList.add('short');
      tag.append(caption);
      labels.append(tag);
      const wire = {id,line,hit,tag,a:source,b:target};
      const key = JSON.stringify([a.node,b.node].sort());
      if (!parallel.has(key)) parallel.set(key,[]);
      parallel.get(key).push(wire);
      return wire;
    });
    for (const group of parallel.values()) {
      const outer = (group.length-1)/2;
      group.forEach((wire,i) => {
        wire.lane = (i-outer)*(wire.a===group[0].a?1:-1);
        wire.outer = outer || 1;
      });
    }
  }

  // Read dimensions only after layout changes, never on each pointer movement.
  function measure() {
    const max = Math.min(186,Math.max(width>=600?112:90,width/layout.columns-10));
    viewport.style.setProperty('--tag-width',max+'px');
    for (const item of [...nodes,...wires]) {
      item.tag.style.visibility = 'hidden';
      item.tag.hidden = false;
    }
    for (const item of [...nodes,...wires]) {
      item.w = item.tag.offsetWidth;
      item.h = item.tag.offsetHeight;
    }
  }

  // Positions are fractions of the usable ground plane at the default camera
  // angle, independent of the current orbit, zoom and viewport pixel density.
  function placeModels() {
    for (const node of nodes) {
      const pos = node.kind==='switch' && state.positions?.[node.id];
      if (Array.isArray(pos) && pos.length===2 && pos.every(v => Number.isFinite(v) && v>=0 && v<=1)) {
        node.point.set((pos[0]-.5)*spanX,0,(pos[1]-.5)*spanZ);
      } else {
        node.point.set(node.grid.x*gapX,0,node.grid.z*gapZ);
      }
    }
    updateModels();
  }

  function updateModels() {
    const matrix = new Matrix4();
    for (const mesh of meshes) {
      mesh.userData.points.forEach((pt,i) => mesh.setMatrixAt(i,matrix.makeTranslation(pt)));
      mesh.instanceMatrix.needsUpdate = true;
      mesh.computeBoundingSphere();
    }
  }

  function resize(reset=false) {
    const w = viewport.clientWidth, h = viewport.clientHeight;
    if (!layout) return;
    if (!w || !h) {
      if (reset) fit = 0;
      return;
    }
    if (!fit) reset = true;
    const changed = width!==w || height!==h;
    if (drag && (reset || changed)) finishDrag(false);
    width = w;
    height = h;
    if (changed) {
      renderer.setSize(w,h,false);
    }
    if (reset || changed) measure();
    const ratio = reset || !fit ? 1 : camera.zoom/fit;
    const cols = layout.columns-1, rows = layout.rows-1;
    fit = Math.max(.1,Math.min(44,(w-20)/(5.5*cols+4.9),(h-86)/(4.8*rows+2.55)));
    // Use vertical space in narrow windows even when hardware must be small.
    spanX = Math.max(.1,(w-20)/fit-4.9);
    spanZ = Math.max(.1,((h-86)/fit-2.55)/.758);
    gapX = Math.min(8,spanX/Math.max(1,cols));
    gapZ = Math.min(282/(.758*fit),spanZ/Math.max(1,rows));
    placeModels();
    camera.left = -w/2;
    camera.right = w/2;
    camera.top = h/2;
    camera.bottom = -h/2;
    controls.minZoom = fit*.45;
    controls.maxZoom = 155;
    camera.zoom = Math.min(controls.maxZoom,fit*ratio);
    if (reset) {
      controls.target.set(0,0,0);
      camera.position.set(0,2500,2150);
    }
    camera.updateProjectionMatrix();
    controls.update();
    schedule();
  }

  function draw() {
    frame = 0;
    if (ended || !layout || !width || !height) return;
    renderer.render(scene,camera);
    viewport.classList.toggle('dense',wires.length>18 && camera.zoom<20);

    // Prefer the selected item. Hide colliding secondary labels until zoomed.
    const occupied = [];
    function place(item,priority=false) {
      const {tag,w,h} = item;
      let fallback;
      function show(rect) {
        occupied.push(rect);
        tag.style.transform = `translate(${rect.left}px,${rect.top}px)`;
        tag.style.visibility = 'visible';
      }
      for (const {x,y} of item.spots) {
        if (item!==active && (x<0 || y<0 || x>width || y>height || w>width || h>height)) continue;
        const left = Math.max(5,Math.min(width-w-5,Math.round(x-w/2)));
        const top = Math.max(5,Math.min(height-h-5,Math.round(y-h/2)));
        if (priority) fallback ??= {left,top,right:left+w,bottom:top+h};
        if (occupied.some(r => left+w+4>r.left && left<r.right+4 && top+h+4>r.top && top<r.bottom+4)) continue;
        return show({left,top,right:left+w,bottom:top+h});
      }
      if (fallback) return show(fallback);
      if (state.editing && item.kind==='switch') {
        // Keep an occluded switch in the tab order. On focus it takes
        // precedence and receives its visible, projected label again.
        tag.style.transform = 'translate(-120%,0)';
        tag.style.visibility = 'visible';
      } else {
        tag.style.visibility = 'hidden';
      }
    }
    const projected = new Vector3();
    for (const node of nodes) {
      projected.copy(node.point).project(camera);
      const x = node.x = (projected.x+1)*width/2;
      const y = node.y = (1-projected.y)*height/2;
      const rx = node.rx = camera.zoom*(node.kind==='switch'?1.74:.82);
      const ry = node.ry = camera.zoom*(node.kind==='switch'?1.05:.76);
      occupied.push({left:x-rx,top:y-ry,right:x+rx,bottom:y+ry});
      const gap = (node.point.z<0?-1:1)*(ry+node.h/2+6);
      node.spots = [{x,y:y+gap},{x,y:y-gap}];
    }
    for (const wire of wires) {
      const sample = curve(wire,wire.a,wire.b,width,height);
      wire.spots = [.5,.42,.58,.32,.68,.24,.76].map(sample);
    }
    // A label that becomes hidden mid-keystroke would lose keyboard focus.
    const active = state.editing && (drag?.node || nodes.find(n => n.tag===document.activeElement));
    if (active) place(active,true);
    for (const wire of wires) if (wire.id===state.selectedEdge) place(wire,!active);
    for (const node of nodes) if (node!==active && node.id===state.selectedNode) place(node,!active);
    for (const node of nodes) if (node!==active && node.id!==state.selectedNode) place(node);
    for (const wire of wires) if (wire.id!==state.selectedEdge) place(wire);
    if (restoreNode && document.activeElement === document.body) {
      nodes.find(node => node.id === restoreNode)?.tag.focus({preventScroll:true});
    }
    restoreNode = null;
  }

  function schedule() {
    if (!ended && !frame) frame = requestAnimationFrame(() => {
      try { draw(); }
      catch (error) { callbacks.onError(error); }
    });
  }

  let press;
  function hitNode(e) {
    const rect = viewport.getBoundingClientRect();
    const x = e.clientX-rect.left, y = e.clientY-rect.top;
    return nodes.find(n => Math.abs(x-n.x)<=n.rx && Math.abs(y-n.y)<=n.ry);
  }

  function move(node,origin,dx,dy) {
    // Unproject the screen displacement and intersect the camera ray with
    // the y=0 plane. Polar limits prevent a ray parallel to the ground.
    const delta = new Vector3(2*dx/width,-2*dy/height,0).unproject(camera)
      .sub(new Vector3().unproject(camera));
    const ray = camera.getWorldDirection(new Vector3());
    delta.addScaledVector(ray,-delta.y/ray.y);
    const clamp = fraction => Math.min(1,Math.max(0,fraction));
    const x = clamp(.5+(origin.x+delta.x)/spanX);
    const y = clamp(.5+(origin.z+delta.z)/spanZ);
    node.point.set((x-.5)*spanX,0,(y-.5)*spanZ);
    updateModels();
    schedule();
    return [x,y];
  }

  function finishDrag(commit) {
    if (!drag) return;
    const {pointerId,node,position,origin} = drag;
    drag = null;
    window.removeEventListener('keydown',escapeDrag,true);
    viewport.classList.remove('dragging');
    if (viewport.hasPointerCapture(pointerId)) viewport.releasePointerCapture(pointerId);
    if (!commit) {
      node.point.copy(origin);
      updateModels();
      schedule();
    } else if (position) {
      callbacks.onMove(node.id,position);
    } else {
      callbacks.onNode(node.id);
    }
  }
  function escapeDrag(e) {
    if (e.key!=='Escape') return;
    e.preventDefault();
    e.stopPropagation();
    finishDrag(false);
  }

  // Intercept only the edited switch, before OrbitControls sees the press.
  // A touch tap may generate a label click even after pointer capture.
  viewport.addEventListener('pointerdown',e => {
    editedPress = false;
    if (!state?.editing || !e.isPrimary || e.button!==0 || !spanX || drag) return;
    const tag = e.target.closest('button');
    const node = tag ? nodes.find(n => n.tag===tag) : hitNode(e);
    if (node?.kind!=='switch') return;
    e.stopImmediatePropagation();
    e.preventDefault();
    editedPress = true;
    press = null;
    viewport.setPointerCapture(e.pointerId);
    drag = {pointerId:e.pointerId,x:e.clientX,y:e.clientY,node,origin:node.point.clone()};
    window.addEventListener('keydown',escapeDrag,true);
    node.tag.focus({preventScroll:true});
    schedule();
  },true);
  viewport.addEventListener('click',e => {
    if (editedPress && e.detail>0) e.stopPropagation();
  },true);
  viewport.addEventListener('pointermove',e => {
    if (drag?.pointerId!==e.pointerId) return;
    const dx = e.clientX-drag.x, dy = e.clientY-drag.y;
    if (!drag.position && Math.hypot(dx,dy)<=5) return;
    viewport.classList.add('dragging');
    drag.position = move(drag.node,drag.origin,dx,dy);
  });
  for (const event of ['pointerup','pointercancel','lostpointercapture']) {
    viewport.addEventListener(event,e => {
      if (drag?.pointerId===e.pointerId) finishDrag(event==='pointerup');
    });
  }
  const arrows = {ArrowLeft:[-1,0], ArrowRight:[1,0], ArrowUp:[0,-1], ArrowDown:[0,1]};
  labels.addEventListener('focusin',() => { if (state.editing) schedule(); });
  labels.addEventListener('focusout',() => { if (state.editing) schedule(); });
  labels.addEventListener('keydown',e => {
    if (!state.editing || !spanX || drag || e.altKey || e.ctrlKey || e.metaKey || !arrows[e.key]) return;
    const node = nodes.find(n => n.tag===e.target && n.kind==='switch');
    if (!node) return;
    e.preventDefault();
    e.stopPropagation();
    const [dx,dy] = arrows[e.key], step = e.shiftKey ? 32 : 8;
    callbacks.onMove(node.id,move(node,node.point,dx*step,dy*step));
  });
  viewport.addEventListener('pointerdown',e => {
    press = null;
    if (!e.isPrimary || e.button!==0) return;
    press = {x:e.clientX,y:e.clientY,node:hitNode(e),wire:e.target.dataset.wireId};
  });
  viewport.addEventListener('pointerup',e => {
    const start = press;
    press = null;
    if (!start || Math.hypot(start.x-e.clientX,start.y-e.clientY)>5) return;
    if (start.node) callbacks.onNode(start.node.id);
    else if (start.wire) callbacks.onEdge(start.wire);
  });
  viewport.addEventListener('pointercancel',() => { press = null; });
  function lost() {
    if (!ended) callbacks.onError(new Error('3D 그래픽 연결 끊김'));
  }
  canvas.addEventListener('webglcontextlost',lost);
  controls.addEventListener('change',schedule);
  const observer = new ResizeObserver(() => resize());
  observer.observe(viewport);

  return {
    update(next,settings) {
      if (ended) return;
      const expanded = new Set(settings.expanded);
      const reset = graph!==next || state.expanded.length!==expanded.size ||
        state.expanded.some(id => !expanded.has(id));
      const positionsChanged = state?.positions!==settings.positions;
      if (drag && (reset || positionsChanged || !settings.editing)) finishDrag(false);
      graph = next;
      state = {...settings};
      viewport.classList.toggle('light',state.theme==='light');
      viewport.classList.toggle('editing',Boolean(state.editing));
      if (reset) {
        rebuild(expanded);
        resize(true);
      } else if (positionsChanged && spanX) {
        placeModels();
      }
      for (const node of nodes) {
        node.tag.classList.toggle('chosen',node.id===state.selectedNode);
        if (node.kind!=='switch') continue;
        if (state.editing) {
          node.tag.setAttribute('aria-keyshortcuts',Object.keys(arrows).join(' '));
          node.tag.setAttribute('aria-description','방향키로 이동하고 Shift를 함께 누르면 크게 이동합니다.');
        } else {
          node.tag.removeAttribute('aria-keyshortcuts');
          node.tag.removeAttribute('aria-description');
        }
      }
      for (const wire of wires) {
        const chosen = wire.id===state.selectedEdge;
        wire.line.classList.toggle('chosen',chosen);
        wire.tag.classList.toggle('chosen',chosen);
      }
      schedule();
    },
    reset() { if (!ended) resize(true); },
    destroy() {
      if (ended) return;
      ended = true;
      finishDrag(false);
      observer.disconnect();
      cancelAnimationFrame(frame);
      controls.removeEventListener('change',schedule);
      controls.dispose();
      canvas.removeEventListener('webglcontextlost',lost);
      clearMeshes();
      for (const model of models.values()) model.dispose();
      material.dispose();
      renderer.dispose();
      renderer.forceContextLoss();
      viewport.remove();
    }
  };
}
