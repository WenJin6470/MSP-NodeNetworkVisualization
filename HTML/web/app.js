(() => {
  'use strict';

  const $ = (selector) => document.querySelector(selector);
  const canvas = $('#graph');
  const ctx = canvas.getContext('2d');
  const details = $('#details');
  const detailBody = $('#detailBody');
  const detailName = $('#detailName');
  const search = $('#search');
  const networkPicker = $('#networkPicker');
  const networkTrigger = $('#networkTrigger');
  const networkValue = $('#networkValue');
  const networkMenu = $('#networkMenu');
  const graphCard = $('#graphCard');
  const listCard = $('#listCard');
  const listTable = $('#listTable');
  const listSummary = $('#listSummary');
  const viewButtons = ['#viewGraph', '#viewList'].map((selector) => $(selector));
  const physicsToggle = $('#physicsToggle');
  const connectSelect = $('#connectMode');
  const statusText = $('#statusText');
  const updatedText = $('#updatedText');
  const liveDot = $('#liveDot');
  const channels = $('#channels');

  const FONT = '"PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif';
  //: 边数超过这个值就不跑力导向（1000 节点全连接 ≈ 50 万条边，一帧都跑不完）
  const PHYSICS_EDGE_LIMIT = 20000;
  //: 单次最多光栅化多少条边；千级全连接有 49.95 万条，全画会卡死/崩溃
  const MAX_DRAWN_EDGES = 30000;
  const COLORS = {
    focus: '#d9534f',
    focusBorder: '#a94442',
    online: '#8fb8e8',
    onlineBorder: '#4a78b8',
    offline: '#c2ccd6',
    offlineBorder: '#8a97a6',
    edge: '#6f9bc9',
    discovered: '#b7c9dd',
    ink: '#1c2f45',
    muted: '#6b7f95',
    labelBg: 'rgba(255,255,255,0.88)',
  };

  const BASE_POSITIONS = {
    pi: [0, 0],
    cloud: [270, 0],
    'pi-docs': [-235, -175],
    'cloud-docs': [235, -175],
    'pi-metrics': [-235, 175],
    'cloud-metrics': [235, 175],
    'test-alpha': [470, -150],
    'test-beta': [470, 150],
    'test-gamma': [650, 0],
    'test-delta': [920, -200],
    'test-epsilon': [920, 200],
    'test-zeta': [1100, -100],
    'test-eta': [1100, 100],
  };

  const state = {
    graph: null,
    nodes: [],
    edges: [],
    selected: null,
    hover: null,
    query: '',
    network: 'all',
    networkKey: '',
    transform: { x: 0, y: 0, k: 1 },
    initialized: false,
    loading: false,
    drag: null,
    pan: null,
    moved: false,
    dpr: 1,
    pendingHash: null,
    coarse: false,
    viewMode: 'graph',
    // 连法：overlay 用服务端声明边；其余模式按节点在本页生成，只影响显示
    connect: 'overlay',
    rawEdges: [],
    // 力导向只在“预热”阶段运行：稳定后冻结，避免节点一直漂、取景失效
    // 力导向：physics 是用户开关；physicsActive 表示当前还在迭代
    physics: true,
    physicsActive: true,
    settleFrames: 0,
    simFrames: 0,
    simSignature: '',
    edgeSignature: '',
  };

  // 触摸交互：活动指针 + 双指缩放状态
  const activePointers = new Map();
  let pinchState = null;

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, (char) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[char]));
  }

  function formatTime(value) {
    if (!value) return '—';
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return String(value);
    return date.toLocaleTimeString('zh-CN', { hour12: false });
  }

  async function fetchJSON(url) {
    const response = await fetch(url, { cache: 'no-store' });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
    return data;
  }

  function initialPosition(node, index, total) {
    const base = BASE_POSITIONS[node.id] || BASE_POSITIONS[node.node_id] || null;
    if (base) return { x: base[0], y: base[1], vx: 0, vy: 0 };
    // 大图（几百到上千节点）先摆成网格，比圆形挤在一起更可读，也给静态布局一个像样的初始位置
    if (total > 30) {
      const cols = Math.ceil(Math.sqrt(total));
      const rows = Math.ceil(total / cols);
      const gap = 70;
      return {
        x: ((index % cols) - (cols - 1) / 2) * gap,
        y: (Math.floor(index / cols) - (rows - 1) / 2) * gap,
        vx: 0,
        vy: 0,
      };
    }
    const angle = (index / Math.max(1, total)) * Math.PI * 2;
    return { x: Math.cos(angle) * 240, y: Math.sin(angle) * 180, vx: 0, vy: 0 };
  }

  function mergeGraph(data) {
    const previous = new Map(state.nodes.map((node) => [node.id, node]));
    state.nodes = (data.nodes || []).map((node, index) => {
      const old = previous.get(node.id);
      const position = old
        ? { x: old.x, y: old.y, vx: old.vx || 0, vy: old.vy || 0 }
        : initialPosition(node, index, (data.nodes || []).length);
      return { ...node, ...position };
    });
    // 跨设备同名节点：标签带上设备名，避免两张卡片看起来一模一样
    const nameCounts = new Map();
    state.nodes.forEach((node) => {
      const key = node.node_id || node.id;
      nameCounts.set(key, (nameCounts.get(key) || 0) + 1);
    });
    state.nodes.forEach((node) => {
      const key = node.node_id || node.id;
      if ((nameCounts.get(key) || 0) > 1 && node.device && !String(node.label || '').includes('@')) {
        node.label = `${node.label || node.id} @ ${node.device}`;
      }
    });

    // 节点或边集合变了才重新预热布局；单纯状态刷新不搅动画面
    // 生成边（网格/环形/…/全连接）只在节点集合、在线状态或连法变化时重建：
    // 1000 节点全连接是 49.95 万条边，每 5 秒重造一次会直接卡死。
    state.rawEdges = data.edges || [];
    if (state.connect === 'overlay') {
      state.edges = computeEdges(state.nodes, 'overlay', state.rawEdges);
      const signature = currentEdgeSignature();
      state.edgeSignature = signature;
      if (signature !== state.simSignature) {
        state.simSignature = signature;
        wakePhysics();
      }
    } else {
      const inputSignature = currentEdgeSignature();
      if (inputSignature !== state.edgeSignature) {
        state.edgeSignature = inputSignature;
        state.edges = computeEdges(state.nodes, state.connect, state.rawEdges);
        state.simSignature = `${inputSignature}#${state.edges.length}`;
        wakePhysics();
      }
    }
    state.graph = data;
    syncNetworkOptions();

    const shownIds = new Set(visibleNodes().map((node) => node.id));
    if (!state.selected || !shownIds.has(state.selected)) {
      const focus = state.nodes.find((node) => node.id === data.focus_node && shownIds.has(node.id));
      state.selected = focus ? focus.id : (shownIds.size ? Array.from(shownIds)[0] : null);
    }

    updateStatus();
    renderList();

    const channelMap = new Map();
    state.nodes.forEach((node) => {
      if (!node.channel) return;
      channelMap.set(node.channel, (channelMap.get(node.channel) || 0) + 1);
    });
    channels.innerHTML = Array.from(channelMap.entries())
      .map(([name, count]) => `<span class="chip">${escapeHtml(name)} · ${count}</span>`)
      .join('');

    if (!state.initialized) {
      state.initialized = true;
      requestAnimationFrame(() => {
        resizeCanvas();
        fitView();
      });
    }

    if (state.pendingHash) {
      const pending = state.pendingHash;
      state.pendingHash = null;
      handleHash(pending);
    } else if (!details.hidden && state.selected) {
      showDetails(state.selected, { silent: true });
    }
  }

  async function loadGraph() {
    if (state.loading) return;
    state.loading = true;
    try {
      const data = await fetchJSON('api/graph');
      mergeGraph(data);
      // 轮询刷新后主动重绘（画布不再每帧重画，空闲时省 CPU）
      draw();
    } catch (error) {
      statusText.textContent = `连接失败：${error.message}`;
      liveDot.classList.remove('online');
    } finally {
      state.loading = false;
    }
  }

  function resizeCanvas() {
    const rect = canvas.getBoundingClientRect();
    const width = Math.max(1, Math.round(rect.width));
    const height = Math.max(1, Math.round(rect.height));
    const dpr = window.devicePixelRatio || 1;
    state.dpr = dpr;
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  function nodeRadius(node) {
    const bump = state.coarse ? 5 : 0;
    return (node.id === state.selected ? 28 : 22) + bump;
  }

  function screenPoint(node) {
    const { x, y, k } = state.transform;
    return { x: x + node.x * k, y: y + node.y * k };
  }

  function fitView() {
    const shown = visibleNodes();
    if (!shown.length) return;
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    if (width < 10 || height < 10) return;

    const xs = shown.map((node) => node.x);
    const ys = shown.map((node) => node.y);
    const minX = Math.min(...xs);
    const maxX = Math.max(...xs);
    const minY = Math.min(...ys);
    const maxY = Math.max(...ys);
    const rangeX = Math.max(1, maxX - minX);
    const rangeY = Math.max(1, maxY - minY);
    const pad = 110;
    // 百节点级联图需要更小的下限，否则整张图会被视口裁掉；上千节点再放宽一档
    const minK = shown.length > 400 ? 0.18 : 0.3;
    const k = Math.max(minK, Math.min(1.3, (width - pad) / rangeX, (height - pad) / rangeY));
    const cx = (minX + maxX) / 2;
    const cy = (minY + maxY) / 2;
    state.transform = {
      k,
      x: width / 2 - cx * k,
      y: height / 2 - cy * k,
    };
    draw();
  }

  function isMatch(node) {
    if (!state.query) return true;
    const haystack = `${node.id} ${node.label || ''} ${node.role || ''} ${node.endpoint || ''} ${node.channel || ''}`.toLowerCase();
    return haystack.includes(state.query);
  }

  // --- 网络筛选 ---------------------------------------------------------
  // 一个“网络”= topology.json 里的一个 channel；节点和边都带 channel 字段。

  function nodeVisible(node) {
    return state.network === 'all' || node.channel === state.network;
  }

  function visibleNodes() {
    return state.nodes.filter(nodeVisible);
  }

  function visibleEdges() {
    const shown = new Set(visibleNodes().map((node) => node.id));
    return state.edges.filter((edge) => shown.has(edge.source) && shown.has(edge.target));
  }

  // --- 连法（节点之间怎么连） -------------------------------------------
  // overlay：直接用服务端（topology.json / 自动边）下发的边；
  // 其余模式只影响本页渲染：按 channel 分组，节点按 node_id 排序后生成边。
  const CONNECT_MODES = ['overlay', 'grid', 'ring', 'chain', 'star', 'full'];

  function compareNodeOrder(a, b) {
    return String(a.node_id || a.id).localeCompare(
      String(b.node_id || b.id), 'zh-CN', { numeric: true });
  }

  function generatedEdges(nodes, mode) {
    const groups = new Map();
    for (const node of nodes) {
      const key = node.channel || '未分组';
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(node);
    }
    const edges = [];
    const add = (a, b) => {
      const connected = a.status === 'online' && b.status === 'online';
      edges.push({
        id: `${mode}:${a.id}~${b.id}`,
        source: a.id,
        target: b.id,
        label: null,
        channel: a.channel || null,
        kind: connected ? 'connected' : 'discovered',
        status: connected ? 'connected' : 'discovered',
      });
    };
    for (const list of groups.values()) {
      const sorted = list.slice().sort(compareNodeOrder);
      const count = sorted.length;
      if (count < 2) continue;
      if (mode === 'full') {
        for (let i = 0; i < count; i += 1) {
          for (let j = i + 1; j < count; j += 1) add(sorted[i], sorted[j]);
        }
      } else if (mode === 'star') {
        for (let i = 1; i < count; i += 1) add(sorted[0], sorted[i]);
      } else if (mode === 'chain' || mode === 'ring') {
        for (let i = 0; i < count - 1; i += 1) add(sorted[i], sorted[i + 1]);
        if (mode === 'ring') add(sorted[count - 1], sorted[0]);
      } else if (mode === 'grid') {
        const cols = Math.max(1, Math.ceil(Math.sqrt(count)));
        for (let i = 0; i < count; i += 1) {
          if (i + 1 < count && (i + 1) % cols !== 0) add(sorted[i], sorted[i + 1]);
          if (i + cols < count) add(sorted[i], sorted[i + cols]);
        }
      }
    }
    return edges;
  }

  function computeEdges(nodes, mode, rawEdges) {
    if (mode === 'overlay') return (rawEdges || []).map((edge) => ({ ...edge }));
    return generatedEdges(nodes, mode);
  }

  // 生成边的“输入签名”：节点集合 + 在线状态 + 连法。
  // 不含逐条边 id，避免 50 万条边每次轮询都排序。
  function currentEdgeSignature() {
    const nodeSignature = state.nodes.map((node) => node.id).sort().join('|');
    if (state.connect === 'overlay') {
      return `overlay#${nodeSignature}#${state.edges.map((edge) => edge.id).sort().join('|')}`;
    }
    const statusSignature = state.nodes
      .map((node) => (node.status === 'online' ? '1' : '0')).join('');
    return `${state.connect}#${nodeSignature}#${statusSignature}`;
  }

  function setConnectMode(mode, options = {}) {
    state.connect = CONNECT_MODES.includes(mode) ? mode : 'overlay';
    if (connectSelect) connectSelect.value = state.connect;
    state.edges = computeEdges(state.nodes, state.connect, state.rawEdges);
    // 同步签名：否则下一轮轮询会认为边变了，把刚跑起来的布局重置掉
    state.edgeSignature = currentEdgeSignature();
    state.simSignature = state.connect === 'overlay'
      ? state.edgeSignature
      : `${state.edgeSignature}#${state.edges.length}`;
    updateStatus();
    if (!details.hidden && state.selected) showDetails(state.selected, { silent: true });
    if (options.silent) return;
    try { localStorage.setItem('msp-connect', state.connect); } catch { /* 隐私模式忽略 */ }
    wakePhysics();
    if (state.nodes.length) draw();
  }

  function updateStatus() {
    const shown = visibleNodes();
    const online = shown.filter((node) => node.status === 'online').length;
    const channelCount = new Set(state.nodes.map((node) => node.channel).filter(Boolean)).size;
    const graph = state.graph || {};
    const viewLabel = { global: '全局', 'local-only': '仅本机', 'overlay-only': '仅静态配置' }[graph.view] || '';
    const devices = Array.isArray(graph.devices) ? graph.devices.length : 0;
    const deviceText = devices ? ` · ${devices} 台设备` : '';
    const edgeCount = visibleEdges().length;
    const edgeText = edgeCount > MAX_DRAWN_EDGES
      ? `${edgeCount} 条连接（抽样显示 ${MAX_DRAWN_EDGES}）`
      : `${edgeCount} 条连接`;
    statusText.textContent = state.network === 'all'
      ? `${viewLabel ? viewLabel + deviceText + ' · ' : ''}${state.nodes.length} 个节点 · ${channelCount} 条通道 · ${online} 在线 · ${edgeText}`
      : `${state.network} · ${shown.length} 个节点 · ${online} 在线 · ${edgeText}`;
    updatedText.textContent = `更新 ${formatTime(graph.generated_at)}`;
    liveDot.classList.toggle('online', online > 0);
  }

  function networkGroups() {
    const names = [];
    const counts = new Map();
    for (const node of state.nodes) {
      if (!node.channel) continue;
      if (!counts.has(node.channel)) {
        names.push(node.channel);
        counts.set(node.channel, 0);
      }
      counts.set(node.channel, counts.get(node.channel) + 1);
    }
    return { names, counts };
  }

  function networkCaption(counts) {
    if (state.network === 'all') return `全部网络 · ${state.nodes.length} 节点`;
    return `${state.network} · ${counts.get(state.network) || 0} 节点`;
  }

  function syncNetworkOptions() {
    const { names, counts } = networkGroups();
    if (state.network !== 'all' && !counts.has(state.network)) state.network = 'all';

    const signature = `${state.nodes.length}|${names.map((name) => `${name}:${counts.get(name)}`).join(',')}`;
    if (signature !== state.networkKey) {
      state.networkKey = signature;
      const entries = [
        { value: 'all', label: '全部网络', count: state.nodes.length },
        ...names.map((name) => ({ value: name, label: name, count: counts.get(name) })),
      ];
      networkMenu.innerHTML = entries.map((entry) => `
        <button class="network-option" type="button" role="option"
                data-network="${escapeHtml(entry.value)}" aria-selected="false">
          <span class="network-option-name">${escapeHtml(entry.label)}</span>
          <span class="network-option-count">${entry.count}</span>
        </button>
      `).join('');
    }

    networkMenu.querySelectorAll('[data-network]').forEach((option) => {
      option.setAttribute('aria-selected', option.dataset.network === state.network ? 'true' : 'false');
    });
    const caption = networkCaption(counts);
    networkValue.textContent = caption;
    networkTrigger.title = caption;
  }

  function openNetworkMenu() {
    if (!networkMenu.hidden) return;
    networkMenu.hidden = false;
    networkPicker.dataset.open = 'true';
    networkTrigger.setAttribute('aria-expanded', 'true');
    const current = networkMenu.querySelector('[aria-selected="true"]')
      || networkMenu.querySelector('[data-network]');
    if (current) current.focus();
  }

  function closeNetworkMenu(restoreFocus = false) {
    if (networkMenu.hidden) return;
    networkMenu.hidden = true;
    networkPicker.dataset.open = 'false';
    networkTrigger.setAttribute('aria-expanded', 'false');
    if (restoreFocus) networkTrigger.focus();
  }

  function selectNetwork(name) {
    state.network = name || 'all';
    state.hover = null;
    const shown = visibleNodes();
    if (!state.selected || !shown.some((node) => node.id === state.selected)) {
      state.selected = shown.length ? shown[0].id : null;
      if (!details.hidden) {
        if (state.selected) showDetails(state.selected);
        else closeDetails();
      }
    }
    syncNetworkOptions();
    closeNetworkMenu();
    updateStatus();
    fitView();
    renderList();
  }

  // --- 列表视图 ---------------------------------------------------------

  function statusLabel(status) {
    return ({
      online: '在线',
      offline: '离线',
      unreachable: '失联',
      unknown: '未知',
    })[status] || '未知';
  }

  function renderList() {
    if (state.viewMode !== 'list') return;
    const shown = visibleNodes().filter(isMatch);
    shown.sort((a, b) => {
      const keyA = `${a.device || ''}|${a.channel || ''}|${a.node_id || a.id}`;
      const keyB = `${b.device || ''}|${b.channel || ''}|${b.node_id || b.id}`;
      return keyA.localeCompare(keyB, 'zh-CN');
    });
    const online = shown.filter((node) => node.status === 'online').length;
    const scope = state.network === 'all' ? '' : ` · ${state.network}`;
    listSummary.textContent = `${shown.length} 个节点 · ${online} 在线${scope}`;

    if (!shown.length) {
      listTable.innerHTML = '<div class="list-empty">没有匹配的节点</div>';
      return;
    }

    listTable.innerHTML = shown.map((node) => {
      const status = statusLabel(node.status);
      const tags = [
        node.is_self ? '<span class="row-tag">本机</span>' : '',
        node.fresh === false ? '<span class="row-tag">声明过期</span>' : '',
      ].join('');
      return `
        <button class="node-row is-${escapeHtml(node.status || 'unknown')}" type="button"
                role="listitem" data-node-id="${escapeHtml(node.id)}">
          <span class="row-dot"></span>
          <span class="row-name">${escapeHtml(node.label || node.node_id || node.id)}${tags}</span>
          <span class="row-meta">${escapeHtml(node.device || '—')} · ${escapeHtml(node.channel || '—')}</span>
          <span class="row-endpoint">${escapeHtml(node.endpoint || '—')}</span>
          <span class="row-status">${escapeHtml(status)}</span>
        </button>`;
    }).join('');
  }

  function applyViewMode() {
    const isList = state.viewMode === 'list';
    graphCard.hidden = isList;
    listCard.hidden = !isList;
    viewButtons.forEach((button) => {
      button.setAttribute('aria-pressed', button.dataset.view === state.viewMode ? 'true' : 'false');
    });
  }

  function setView(mode, options = {}) {
    state.viewMode = mode === 'list' ? 'list' : 'graph';
    applyViewMode();
    if (!options.silent) {
      try { localStorage.setItem('msp-view', state.viewMode); } catch { /* 隐私模式忽略 */ }
    }
    if (state.viewMode === 'list') {
      renderList();
    } else {
      requestAnimationFrame(() => {
        resizeCanvas();
        fitView();
      });
    }
  }

  // --- 力导向开关 -------------------------------------------------------

  function applyPhysicsUI() {
    physicsToggle.setAttribute('aria-pressed', state.physics ? 'true' : 'false');
    physicsToggle.title = state.physics
      ? '力导向已开启，点击冻结布局'
      : '力导向已关闭，点击重新布局';
  }

  function wakePhysics() {
    // 边太多时力导向没有意义：50 万条边 + 50 万对节点，一帧就能把主线程占满
    if (state.edges.length > PHYSICS_EDGE_LIMIT) {
      state.physicsActive = false;
      return;
    }
    state.simFrames = 0;
    state.settleFrames = 0;
    state.physicsActive = true;
  }

  function setPhysics(enabled, options = {}) {
    state.physics = Boolean(enabled);
    applyPhysicsUI();
    if (!options.silent) {
      try { localStorage.setItem('msp-physics', state.physics ? '1' : '0'); } catch { /* 隐私模式忽略 */ }
    }
    if (state.physics) {
      wakePhysics();
      if (state.nodes.length) draw();
    } else {
      state.physicsActive = false;
    }
  }

  function draw() {
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    ctx.setTransform(state.dpr, 0, 0, state.dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);

    const { k } = state.transform;
    const shownNodes = visibleNodes();
    const shownEdges = visibleEdges();
    const byId = new Map(shownNodes.map((node) => [node.id, node]));

    // Edges first.
    // 千级全连接有几十万条边：合成两条路径一次 stroke，避免逐条 save/stroke；
    // 拖拽/平移时先跳过边（只画节点），松手后再补画一次，交互不卡。
    const denseEdges = shownEdges.length > 600;
    const skipEdges = shownEdges.length > PHYSICS_EDGE_LIMIT && (state.pan || state.drag);
    if (denseEdges) {
      if (!skipEdges) drawDenseEdges(sampleEdges(shownEdges, MAX_DRAWN_EDGES), byId);
    } else {
      for (const edge of shownEdges) {
        const source = byId.get(edge.source);
        const target = byId.get(edge.target);
        if (!source || !target) continue;
        const a = screenPoint(source);
        const b = screenPoint(target);
        const connected = edge.kind === 'connected';
        const dim = state.query && !isMatch(source) && !isMatch(target);
        ctx.save();
        ctx.globalAlpha = dim ? 0.12 : 0.85;
        ctx.strokeStyle = connected ? COLORS.edge : COLORS.discovered;
        ctx.lineWidth = connected ? 1.8 : 1.2;
        ctx.setLineDash(connected ? [] : [5, 6]);
        ctx.beginPath();
        ctx.moveTo(a.x, a.y);
        ctx.lineTo(b.x, b.y);
        ctx.stroke();
        ctx.restore();

        // 边太多时不再逐条写“已连接”，否则放大后满屏标签
        if (k > 0.5 && shownEdges.length <= 40) {
          const mx = (a.x + b.x) / 2;
          const my = (a.y + b.y) / 2;
          const label = edge.label || (connected ? '已连接' : '已发现');
          ctx.save();
          ctx.font = `${10 + (state.coarse ? 1 : 0)}px ${FONT}`;
          const textWidth = ctx.measureText(label).width;
          const boxWidth = textWidth + 14;
          const boxHeight = 18;
          ctx.fillStyle = COLORS.labelBg;
          ctx.strokeStyle = connected ? '#cfe0f1' : '#e3ebf4';
          ctx.lineWidth = 1;
          roundRect(ctx, mx - boxWidth / 2, my - boxHeight / 2, boxWidth, boxHeight, 5);
          ctx.fill();
          ctx.stroke();
          ctx.fillStyle = connected ? '#4f739b' : '#8a9aab';
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.fillText(label, mx, my + 0.5);
          ctx.restore();
        }
      }
    }

    // Nodes.
    const denseNodes = shownNodes.length > 300;
    for (const node of shownNodes) {
      const point = screenPoint(node);
      const radius = nodeRadius(node) * k;
      if (radius < 3) continue;
      const selected = node.id === state.selected;
      const hovered = node.id === state.hover;
      const online = node.status === 'online';
      const dim = state.query && !isMatch(node);

      ctx.save();
      ctx.globalAlpha = dim ? 0.18 : 1;

      if (selected || hovered) {
        ctx.beginPath();
        ctx.arc(point.x, point.y, radius + 7, 0, Math.PI * 2);
        ctx.fillStyle = selected ? 'rgba(217, 83, 79, 0.12)' : 'rgba(74, 120, 184, 0.10)';
        ctx.fill();
      }

      ctx.beginPath();
      ctx.arc(point.x, point.y, radius, 0, Math.PI * 2);
      ctx.fillStyle = selected ? COLORS.focus : online ? COLORS.online : COLORS.offline;
      if (!denseNodes) {
        ctx.shadowColor = 'rgba(38, 64, 94, 0.22)';
        ctx.shadowBlur = selected ? 18 : 9;
        ctx.shadowOffsetY = 3;
      }
      ctx.fill();
      ctx.shadowColor = 'transparent';
      ctx.shadowBlur = 0;
      ctx.shadowOffsetY = 0;

      ctx.lineWidth = selected ? 2.5 : 1.5;
      ctx.strokeStyle = selected ? COLORS.focusBorder : online ? COLORS.onlineBorder : COLORS.offlineBorder;
      ctx.stroke();

      ctx.beginPath();
      ctx.arc(point.x + radius * 0.66, point.y - radius * 0.66, Math.max(3, 4.2 * k), 0, Math.PI * 2);
      ctx.fillStyle = online ? '#2f9e6b' : '#9aa7b5';
      ctx.fill();
      ctx.strokeStyle = '#fff';
      ctx.lineWidth = 1.5;
      ctx.stroke();

      ctx.restore();
    }

    // Labels on top.
    // 节点很多时不画标签，否则上千段文字糊成一片；悬停/选中的节点仍然显示。
    const denseLabels = shownNodes.length > 300;
    for (const node of shownNodes) {
      if (denseLabels && node.id !== state.selected && node.id !== state.hover) continue;
      const point = screenPoint(node);
      const radius = nodeRadius(node) * k;
      const dim = state.query && !isMatch(node);
      ctx.save();
      ctx.globalAlpha = dim ? 0.22 : 1;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'top';
      ctx.fillStyle = node.id === state.selected ? '#8f2f2b' : COLORS.ink;
      ctx.font = `${node.id === state.selected ? 600 : 500} ${Math.max(10, 11.5 * k) + (state.coarse ? 2 : 0)}px ${FONT}`;
      ctx.fillText(node.label || node.id, point.x, point.y + radius + 9);
      if (k > 0.62) {
        ctx.fillStyle = '#7a8ea3';
        ctx.font = `${Math.max(8, 9 * k) + (state.coarse ? 1.5 : 0)}px ${FONT}`;
        ctx.fillText(node.role || '', point.x, point.y + radius + 23);
      }
      ctx.restore();
    }
  }

  //: 大图批量画边：同一类边合成一条路径，只 stroke 一次。
  function drawDenseEdges(edges, byId) {
    for (const connected of [true, false]) {
      ctx.save();
      ctx.beginPath();
      ctx.globalAlpha = 0.85;
      ctx.strokeStyle = connected ? COLORS.edge : COLORS.discovered;
      ctx.lineWidth = connected ? 1.4 : 1.1;
      ctx.setLineDash(connected ? [] : [5, 6]);
      for (const edge of edges) {
        if ((edge.kind === 'connected') !== connected) continue;
        const source = byId.get(edge.source);
        const target = byId.get(edge.target);
        if (!source || !target) continue;
        const a = screenPoint(source);
        const b = screenPoint(target);
        ctx.moveTo(a.x, a.y);
        ctx.lineTo(b.x, b.y);
      }
      ctx.stroke();
      ctx.restore();
    }
  }

  //: 边太多时按固定步长抽样，光栅化只画 MAX_DRAWN_EDGES 条
  function sampleEdges(edges, limit) {
    if (edges.length <= limit) return edges;
    const stride = edges.length / limit;
    const out = [];
    for (let i = 0; i < edges.length && out.length < limit; i += stride) {
      out.push(edges[Math.floor(i)]);
    }
    return out;
  }

  function roundRect(context, x, y, width, height, radius) {
    const r = Math.min(radius, width / 2, height / 2);
    context.beginPath();
    context.moveTo(x + r, y);
    context.arcTo(x + width, y, x + width, y + height, r);
    context.arcTo(x + width, y + height, x, y + height, r);
    context.arcTo(x, y + height, x, y, r);
    context.arcTo(x, y, x + width, y, r);
    context.closePath();
  }

  function hitNode(clientX, clientY, pad = 6) {
    const rect = canvas.getBoundingClientRect();
    const x = clientX - rect.left;
    const y = clientY - rect.top;
    const { k } = state.transform;
    const shown = visibleNodes();
    for (let index = shown.length - 1; index >= 0; index -= 1) {
      const node = shown[index];
      const point = screenPoint(node);
      // 触摸时放大命中半径：手指尖比鼠标指针粗得多
      const radius = Math.max(nodeRadius(node) * k + pad, pad + 14);
      if ((x - point.x) ** 2 + (y - point.y) ** 2 <= radius ** 2) return node;
    }
    return null;
  }

  function pointerPad(event) {
    return (event.pointerType === 'touch' || state.coarse) ? 24 : 6;
  }

  function selectNode(id) {
    state.selected = id;
    const hash = `#/node/${encodeURIComponent(id)}`;
    if (window.location.hash !== hash) {
      window.location.hash = hash;
    } else {
      showDetails(id);
    }
    draw();
  }

  function showDetails(id, options = {}) {
    if (!state.graph) return;
    const node = state.nodes.find((item) => item.id === id);
    if (!node) return;
    // 深链接 / 跳转到别的网络的节点时，自动把筛选切到它所在的网络
    if (!nodeVisible(node)) {
      state.network = node.channel || 'all';
      syncNetworkOptions();
      updateStatus();
    }
    state.selected = id;
    details.hidden = false;
    detailName.textContent = node.label || node.id;

    const render = (data) => {
      const STATUS = { online: '在线', offline: '离线', unreachable: '失联', unknown: '未知' };
      const status = STATUS[data.status] || '未知';
      const statusClass = data.status === 'online' ? 'online' : 'offline';
      const peers = Array.isArray(data.peers) ? data.peers : [];
      const tools = Array.isArray(data.tools) ? data.tools : [];
      const signals = Array.isArray(data.signals) ? data.signals : [];

      // 工具：字符串只显示名字，对象则展开参数与返回值
      const renderField = (field) => {
        if (!field || typeof field !== 'object') return '';
        const meta = [field.type || '',
          field.required === true ? '必填' : (field.required === false ? '可选' : '')]
          .filter(Boolean).join(' · ');
        return `
          <div class="api-field">
            <code>${escapeHtml(field.name || '')}</code>
            <span class="api-meta">${escapeHtml(meta)}</span>
            <span class="api-desc">${escapeHtml(field.description || field.desc || '')}</span>
          </div>`;
      };
      const renderFields = (list, empty) => {
        const items = Array.isArray(list) ? list : [];
        return `<div class="api-fields">${
          items.length ? items.map(renderField).join('') : `<span class="empty">${escapeHtml(empty)}</span>`
        }</div>`;
      };
      const renderTool = (tool) => {
        if (typeof tool === 'string') {
          return `<span class="tool">${escapeHtml(tool)}</span>`;
        }
        if (!tool || typeof tool !== 'object') return '';
        const inputs = Array.isArray(tool.inputs) ? tool.inputs : [];
        const returns = Array.isArray(tool.returns) ? tool.returns : [];
        return `
          <div class="api-card">
            <div class="api-head">
              <code>${escapeHtml(tool.name || '')}</code>
              <span class="api-summary">${escapeHtml(tool.description || '')}</span>
            </div>
            <div class="api-sub">输入参数</div>${renderFields(inputs, '无参数')}
            <div class="api-sub">返回值</div>${renderFields(returns, '无返回值')}
          </div>`;
      };
      const renderSignal = (signal) => {
        if (!signal || typeof signal !== 'object') return '';
        const payload = Array.isArray(signal.payload) ? signal.payload : [];
        return `
          <div class="api-card">
            <div class="api-head">
              <code>${escapeHtml(signal.name || '')}</code>
              <span class="api-summary">${escapeHtml(signal.description || '')}</span>
            </div>
            ${signal.trigger ? `<div class="api-trigger">触发时机：${escapeHtml(signal.trigger)}</div>` : ''}
            <div class="api-sub">载荷字段</div>${renderFields(payload, '无载荷字段')}
          </div>`;
      };
      const simpleTools = tools.filter((tool) => typeof tool === 'string');
      const richTools = tools.filter((tool) => tool && typeof tool === 'object');
      detailBody.innerHTML = `
        <div class="detail-status">
          <span class="badge ${statusClass}"><span class="badge-dot"></span>${status}</span>
          <span class="detail-role">${escapeHtml(data.role || '')}</span>
        </div>
        <p class="detail-desc">${escapeHtml(data.description || '')}</p>
        <dl class="detail-grid">
          <dt>node_id</dt><dd>${escapeHtml(data.node_id || data.msp_node_id || data.id)}</dd>
          ${data.device ? `<dt>设备</dt><dd>${escapeHtml(data.device)}</dd>` : ''}
          ${data.source ? `<dt>来源</dt><dd>${escapeHtml(data.source)}</dd>` : ''}
          <dt>通道</dt><dd>${escapeHtml(data.channel || '—')}</dd>
          <dt>endpoint</dt><dd>${escapeHtml(data.endpoint || '—')}</dd>
          <dt>transport</dt><dd>${escapeHtml(data.transport || '—')}</dd>
          ${data.service ? `<dt>服务</dt><dd>${escapeHtml(data.service)}</dd>` : ''}
          ${data.fresh === false ? '<dt>声明</dt><dd>已过期（租约超时）</dd>' : ''}
          ${data.last_seen ? `<dt>最近声明</dt><dd>${escapeHtml(formatTime(data.last_seen))}</dd>` : ''}
          <dt>检查时间</dt><dd>${escapeHtml(formatTime(data.checked_at || data.generated_at))}</dd>
        </dl>
        <div class="section-label">能力 / 工具</div>
        ${simpleTools.length ? `<div class="tool-list">${simpleTools.map((tool) => `<span class="tool">${escapeHtml(tool)}</span>`).join('')}</div>` : ''}
        ${richTools.length ? `<div class="api-cards">${richTools.map(renderTool).join('')}</div>` : ''}
        ${!tools.length ? '<span class="empty">未提供</span>' : ''}
        ${signals.length ? `
          <div class="section-label">对外信号</div>
          <div class="api-cards">${signals.map(renderSignal).join('')}</div>` : ''}
        <div class="section-label">对端 / 通道</div>
        <div class="peer-list">
          ${peers.length ? peers.map((peer) => `
            <button class="peer" type="button" data-node="${escapeHtml(peer.id)}">
              <span>${escapeHtml(peer.id)}</span>
              <small>${escapeHtml(peer.edge && peer.edge.kind === 'connected' ? '已连接' : '已发现')}</small>
            </button>
          `).join('') : '<span class="empty">当前没有对端</span>'}
        </div>
        <div class="detail-actions">
          <button class="btn ghost" id="copyEndpoint" type="button">复制 endpoint</button>
          <button class="btn" id="focusButton" type="button">设为焦点</button>
        </div>
      `;

      detailBody.querySelectorAll('[data-node]').forEach((button) => {
        button.addEventListener('click', () => selectNode(button.getAttribute('data-node')));
      });
      const copyButton = detailBody.querySelector('#copyEndpoint');
      if (copyButton) {
        copyButton.addEventListener('click', async () => {
          const text = data.endpoint || '';
          try {
            await navigator.clipboard.writeText(text);
            copyButton.textContent = '已复制';
          } catch {
            copyButton.textContent = text;
          }
          window.setTimeout(() => { copyButton.textContent = '复制 endpoint'; }, 1400);
        });
      }
      const focusButton = detailBody.querySelector('#focusButton');
      if (focusButton) {
        focusButton.addEventListener('click', () => selectNode(data.id));
      }
    };

    // Render from current graph immediately, then enrich from /api/node.
    const localPeers = state.edges
      .filter((edge) => edge.source === id || edge.target === id)
      .map((edge) => ({
        id: edge.source === id ? edge.target : edge.source,
        edge,
      }));
    render({ ...node, peers: localPeers });

    fetchJSON(`api/node/${encodeURIComponent(id)}`)
      .then((data) => {
        if (state.selected === id) render(data);
      })
      .catch(() => {});

    if (options.silent) return;
    canvas.focus();
  }

  function closeDetails() {
    details.hidden = true;
    detailBody.innerHTML = '';
    if (window.location.hash.startsWith('#/node/')) {
      history.replaceState(null, '', '#');
    }
    draw();
  }

  function handleHash(hash = window.location.hash) {
    const match = hash.match(/^#\/node\/(.+)$/);
    if (!match) {
      closeDetails();
      return;
    }
    const id = decodeURIComponent(match[1]);
    if (state.initialized) {
      showDetails(id);
      draw();
    } else {
      state.pendingHash = hash;
    }
  }

  function onPointerDown(event) {
    if (event.button !== undefined && event.button !== 0) return;
    activePointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    canvas.setPointerCapture(event.pointerId);
    canvas.classList.add('dragging');
    state.moved = false;

    // 第二根手指落下 → 进入双指缩放/平移
    if (activePointers.size === 2) {
      const [a, b] = Array.from(activePointers.values());
      pinchState = {
        distance: Math.hypot(a.x - b.x, a.y - b.y) || 1,
        midX: (a.x + b.x) / 2,
        midY: (a.y + b.y) / 2,
        transform: { ...state.transform },
      };
      state.drag = null;
      state.pan = null;
      state.hover = null;
      return;
    }
    if (activePointers.size > 2) return;

    const node = hitNode(event.clientX, event.clientY, pointerPad(event));
    if (node) {
      state.drag = {
        node,
        startX: event.clientX,
        startY: event.clientY,
        nodeX: node.x,
        nodeY: node.y,
      };
      state.pan = null;
    } else {
      state.drag = null;
      state.pan = {
        startX: event.clientX,
        startY: event.clientY,
        tx: state.transform.x,
        ty: state.transform.y,
      };
    }
  }

  function onPointerMove(event) {
    if (activePointers.has(event.pointerId)) {
      activePointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    }

    // 双指：缩放（以两指中点为锚）+ 跟随中点平移
    if (pinchState && activePointers.size >= 2) {
      const [a, b] = Array.from(activePointers.values());
      const distance = Math.hypot(a.x - b.x, a.y - b.y) || 1;
      const midX = (a.x + b.x) / 2;
      const midY = (a.y + b.y) / 2;
      const rect = canvas.getBoundingClientRect();
      const old = pinchState.transform;
      const k = Math.max(0.4, Math.min(2.4, old.k * (distance / pinchState.distance)));
      const anchorX = (pinchState.midX - rect.left - old.x) / old.k;
      const anchorY = (pinchState.midY - rect.top - old.y) / old.k;
      state.transform = {
        k,
        x: midX - rect.left - anchorX * k,
        y: midY - rect.top - anchorY * k,
      };
      state.moved = true;
      draw();
      return;
    }

    if (state.drag) {
      const dx = (event.clientX - state.drag.startX) / state.transform.k;
      const dy = (event.clientY - state.drag.startY) / state.transform.k;
      if (Math.abs(event.clientX - state.drag.startX) + Math.abs(event.clientY - state.drag.startY) > 4) {
        state.moved = true;
      }
      state.drag.node.x = state.drag.nodeX + dx;
      state.drag.node.y = state.drag.nodeY + dy;
      state.drag.node.vx = 0;
      state.drag.node.vy = 0;
      draw();
      return;
    }
    if (state.pan) {
      if (Math.abs(event.clientX - state.pan.startX) + Math.abs(event.clientY - state.pan.startY) > 4) {
        state.moved = true;
      }
      state.transform.x = state.pan.tx + (event.clientX - state.pan.startX);
      state.transform.y = state.pan.ty + (event.clientY - state.pan.startY);
      draw();
      return;
    }
    const node = hitNode(event.clientX, event.clientY, pointerPad(event));
    const next = node ? node.id : null;
    if (next !== state.hover) {
      state.hover = next;
      canvas.style.cursor = node ? 'pointer' : 'grab';
      draw();
    }
  }

  function onPointerUp(event) {
    activePointers.delete(event.pointerId);
    if (activePointers.size < 2) pinchState = null;
    canvas.classList.remove('dragging');
    try { canvas.releasePointerCapture(event.pointerId); } catch {}
    if (state.drag && !state.moved) {
      selectNode(state.drag.node.id);
    } else if (state.pan && !state.moved) {
      closeDetails();
    }
    // 拖完节点松手：让弹簧重新收敛（力导向关闭时保持手动位置）
    if (state.drag && state.moved && state.physics) wakePhysics();
    state.drag = null;
    state.pan = null;
  }

  function onWheel(event) {
    event.preventDefault();
    const rect = canvas.getBoundingClientRect();
    const sx = event.clientX - rect.left;
    const sy = event.clientY - rect.top;
    const old = state.transform;
    const factor = Math.exp(-event.deltaY * 0.0012);
    const k = Math.max(0.4, Math.min(2.4, old.k * factor));
    const wx = (sx - old.x) / old.k;
    const wy = (sy - old.y) / old.k;
    state.transform = {
      k,
      x: sx - wx * k,
      y: sy - wy * k,
    };
    draw();
  }

  function simulate() {
    const nodes = state.nodes;
    if (nodes.length < 2) return;
    for (let i = 0; i < nodes.length; i += 1) {
      for (let j = i + 1; j < nodes.length; j += 1) {
        const a = nodes[i];
        const b = nodes[j];
        let dx = b.x - a.x;
        let dy = b.y - a.y;
        let d2 = dx * dx + dy * dy;
        if (d2 < 1) { dx = 0.1; dy = 0.1; d2 = 1; }
        const d = Math.sqrt(d2);
        const force = Math.min(6, 8200 / d2);
        const fx = (dx / d) * force;
        const fy = (dy / d) * force;
        a.vx -= fx; a.vy -= fy;
        b.vx += fx; b.vy += fy;
      }
    }
    const byId = new Map(nodes.map((node) => [node.id, node]));
    for (const edge of state.edges) {
      const a = byId.get(edge.source);
      const b = byId.get(edge.target);
      if (!a || !b) continue;
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const d = Math.max(1, Math.hypot(dx, dy));
      const force = (d - 230) * 0.012;
      const fx = (dx / d) * force;
      const fy = (dy / d) * force;
      a.vx += fx; a.vy += fy;
      b.vx -= fx; b.vy -= fy;
    }
    const centering = 0.0018 * Math.max(0.2, 1 - state.simFrames / 300);
    for (const node of nodes) {
      node.vx -= node.x * centering;
      node.vy -= node.y * centering;
      node.vx *= 0.86;
      node.vy *= 0.86;
      const speed = Math.hypot(node.vx, node.vy);
      if (speed > 5) {
        node.vx = (node.vx / speed) * 5;
        node.vy = (node.vy / speed) * 5;
      }
      if (!state.drag || state.drag.node !== node) {
        node.x += node.vx;
        node.y += node.vy;
      }
    }
  }

  //: 布局预算：最多迭代约 5 秒（60fps）；提前静稳则立即停止
  //: 上千节点时 O(n²) 太慢，把帧数预算压到 60，避免页面长时间卡住
  const SETTLE_ENERGY = 1.5;
  const SETTLE_FRAMES = 20;
  const MAX_SIM_FRAMES = 300;
  const MAX_SIM_FRAMES_LARGE = 60;

  function loop() {
    if (state.viewMode === 'graph') {
      if (state.nodes.length && state.physics && state.physicsActive) {
        simulate();
        state.simFrames += 1;
        const energy = state.nodes.reduce(
          (sum, node) => sum + Math.hypot(node.vx || 0, node.vy || 0), 0);
        state.settleFrames = energy < SETTLE_ENERGY ? state.settleFrames + 1 : 0;
        const budget = state.nodes.length > 400 ? MAX_SIM_FRAMES_LARGE : MAX_SIM_FRAMES;
        if (state.settleFrames >= SETTLE_FRAMES || state.simFrames >= budget) {
          state.physicsActive = false;
          for (const node of state.nodes) {
            node.vx = 0;
            node.vy = 0;
          }
          // 用户正在拖拽/平移时不要抢镜头
          if (!state.drag && !state.pan) fitView();
        }
        draw();
      }
    }
    requestAnimationFrame(loop);
  }

  function bindEvents() {
    canvas.addEventListener('pointerdown', onPointerDown);
    canvas.addEventListener('pointermove', onPointerMove);
    canvas.addEventListener('pointerup', onPointerUp);
    canvas.addEventListener('pointercancel', onPointerUp);
    canvas.addEventListener('wheel', onWheel, { passive: false });
    canvas.addEventListener('pointerleave', () => {
      if (!state.drag && !state.pan && state.hover) {
        state.hover = null;
        canvas.style.cursor = 'grab';
        draw();
      }
    });
    canvas.addEventListener('contextmenu', (event) => event.preventDefault());
    canvas.addEventListener('dblclick', (event) => {
      const node = hitNode(event.clientX, event.clientY, pointerPad(event));
      if (!node) return;
      state.transform.x = canvas.clientWidth / 2 - node.x * state.transform.k;
      state.transform.y = canvas.clientHeight / 2 - node.y * state.transform.k;
      draw();
    });

    viewButtons.forEach((button) => {
      button.addEventListener('click', () => setView(button.dataset.view));
    });
    physicsToggle.addEventListener('click', () => setPhysics(!state.physics));
    if (connectSelect) {
      connectSelect.addEventListener('change', () => setConnectMode(connectSelect.value));
    }
    listTable.addEventListener('click', (event) => {
      const row = event.target.closest('[data-node-id]');
      if (row) selectNode(row.dataset.nodeId);
    });
    networkTrigger.addEventListener('click', () => {
      if (networkMenu.hidden) openNetworkMenu();
      else closeNetworkMenu(true);
    });
    networkTrigger.addEventListener('keydown', (event) => {
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp' || event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        openNetworkMenu();
      } else if (event.key === 'Escape') {
        closeNetworkMenu();
      }
    });
    networkMenu.addEventListener('click', (event) => {
      const option = event.target.closest('[data-network]');
      if (!option) return;
      selectNetwork(option.dataset.network);
      closeNetworkMenu(true);
    });
    networkMenu.addEventListener('keydown', (event) => {
      const options = Array.from(networkMenu.querySelectorAll('[data-network]'));
      if (!options.length) return;
      const index = options.indexOf(document.activeElement);
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        const next = event.key === 'ArrowDown'
          ? (index + 1) % options.length
          : (index - 1 + options.length) % options.length;
        options[next].focus();
      } else if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        const target = document.activeElement.closest('[data-network]');
        if (target) {
          selectNetwork(target.dataset.network);
          closeNetworkMenu(true);
        }
      } else if (event.key === 'Escape') {
        event.preventDefault();
        closeNetworkMenu(true);
      } else if (event.key === 'Tab') {
        closeNetworkMenu();
      }
    });
    document.addEventListener('pointerdown', (event) => {
      if (!networkPicker.contains(event.target)) closeNetworkMenu();
    });
    $('#refreshBtn').addEventListener('click', loadGraph);
    $('#fitBtn').addEventListener('click', fitView);
    $('#closeDetails').addEventListener('click', closeDetails);
    search.addEventListener('input', () => {
      state.query = search.value.trim().toLowerCase();
      if (state.viewMode === 'list') renderList();
      else draw();
    });
    search.addEventListener('keydown', (event) => {
      if (event.key !== 'Enter') return;
      const matches = state.nodes.filter(isMatch);
      if (matches.length === 1) selectNode(matches[0].id);
    });
    window.addEventListener('hashchange', () => handleHash());
    window.addEventListener('resize', () => {
      resizeCanvas();
      fitView();
    });
    if ('ResizeObserver' in window) {
      new ResizeObserver(() => {
        resizeCanvas();
        if (state.initialized) fitView();
      }).observe(canvas.parentElement);
    }
  }

  async function boot() {
    const params = new URLSearchParams(window.location.search);
    const fromQuery = params.get('network');
    if (fromQuery) state.network = fromQuery;

    let savedView = null;
    try { savedView = localStorage.getItem('msp-view'); } catch { /* 隐私模式忽略 */ }
    state.viewMode = (params.get('view') || savedView) === 'list' ? 'list' : 'graph';
    applyViewMode();

    let savedPhysics = null;
    try { savedPhysics = localStorage.getItem('msp-physics'); } catch { /* 隐私模式忽略 */ }
    setPhysics((params.get('physics') || savedPhysics) !== '0', { silent: true });

    let savedConnect = null;
    try { savedConnect = localStorage.getItem('msp-connect'); } catch { /* 隐私模式忽略 */ }
    setConnectMode(params.get('connect') || savedConnect || 'overlay', { silent: true });

    // 触摸设备：放大命中半径、标签字号，并切到触摸提示文案
    const coarseQuery = window.matchMedia('(pointer: coarse)');
    const applyCoarse = (matches) => {
      state.coarse = matches;
      document.body.classList.toggle('touch', matches);
    };
    applyCoarse(coarseQuery.matches);
    if (coarseQuery.addEventListener) {
      coarseQuery.addEventListener('change', (event) => {
        applyCoarse(event.matches);
        draw();
      });
    }

    resizeCanvas();
    bindEvents();
    await loadGraph();
    handleHash();
    setInterval(() => {
      if (!document.hidden) loadGraph();
    }, 5000);
    requestAnimationFrame(loop);
  }

  // 仅用于自动化验证（?debug=1），生产页面不暴露
  if (new URLSearchParams(window.location.search).get('debug') === '1') {
    window.__msp = { state, hitNode, screenPoint, selectNode, selectNetwork, visibleNodes,
      setConnectMode, activePointers };
  }

  boot();
})();
