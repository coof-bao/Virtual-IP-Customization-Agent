const API = '';

let sessionId = null;
let pollTimer = null;
let actionPending = false;
// 状态回填序号守卫：只应用「最新发起」的响应，丢弃乱序返回的旧快照，
// 修复生成期间画布回退到 plan_confirm 的问题。
let stateReqSeq = 0;
let stateAppliedSeq = 0;
// 生成计时：给用户「一直在动」的进度感知
let genStartTs = 0;
let genElapsedTimer = null;
// P0 · 绘稿进度诚实化：不再用服务端会「秒冲 83% 再停摆」的进度，
// 改由真实耗时驱动、缓速逼近 95%（真完成会自动切走），并把预期说成区间。
const GEN_ETA_SEC = 100; // 典型绘稿时长，仅用于进度节奏
function genTimePct() {
  if (!genStartTs) return 5;
  const t = (Date.now() - genStartTs) / 1000;
  const frac = 1 - Math.exp(-t / (GEN_ETA_SEC * 0.55)); // 渐近，不会停在某个可疑数字
  return Math.min(95, Math.max(5, Math.round(5 + 90 * frac)));
}
function genElapsedText() {
  if (!genStartTs) return '绘画师开工中…';
  const t = Math.round((Date.now() - genStartTs) / 1000);
  return `已用时 ${t}s · 通常 1–2 分钟，正在真实绘制`;
}
let promptPanelOpen = false;
let selectedProducts = new Set();
let chatExpanded = false;
let chatScrollBeforeExpand = 0;
// 首屏欢迎：逐条揭示（AI LIVE 召唤员 → 稍候 → 角色设计师欢迎），营造 Agent 聊天感
let welcomeIntroPlayed = false;
let welcomeIntroTimers = [];

const MODE_LABELS = {
  welcome: '欢迎 · 选模式',
  upload: '上传参考图',
  reference_grid: '参考图宫格',
  persona_card: '人设确认',
  product_pick: '选择商品',
  brief: '人设 Brief',
  style_pick: '选视觉风格',
  dual_ip: '两个角色选项',
  persona_customize: '角色版定制',
  plan_confirm: '绘稿确认',
  generating: '绘画师绘稿中',
  compare: '对照检查',
  annotate: '返修标注',
  result: '完成',
  voice_generating: '声音设计 · 配音中',
  voice_result: '声音设计 · 完成',
  voice_error: '声音设计 · 失败',
  plate_generating: '直播贴片 · 生成中',
  plate_result: '直播贴片 · 完成',
  plate_error: '直播贴片 · 失败',
  video_generating: '样例视频 · 生成中',
  video_result: '样例视频 · 完成',
  video_error: '样例视频 · 失败',
};

const CASE_LABELS = {
  gifford: '有参考图 · 上传生成',
  joyprotyn: '无参考图 · 从商品构思',
  joy: '无参考图 · 从商品构思',
};

/** GPT-5.5 锁定文案 + image2 样例图（copy-gpt55.json） */
const MODE_CARDS = [
  {
    id: 'gifford',
    badge: '模式 1 · 有参考图',
    name: '有参考图 · 上传生成',
    subtitle: '上传 3 张参考图（正面 / 侧面 / 细节），提炼造型与材质，延展成角色视觉。',
    cta: '上传参考图开始',
    sample_caption: '适合已有视觉方向、想要快速优化角色的场景',
    sample: '/assets/mode_samples/sample_reference.png',
    action: 'case_gifford',
  },
  {
    id: 'joy',
    badge: '模式 2 · 无参考图',
    name: '无参考图 · 从商品构思',
    subtitle: '选择 1–3 个商品后，帮您设计两个角色选项，供您选择。',
    cta: '选择商品开始',
    sample_caption: '适合没有参考图、希望从商品定位出发创作的场景',
    sample: '/assets/mode_samples/sample_product.png',
    action: 'case_joy',
  },
];

const PROGRESS_LINES = [
  '正在理解您的创作需求…',
  '正在提取商品特点与视觉关键词…',
  '正在构思角色性格、造型与配色…',
  '正在生成两个角色选项…',
  '正在整理可供选择的角色方案…',
];

let pendingLocalFiles = [];

/** 风格库 — 与 session meta.selected_style_ids 同步 */
let styleCopy = {};
let styleCatalog = [];
let styleModalOpen = false;
let styleModalTab = 'all';
let styleModalQuery = '';
let styleModalTag = '';
let composerStyleIds = [];
let currentCase = null; // 当前场景：'gifford'(有参考图·1:1) / 'joyprotyn'(无参考图·从0构思)
const STYLE_RECENT_KEY = 'avatars_style_recent';
const STYLE_FAV_KEY = 'avatars_style_favorites';
// 核心逻辑（2026-07-14）：两种模式都只选 1 个视觉风格。
function styleMax() {
  return 1;
}

function loadStylePrefs(key) {
  try {
    return JSON.parse(localStorage.getItem(key)) || [];
  } catch (_) {
    return [];
  }
}

function saveStyleRecent(ids) {
  const prev = loadStylePrefs(STYLE_RECENT_KEY);
  const merged = [...ids, ...prev.filter((x) => !ids.includes(x))].slice(0, 12);
  localStorage.setItem(STYLE_RECENT_KEY, JSON.stringify(merged));
}

async function loadStyleCopy() {
  try {
    const r = await fetch('/copy-styles.json?v=12');
    if (r.ok) styleCopy = await r.json();
  } catch (_) {
    styleCopy = {};
  }
}

function applyStyleCopyToModal() {
  const c = styleCopy;
  const title = document.getElementById('style-modal-title');
  const sub = document.getElementById('style-modal-sub');
  const search = document.getElementById('style-search');
  const confirm = document.getElementById('style-confirm-btn');
  if (title && c.modal_title) title.textContent = c.modal_title;
  if (sub && c.modal_subtitle) sub.textContent = c.modal_subtitle;
  if (search && c.search_placeholder) search.placeholder = c.search_placeholder;
  if (confirm && c.confirm_btn) confirm.textContent = c.confirm_btn;
  document.querySelectorAll('.style-tab').forEach((btn) => {
    const t = btn.dataset.tab;
    if (t === 'all' && c.tab_all) btn.textContent = c.tab_all;
    if (t === 'mine' && c.tab_mine) btn.textContent = c.tab_mine;
    if (t === 'recent' && c.tab_recent) btn.textContent = c.tab_recent;
  });
}

async function fetchStyleCatalog() {
  const params = new URLSearchParams();
  if (styleModalQuery) params.set('q', styleModalQuery);
  if (styleModalTag && styleModalTab === 'all') params.set('tag', styleModalTag);
  const data = await api(`/api/styles?${params}`);
  let styles = data.styles || [];
  if (styleModalTab === 'mine') {
    const fav = loadStylePrefs(STYLE_FAV_KEY);
    styles = styles.filter((s) => fav.includes(s.style_id));
  } else if (styleModalTab === 'recent') {
    const recent = loadStylePrefs(STYLE_RECENT_KEY);
    styles = styles.filter((s) => recent.includes(s.style_id));
    styles.sort((a, b) => recent.indexOf(a.style_id) - recent.indexOf(b.style_id));
  }
  styleCatalog = styles;
  renderStyleTagBar(data.tags || []);
  renderStyleGrid();
  const sub = document.getElementById('style-modal-sub');
  if (sub && styleModalTab === 'all' && !styleModalQuery && !styleModalTag) {
    sub.textContent = `${data.total || styles.length} 种风格 · 按品类筛选 · 点选卡片确定视觉方向`;
  }
  return data;
}

function renderStyleTagBar(tags) {
  const bar = document.getElementById('style-tag-bar');
  if (!bar) return;
  if (styleModalTab !== 'all') {
    bar.innerHTML = '';
    return;
  }
  bar.innerHTML = '';
  const allBtn = el('button', `style-tag${!styleModalTag ? ' on' : ''}`, '全部标签');
  allBtn.type = 'button';
  allBtn.onclick = () => {
    styleModalTag = '';
    fetchStyleCatalog();
  };
  bar.appendChild(allBtn);
  tags.forEach((tag) => {
    const b = el('button', `style-tag${styleModalTag === tag ? ' on' : ''}`, escapeHtml(tag));
    b.type = 'button';
    b.onclick = () => {
      styleModalTag = styleModalTag === tag ? '' : tag;
      fetchStyleCatalog();
    };
    bar.appendChild(b);
  });
}

function renderStyleGrid() {
  const grid = document.getElementById('style-grid');
  if (!grid) return;
  grid.innerHTML = '';
  const c = styleCopy;
  const emptyMine = c.empty_mine || '暂无我的风格';
  const emptyRecent = c.empty_recent || '暂无最近使用';
  const genLabel = c.generating_label || '样图生成中';

  // 首格「上传风格」入口
  if (styleModalTab === 'all' && !styleModalQuery && !styleModalTag) {
    const up = el('div', 'style-card style-card-upload');
    up.innerHTML = `<div class="suc-plus">+</div><div class="suc-txt">上传自定义风格</div>`;
    up.onclick = () => showToast('上传自定义风格即将开放 · 可先从下方精选风格挑选');
    grid.appendChild(up);
  }

  if (!styleCatalog.length) {
    if (!grid.children.length)
      grid.innerHTML = `<div class="style-empty">${escapeHtml(styleModalTab === 'mine' ? emptyMine : styleModalTab === 'recent' ? emptyRecent : '暂无匹配风格')}</div>`;
    updateStyleSelectedLabel();
    return;
  }

  styleCatalog.forEach((s) => {
    const on = composerStyleIds.includes(s.style_id);
    const card = el('div', `style-card${on ? ' on' : ''}`);
    const thumb = el('div', 'style-thumb');
    if (s.preview_url && s.status === 'ready') {
      const img = document.createElement('img');
      img.src = s.preview_url;
      img.alt = s.name_cn;
      img.loading = 'lazy';
      thumb.appendChild(img);
    } else {
      thumb.classList.add('placeholder');
      thumb.textContent = genLabel;
    }
    if ((s.gallery && s.gallery.length) || s.preview_url) {
      thumb.appendChild(el('span', 'style-thumb-eye', '👁 预览'));
    }
    card.appendChild(thumb);
    const body = el('div', 'style-card-body');
    const desc = s.description && s.description !== s.name_cn ? s.description : '';
    body.innerHTML = `
      <h4>${escapeHtml(s.name_cn)}</h4>
      ${desc ? `<p class="style-card-desc">${escapeHtml(desc)}</p>` : ''}
      <div class="style-card-tags">${(s.tags || []).slice(0, 3).map((t) => `<span>${escapeHtml(t)}</span>`).join('')}</div>`;
    card.appendChild(body);
    // 点卡片：选用 + 在下方详情条展示该风格的多张预览
    card.onclick = () => {
      toggleComposerStyle(s.style_id);
      showStyleDetail(s);
    };
    if ((s.gallery && s.gallery.length) || s.preview_url) {
      card.onmouseenter = () =>
        showStylePreview(card, {
          title: s.name_cn,
          gallery: s.gallery,
          cover: s.preview_url,
          hint: (s.tags || []).slice(0, 3).join(' · '),
        });
      card.onmouseleave = hideStylePreview;
    }
    grid.appendChild(card);
  });
  // 若已选风格，默认在详情条展示它的多张预览
  const selId = composerStyleIds[0];
  const selStyle = selId ? styleCatalog.find((x) => x.style_id === selId) : null;
  if (selStyle) showStyleDetail(selStyle);
  else hideStyleDetail();
  updateStyleSelectedLabel();
}

/** 风格详情条：点卡片后在弹框底部展示该风格的多张模板预览（图14） */
function showStyleDetail(s) {
  const box = document.getElementById('style-detail');
  if (!box) return;
  const gal = (s.gallery || []).filter((g) => g && g.url).slice(0, 8);
  const imgs = gal.length ? gal.map((g) => g.url) : s.preview_url ? [s.preview_url] : [];
  if (!imgs.length) {
    hideStyleDetail();
    return;
  }
  hideStylePreview();
  const on = composerStyleIds.includes(s.style_id);
  box.hidden = false;
  box.innerHTML = `
    <div class="sd-hd">
      <div class="sd-title">${escapeHtml(s.name_cn)} · 风格模板预览 <span class="sd-count">${imgs.length} 张</span></div>
      <button type="button" class="sd-use${on ? ' on' : ''}" data-id="${escapeHtml(s.style_id)}">${on ? '已选用 ✓' : '用这个风格'}</button>
    </div>
    <div class="sd-row">${imgs.map((u) => `<img src="${escapeHtml(u)}" alt="" loading="lazy"/>`).join('')}</div>`;
  const useBtn = box.querySelector('.sd-use');
  useBtn.onclick = () => {
    if (!composerStyleIds.includes(s.style_id)) toggleComposerStyle(s.style_id);
    showStyleDetail(s);
  };
  box.querySelectorAll('.sd-row img').forEach((im) => {
    im.onclick = () => openLightbox(im.src);
  });
}

function hideStyleDetail() {
  const box = document.getElementById('style-detail');
  if (box) {
    box.hidden = true;
    box.innerHTML = '';
  }
}

function toggleComposerStyle(styleId) {
  const idx = composerStyleIds.indexOf(styleId);
  const mx = styleMax();
  if (idx >= 0) composerStyleIds.splice(idx, 1);
  else if (mx === 1) composerStyleIds = [styleId]; // 单选（场景1）：再点其它风格 → 直接替换
  else if (composerStyleIds.length < mx) composerStyleIds.push(styleId);
  else {
    showToast(`最多选择 ${mx} 个风格`);
    return;
  }
  renderStyleGrid();
  updateComposerStylePill();
}

function styleNameById(id) {
  const hit = styleCatalog.find((s) => s.style_id === id);
  return hit?.name_cn || id;
}

function updateStyleSelectedLabel() {
  const label = document.getElementById('style-selected-label');
  const confirm = document.getElementById('style-confirm-btn');
  const prefix = styleCopy.selected_prefix || '已选：';
  const names = composerStyleIds.map((id) => styleNameById(id)).filter(Boolean);
  if (label) label.textContent = names.length ? `${prefix}${names.join(' · ')}` : prefix;
  const mx = styleMax();
  if (confirm) {
    // 场景1：单选，选到 1 个即可确认；场景2：需恰好 2 个
    confirm.disabled = mx === 1 ? composerStyleIds.length !== 1 : composerStyleIds.length !== mx;
    confirm.textContent =
      mx === 1 ? '用这个风格' : `确认风格选择（需选 ${mx} 项）`;
  }
}

function updateComposerStylePill() {
  const pill = document.getElementById('skill-style');
  if (!pill) return;
  // 工具条恒显纯「风格」，已选只用小圆点提示，不塞风格名。
  pill.textContent = '风格';
  pill.classList.toggle('has-style', composerStyleIds.length > 0);
  if (composerStyleIds.length) {
    pill.title = `已选：${composerStyleIds.map((id) => styleNameById(id)).join(' · ')}`;
  } else {
    pill.removeAttribute('title');
  }
}

async function openStyleModal() {
  styleModalOpen = true;
  document.getElementById('style-modal-backdrop').hidden = false;
  document.getElementById('style-modal').hidden = false;
  applyStyleCopyToModal();
  await fetchStyleCatalog();
  updateStyleSelectedLabel();
}

function closeStyleModal() {
  styleModalOpen = false;
  hideStylePreview();
  hideStyleDetail();
  document.getElementById('style-modal-backdrop').hidden = true;
  document.getElementById('style-modal').hidden = true;
}

// ── AI LIVE 召唤层：Agent 列表弹层 ──────────────────────────────
let agentPanelOpen = false;
let agentPanelTab = '全部';
const AGENT_DEP_LABELS = { character: '角色', product: '商品', voice: '声音', plate: '贴片' };
// 分类页签：贴合 AI LIVE 数字人直播电商生产链路
const AGENT_TABS = ['全部', '我的', '数字人形象', '直播配音', '直播场景', '短视频带货'];
// 技能 → 分类标签（客户端过滤用）
const SKILL_CATS = {
  character: ['我的', '数字人形象'],
  voice: ['我的', '直播配音'],
  plate: ['我的', '直播场景'],
  video: ['我的', '短视频带货'],
};
// 技能 → 专属图标（gpt-image-2 生成的统一 3D app 图标）
const SKILL_THUMBS = {
  character: '/assets/skill_icons/character.png?v=35',
  voice: '/assets/skill_icons/voice.png?v=35',
  plate: '/assets/skill_icons/plate.png?v=35',
  video: '/assets/skill_icons/video.png?v=35',
};

function renderAgentTabs() {
  const bar = document.getElementById('agent-panel-tabs');
  if (!bar) return;
  bar.innerHTML = '';
  for (const t of AGENT_TABS) {
    const b = el('button', `agent-tab${t === agentPanelTab ? ' active' : ''}`, t);
    b.type = 'button';
    b.onclick = () => {
      agentPanelTab = t;
      renderAgentTabs();
      renderAgentList();
    };
    bar.appendChild(b);
  }
}

function renderAgentList() {
  const box = document.getElementById('agent-panel-list');
  if (!box) return;
  const assets = window.lastAssets || {};
  let items = [];
  if (window.CHARACTER_AGENT) items.push(window.CHARACTER_AGENT);
  for (const a of window.AGENT_REGISTRY || []) items.push(a);

  // 分类过滤（全部 → 不过滤）
  if (agentPanelTab !== '全部') {
    items = items.filter((a) => (SKILL_CATS[a.key] || []).includes(agentPanelTab));
  }

  box.innerHTML = '';
  if (!items.length) {
    box.appendChild(el('div', 'agent-empty', '该分类下暂无技能 · 敬请期待'));
    return;
  }
  for (const a of items) {
    const isCharacter = a.key === 'character';
    const missing = (a.depends || []).filter((d) => !assets[d]);
    const btn = el('button', 'agent-item');
    btn.type = 'button';
    let stateHtml = '';
    if (isCharacter) {
      btn.classList.add('active');
      stateHtml = '<span class="agent-item-tick on">✓</span>';
    } else if (missing.length) {
      btn.classList.add('locked');
      const need = missing.map((d) => AGENT_DEP_LABELS[d] || d).join(' + ');
      stateHtml = `<span class="agent-item-badge locked">需先有${escapeHtml(need)}</span>`;
    } else {
      stateHtml = '<span class="agent-item-badge ready">就绪 · 点选</span>';
    }
    const thumbUrl = a.thumb || SKILL_THUMBS[a.key];
    const thumbHtml = thumbUrl
      ? `<span class="agent-item-thumb"><img src="${escapeHtml(thumbUrl)}" alt="" loading="lazy"/></span>`
      : `<span class="agent-item-thumb">${escapeHtml(a.icon || '🧩')}</span>`;
    btn.innerHTML = `
      ${thumbHtml}
      <span class="agent-item-body">
        <span class="agent-item-name">${escapeHtml(a.display || a.key)}</span>
        <span class="agent-item-desc">${escapeHtml(a.desc || '')}</span>
      </span>
      ${stateHtml}`;
    btn.onclick = () => onPickAgent(a.key);
    box.appendChild(btn);
  }
}

function openAgentPanel() {
  agentPanelOpen = true;
  renderAgentTabs();
  renderAgentList();
  document.getElementById('agent-panel-backdrop').hidden = false;
  document.getElementById('agent-panel').hidden = false;
}

function closeAgentPanel() {
  agentPanelOpen = false;
  document.getElementById('agent-panel-backdrop').hidden = true;
  document.getElementById('agent-panel').hidden = true;
}

function onPickAgent(key) {
  closeAgentPanel();
  if (key === 'character') return; // 角色设计即主链路，已在此
  if (actionPending) return;
  const meta = (window.AGENT_REGISTRY || []).find((a) => a.key === key);
  sendAction({ type: 'quick_reply', value: `agent:${key}`, label: `召唤 ${meta ? meta.display : key}` });
}

async function confirmStyleSelection() {
  if (!composerStyleIds.length) return;
  saveStyleRecent(composerStyleIds);
  updateComposerStylePill();
  if (sessionId) {
    try {
      const s = await api(`/api/sessions/${sessionId}/actions`, {
        method: 'POST',
        body: JSON.stringify({ type: 'style_select', style_ids: [...composerStyleIds] }),
      });
      renderState(s);
    } catch (e) {
      showToast(String(e.message || e));
    }
  }
  closeStyleModal();
  showToast(styleCopy.confirm_styles_hint || '风格已选定');
}

function syncComposerStylesFromSession(meta) {
  const ids = meta?.selected_style_ids || meta?.selected_styles || [];
  if (Array.isArray(ids) && ids.length) {
    composerStyleIds = [...ids];
    updateComposerStylePill();
  }
}

const SLOT_HINTS = ['正面', '侧面', '细节'];

async function api(path, opts = {}) {
  const r = await fetch(API + path, {
    headers: { 'Content-Type': 'application/json', ...opts.headers },
    ...opts,
  });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

function el(tag, cls, html) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (html != null) e.innerHTML = html;
  return e;
}

function escapeHtml(s) {
  return String(s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

// 风格样例 hover 预览（弹层卡片 & 聊天风格 chip 通用）：纯视觉、不拦截鼠标
let _stylePreviewEl = null;
function ensureStylePreview() {
  if (_stylePreviewEl) return _stylePreviewEl;
  const box = document.createElement('div');
  box.id = 'style-preview-pop';
  box.hidden = true;
  document.body.appendChild(box);
  _stylePreviewEl = box;
  return box;
}

function showStylePreview(anchor, opts) {
  const { title = '', gallery = [], cover = '', hint = '' } = opts || {};
  const imgs = (gallery && gallery.length ? gallery.map((g) => g.url) : cover ? [cover] : []).slice(0, 4);
  if (!imgs.length) return;
  const box = ensureStylePreview();
  box.innerHTML = `
    <div class="sp-title">${escapeHtml(title)}</div>
    ${hint ? `<div class="sp-hint">${escapeHtml(hint)}</div>` : ''}
    <div class="sp-grid">${imgs.map((u) => `<img src="${escapeHtml(u)}" alt="" loading="lazy"/>`).join('')}</div>
    <div class="sp-foot">同风格样例 · 点卡片选用</div>`;
  box.hidden = false;
  const r = anchor.getBoundingClientRect();
  const pw = 260;
  let left = r.right + 10;
  if (left + pw > window.innerWidth - 8) left = Math.max(8, r.left - pw - 10);
  let top = r.top;
  box.style.left = left + 'px';
  // 先显示再量高，避免超出视口底部
  const ph = box.offsetHeight;
  if (top + ph > window.innerHeight - 8) top = Math.max(8, window.innerHeight - ph - 8);
  box.style.top = top + 'px';
}

function hideStylePreview() {
  if (_stylePreviewEl) _stylePreviewEl.hidden = true;
}

function openLightbox(src) {
  if (!src) return;
  const box = document.getElementById('lightbox');
  const img = document.getElementById('lightbox-img');
  img.src = src;
  box.classList.add('open');
}

function closeLightbox() {
  document.getElementById('lightbox').classList.remove('open');
  document.getElementById('lightbox-img').src = '';
}

function setChatExpanded(on) {
  const studio = document.getElementById('studio');
  const messages = document.getElementById('messages');
  const btn = document.getElementById('chat-expand-btn');
  const backdrop = document.getElementById('chat-expand-backdrop');
  if (on) {
    chatScrollBeforeExpand = messages.scrollTop;
    studio.classList.add('chat-expanded');
    if (backdrop) backdrop.hidden = false;
    chatExpanded = true;
    if (btn) btn.title = '缩小聊天';
    requestAnimationFrame(() => {
      messages.scrollTop = chatScrollBeforeExpand;
    });
  } else {
    studio.classList.remove('chat-expanded');
    if (backdrop) backdrop.hidden = true;
    chatExpanded = false;
    if (btn) btn.title = '放大聊天';
    requestAnimationFrame(() => {
      messages.scrollTop = chatScrollBeforeExpand;
    });
  }
}

function painterSceneLine(progress, line) {
  if (line) return line;
  if (progress < 15) return PROGRESS_LINES[0] || '绘画师正在打开颜料盒，挑选今日配色…';
  if (progress < 30) return PROGRESS_LINES[1] || '正在铺开画纸，固定竖版构图…';
  if (progress < 50) return PROGRESS_LINES[2] || '绘画师正弯着腰紧密勾线，轮廓渐渐清晰…';
  if (progress < 70) return '颜料已经铺上去啦，正在做柔和晕染…';
  if (progress < 90) return PROGRESS_LINES[3] || '绘画师在做最后微调，检查表情与手势区…';
  return PROGRESS_LINES[4] || '马上就能请您对照啦！';
}

function renderCanvasActions(actions, onClick) {
  if (!actions?.length) return null;
  const bar = el('div', 'canvas-actions');
  actions.forEach((a) => {
    const btn = el('button', `canvas-btn${a.primary ? ' primary' : ''}${a.disabled ? ' disabled' : ''}`, escapeHtml(a.label));
    btn.type = 'button';
    btn.disabled = !!a.disabled || actionPending;
    if (!a.disabled && !actionPending) {
      btn.onclick = () => {
        if (actionPending || btn.disabled) return;
        // 点击即时禁用整条按钮栏，避免生成期间重复提交（配合后端幂等双保险）
        bar.querySelectorAll('button').forEach((b) => (b.disabled = true));
        btn.classList.add('is-busy');
        onClick(a.id);
      };
    }
    bar.appendChild(btn);
  });
  return bar;
}

function renderUploadPanel(canvas, state) {
  const wrap = el('div', 'upload-panel');
  const count = canvas.upload_count || 0;
  const required = canvas.upload_required || 3;
  wrap.innerHTML = `<div class="upload-hd"><span class="badge-role">角色设计师</span><h3>上传商家参考图</h3><p class="upload-counter">${count}/${required} · 请从本机选择</p></div>`;
  const grid = el('div', 'upload-slots');
  const slots = canvas.upload_slots || [null, null, null];
  slots.forEach((slot, i) => {
    const cell = el('div', `upload-slot${slot ? ' filled' : ''}`);
    cell.innerHTML = `<span class="slot-num">${i + 1}</span><span class="slot-hint">${SLOT_HINTS[i] || '参考'}</span>`;
    if (slot?.url) {
      const img = document.createElement('img');
      img.src = slot.url + '?t=' + Date.now();
      cell.appendChild(img);
      const del = el('button', 'slot-del', '×');
      del.type = 'button';
      del.onclick = (e) => {
        e.stopPropagation();
        deleteUpload(i);
      };
      cell.appendChild(del);
    } else {
      cell.innerHTML += `<p class="slot-cta">点击或拖拽</p>`;
      const input = document.createElement('input');
      input.type = 'file';
      input.accept = 'image/jpeg,image/png,image/heic,image/heif,.heic,.heif';
      input.hidden = true;
      input.onchange = () => {
        if (input.files?.[0]) uploadFile(i, input.files[0]);
      };
      cell.onclick = () => input.click();
      cell.ondragover = (e) => {
        e.preventDefault();
        cell.classList.add('drag');
      };
      cell.ondragleave = () => cell.classList.remove('drag');
      cell.ondrop = (e) => {
        e.preventDefault();
        cell.classList.remove('drag');
        if (e.dataTransfer.files?.[0]) uploadFile(i, e.dataTransfer.files[0]);
      };
      cell.appendChild(input);
    }
    grid.appendChild(cell);
  });
  wrap.appendChild(grid);
  if (state.meta?.analyzing) {
    wrap.appendChild(el('div', 'analyzing-banner', '⏳ 角色设计师 识图中…约 15–30 秒'));
  }
  return wrap;
}

function renderReferenceGrid(urls) {
  const wrap = el('div', 'ref-grid-panel');
  wrap.innerHTML = `<div class="upload-hd"><span class="badge-role">艺术总监</span><h3>商家原图 · 参考宫格</h3></div>`;
  const g = el('div', 'ref-grid');
  (urls || []).forEach((url, i) => {
    const cell = el('div', 'ref-cell');
    cell.innerHTML = `<span class="ref-label">图 ${i + 1}</span>`;
    const img = document.createElement('img');
    img.src = url;
    cell.appendChild(img);
    g.appendChild(cell);
  });
  wrap.appendChild(g);
  return wrap;
}

function renderProductPick(canvas) {
  const wrap = el('div', 'product-panel');
  wrap.innerHTML = `<div class="upload-hd"><span class="badge-role">艺术总监</span><h3>选择主推商品</h3><p>可多选 1–3 个 SKU</p></div>`;
  const grid = el('div', 'product-grid');
  (canvas.products || []).forEach((p) => {
    const on = selectedProducts.has(p.product_id);
    const card = el('div', `product-card${on ? ' selected' : ''}`);
    card.innerHTML = `
      ${p.image_url ? `<img src="${p.image_url}" alt=""/>` : '<div class="no-img">SKU</div>'}
      <div class="pc-body">
        <h4>${escapeHtml(p.name_en)}</h4>
        <p class="pc-zh">${escapeHtml(p.name_zh)} · ${escapeHtml(p.sku || '')}</p>
        <ul>${(p.selling_points || []).slice(0, 2).map((s) => `<li>${escapeHtml(s)}</li>`).join('')}</ul>
      </div>
      <div class="pc-check">${on ? '✓' : ''}</div>`;
    card.onclick = () => toggleProduct(p.product_id);
    grid.appendChild(card);
  });
  wrap.appendChild(grid);
  return wrap;
}

async function toggleProduct(pid) {
  if (selectedProducts.has(pid)) selectedProducts.delete(pid);
  else if (selectedProducts.size < 3) selectedProducts.add(pid);
  else {
    showToast('最多选择 3 个商品');
    return;
  }
  await sendAction({ type: 'product_select', product_ids: [...selectedProducts] }, false);
}

async function uploadFile(slot, file) {
  if (!sessionId) return;
  setPending(true, '优化图片…');
  let payload = file;
  let fname = file.name || 'upload.jpg';
  try {
    const p = await preprocessImage(file);
    payload = p.blob;
    fname = p.filename;
  } catch (_) {
    /* 回退原图 */
  }
  setPending(true, '上传中…');
  const fd = new FormData();
  fd.append('file', payload, fname);
  fd.append('slot', String(slot));
  try {
    const r = await fetch(`/api/sessions/${sessionId}/upload`, { method: 'POST', body: fd });
    if (!r.ok) throw new Error(await r.text());
    const s = await r.json();
    setPending(!!s.meta?.analyzing || !!s.meta?.generating, s.meta?.analyzing ? '识图中…' : '');
    renderState(s);
  } catch (e) {
    showToast(String(e.message || e));
    setPending(false);
  }
}

async function deleteUpload(slot) {
  if (!sessionId) return;
  setPending(true, '处理中…');
  try {
    const r = await fetch(`/api/sessions/${sessionId}/upload/${slot}`, { method: 'DELETE' });
    if (!r.ok) throw new Error(await r.text());
    renderState(await r.json());
    setPending(false);
  } catch (e) {
    showToast(String(e.message || e));
    setPending(false);
  }
}

function renderArtboard(opts) {
  const {
    tag = '角色设定板',
    imageUrl = null,
    prompt = '',
    generating = false,
    progress = 0,
    painterLine = '',
    refUrl = null,
    refUrls = [],
    clickable = true,
  } = opts;

  const board = el('div', 'artboard');
  board.innerHTML = `
    <div class="artboard-hd">
      <span class="ab-name">${escapeHtml(window.PAINTER_DISPLAY_NAME || '绘画师')} · 角色设定板</span>
      <span class="ab-tag">${escapeHtml(tag)}</span>
    </div>`;

  if (generating) {
    if (!genStartTs) genStartTs = Date.now(); // 保证首帧就有真实计时基线
    const pct = genTimePct();
    const studio = el('div', 'painter-studio');
    studio.innerHTML = `
      <div class="studio-visual">
        <div class="studio-paper"><div class="paper-icon">📄</div><p class="studio-mini">铺开画纸</p></div>
        <div class="studio-palette"><div class="palette-dots"><i></i><i></i><i></i><i></i><i></i></div><p class="studio-mini">打开颜料</p></div>
      </div>
      <p class="studio-main" id="gen-line">${escapeHtml(painterSceneLine(pct, painterLine))}</p>
      <div class="studio-bar is-live"><i id="gen-bar" style="width:${pct}%"></i></div>
      <div class="studio-meter"><span class="studio-pct" id="gen-pct">${pct}%</span><span class="studio-elapsed" id="gen-elapsed">${genElapsedText()}</span></div>`;
    board.appendChild(studio);
    if (prompt) board.appendChild(buildPromptPanel(prompt, true));
    return board;
  }

  if (refUrls.length && imageUrl) {
    const compare = el('div', 'compare-split');
    const left = el('div', 'compare-col selected');
    left.innerHTML = `<div class="compare-label mint">角色版定制</div>`;
    const imgL = document.createElement('img');
    imgL.src = imageUrl + '?t=' + Date.now();
    left.appendChild(imgL);
    const right = el('div', 'compare-col');
    right.innerHTML = `<div class="compare-label">商家原图</div>`;
    const rg = el('div', 'compare-refs');
    refUrls.forEach((u) => {
      const im = document.createElement('img');
      im.src = u;
      rg.appendChild(im);
    });
    right.appendChild(rg);
    compare.appendChild(left);
    compare.appendChild(right);
    board.appendChild(compare);
    if (prompt) board.appendChild(buildPromptPanel(prompt, promptPanelOpen));
    return board;
  }

  const wrap = el('div', 'artboard-image-wrap');
  if (imageUrl) {
    const img = document.createElement('img');
    img.src = imageUrl + '?t=' + Date.now();
    wrap.appendChild(img);
    if (clickable && prompt) {
      const hint = el('div', 'click-hint', promptPanelOpen ? '再次点击收起 Prompt' : '点击查看本次绘稿 Prompt');
      wrap.appendChild(hint);
      wrap.onclick = () => {
        promptPanelOpen = !promptPanelOpen;
        const panel = board.querySelector('.artboard-prompt');
        if (panel) panel.classList.toggle('hidden', !promptPanelOpen);
        hint.textContent = promptPanelOpen ? '再次点击收起 Prompt' : '点击查看本次绘稿 Prompt';
      };
    }
  } else {
    wrap.innerHTML = `<p class="wait-hint">等待绘画师出稿…</p>`;
  }
  board.appendChild(wrap);
  if (refUrl) {
    const strip = el('div', 'ref-strip');
    strip.innerHTML = `<img src="${refUrl}" alt="ref"/><span>参考对照</span>`;
    board.appendChild(strip);
  }
  if (prompt) board.appendChild(buildPromptPanel(prompt, !clickable || promptPanelOpen));
  return board;
}

function buildPromptPanel(prompt, open, opts) {
  const { editable = false, overridden = false } = opts || {};
  const panel = el('div', `artboard-prompt${open ? '' : ' hidden'}`);
  const title = editable ? '高级 · 完整提示词（可编辑）' : '提示词 · 完整';
  const head = el('div', 'prompt-hd');
  head.innerHTML = `
    <span class="prompt-title">${escapeHtml(title)}${overridden ? '<em class="prompt-edited">已手改</em>' : ''}</span>
    <span class="prompt-tools">
      <button type="button" class="prompt-btn" data-act="copy">复制</button>
      ${editable ? '<button type="button" class="prompt-btn" data-act="save">保存改动</button><button type="button" class="prompt-btn" data-act="reset">恢复默认</button>' : ''}
      <button type="button" class="prompt-btn" data-act="expand">展开全部</button>
    </span>`;
  panel.appendChild(head);

  let bodyEl;
  if (editable) {
    bodyEl = document.createElement('textarea');
    bodyEl.className = 'prompt-edit';
    bodyEl.value = prompt;
    bodyEl.spellcheck = false;
  } else {
    bodyEl = document.createElement('pre');
    bodyEl.textContent = prompt;
  }
  panel.appendChild(bodyEl);

  head.querySelector('[data-act="copy"]').onclick = () => {
    const text = editable ? bodyEl.value : prompt;
    copyText(text);
  };
  const expandBtn = head.querySelector('[data-act="expand"]');
  expandBtn.onclick = () => {
    const on = panel.classList.toggle('expanded');
    expandBtn.textContent = on ? '收起' : '展开全部';
  };
  if (editable) {
    head.querySelector('[data-act="save"]').onclick = () =>
      sendAction({ type: 'prompt_edit', text: bodyEl.value }, false);
    head.querySelector('[data-act="reset"]').onclick = () =>
      sendAction({ type: 'prompt_reset' }, false);
  }
  return panel;
}

function copyText(text) {
  const done = () => showToast('已复制提示词');
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(done).catch(() => fallbackCopy(text, done));
  } else {
    fallbackCopy(text, done);
  }
}

function fallbackCopy(text, done) {
  const ta = document.createElement('textarea');
  ta.value = text;
  ta.style.position = 'fixed';
  ta.style.opacity = '0';
  document.body.appendChild(ta);
  ta.select();
  try {
    document.execCommand('copy');
    done();
  } catch (e) {
    showToast('复制失败，请手动选择');
  }
  document.body.removeChild(ta);
}

function renderPersonaCard(brief, refUrls, actions) {
  const wrap = el('div', 'persona-card');
  const desc = brief?.character_brief_zh || brief?.character_description || '';
  const caps = ['正面', '侧面', '细节'];
  const refs = (refUrls || [])
    .map(
      (u, i) =>
        `<figure class="persona-ref"><img src="${escapeHtml(u)}" alt="${escapeHtml(caps[i] || '参考图')}" data-lightbox="${escapeHtml(u)}"/><figcaption>${escapeHtml(caps[i] || '参考')}</figcaption></figure>`
    )
    .join('');
  // 版式：说明在上（整宽好读），参考图 3 列在下（大图、可点开核对 1:1）
  wrap.innerHTML = `
    <div class="persona-hd"><span class="badge-role gold">角色设计师</span><h3>${escapeHtml(brief?.host_name || '角色')}</h3></div>
    <div class="persona-body">
      <div class="persona-text"><pre>${escapeHtml(desc)}</pre></div>
      ${refs ? `<div class="persona-refs">${refs}</div>` : ''}
    </div>`;
  wrap.querySelectorAll('.persona-ref img').forEach((img) => {
    img.onclick = () => openLightbox(img.dataset.lightbox);
  });
  const bar = renderCanvasActions(actions, canvasAction);
  if (bar) wrap.appendChild(bar);
  return wrap;
}

function renderPlanConfirm(canvas, prompt) {
  const wrap = el('div', 'plan-confirm');
  const styles = (canvas.selected_styles || []).map((s) => `<span class="pill-style">${escapeHtml(s)}</span>`).join('');
  const persona = (canvas.persona_labels || []).map((s) => `<span class="pill-style alt">${escapeHtml(s)}</span>`).join('');
  wrap.innerHTML = `
    <div class="persona-hd"><span class="badge-role gold">角色设计师</span><h3>绘稿前确认</h3></div>
    <p class="plan-desc">商家朋友，风格与角色版定制已锁定。点击下方确认后，${escapeHtml(window.PAINTER_DISPLAY_NAME || '绘画师')}才会开工。</p>
    <div class="plan-line"><span class="plan-k">视觉风格</span>${styles || '<span class="pill-style">默认</span>'}</div>
    ${persona ? `<div class="plan-line"><span class="plan-k">定制重点</span>${persona}</div>` : ''}
    <div class="plan-line"><span class="plan-k">标配模块</span><span class="pill-style ghost">五视图</span><span class="pill-style ghost">细节图</span></div>`;
  const fullPrompt = canvas.prompt_full || prompt;
  if (fullPrompt) {
    // 折叠开关（默认收起）：面板自身 hidden 时其内部按钮也不可见，
    // 故在外层放一个可见触发器，一键展开可编辑/复制/恢复默认。
    const panel = buildPromptPanel(fullPrompt, false, {
      editable: !!canvas.prompt_editable,
      overridden: !!canvas.prompt_overridden,
    });
    const toggle = el('button', 'plan-prompt-toggle');
    toggle.type = 'button';
    const collapsedTxt = `高级 · 查看/编辑完整提示词${canvas.prompt_overridden ? ' · 已手改' : ''} ▾`;
    toggle.textContent = collapsedTxt;
    toggle.onclick = () => {
      const hidden = panel.classList.toggle('hidden');
      toggle.textContent = hidden ? collapsedTxt : '收起完整提示词 ▴';
    };
    wrap.appendChild(toggle);
    wrap.appendChild(panel);
  }
  const bar = renderCanvasActions(canvas.canvas_actions, canvasAction);
  if (bar) wrap.appendChild(bar);
  return wrap;
}

let personaCatalog = null;

function renderPersonaCustomize(canvas) {
  const p = canvas.persona || { dimensions: [], selections: [], max_dims: 2, min_dims: 1, common: {} };
  personaCatalog = p;
  const sels = p.selections || [];
  const selOf = (dim) => sels.find((s) => s.dim === dim) || null;
  const openCount = sels.length; // 已展开维度数

  const wrap = el('div', 'persona-custom');
  const common = p.common || {};
  const views = (common.views || []).map((v) => `<span>${escapeHtml(v)}</span>`).join('');
  const details = (common.details || []).map((v) => `<span>${escapeHtml(v)}</span>`).join('');
  wrap.innerHTML = `
    <div class="persona-hd"><span class="badge-role gold">角色设计师</span><h3>角色版定制</h3></div>
    <div class="pc-common">
      <div class="pc-common-hd">✅ 标配模块（始终产出，无需选）</div>
      <div class="pc-common-row"><b>五视图</b>${views}</div>
      <div class="pc-common-row"><b>细节图</b>${details}</div>
    </div>
    <div class="pc-pick-hd">挑 <b>1–2</b> 个维度（点标题展开），每维可 <b>多选</b> 或 <b>自定义</b> <span class="pc-count">已展开 ${openCount}/${p.max_dims} 维度</span></div>`;

  const dimsWrap = el('div', 'pc-dims');
  (p.dimensions || []).forEach((dim) => {
    const sel = selOf(dim.id);
    const on = !!sel;
    const dis = !on && openCount >= p.max_dims;
    const values = (sel && sel.values) || [];
    const custom = (sel && sel.custom) || [];
    const sec = el('div', `pc-dim${on ? ' on' : ''}${dis ? ' locked' : ''}`);

    const head = `
      <div class="pc-dim-hd" data-dim="${escapeHtml(dim.id)}" role="button" tabindex="0">
        <span class="pc-dim-name"><i class="pc-check${on ? ' on' : ''}"></i>${escapeHtml(dim.label)}</span>
        ${on ? `<span class="pc-dim-tick">已选 ${values.length + custom.length} 项</span>` : dis ? '<span class="pc-dim-lock">已开 2 维</span>' : '<span class="pc-dim-add">点击展开</span>'}
      </div>`;

    let bodyHtml = '';
    if (on) {
      const opts = dim.options
        .map(
          (o) =>
            `<button type="button" class="pc-opt${values.includes(o.id) ? ' sel' : ''}" data-dim="${escapeHtml(dim.id)}" data-val="${escapeHtml(o.id)}">${escapeHtml(o.label)}</button>`
        )
        .join('');
      const customChips = custom
        .map(
          (c) =>
            `<span class="pc-custom-chip">${escapeHtml(c)}<i class="pc-custom-x" data-dim="${escapeHtml(dim.id)}" data-text="${escapeHtml(c)}">×</i></span>`
        )
        .join('');
      bodyHtml = `
        <div class="pc-opts">${opts}</div>
        <div class="pc-custom-row">
          ${customChips}
          <span class="pc-custom-input"><input type="text" placeholder="+ 自定义${escapeHtml(dim.label)}，回车添加" maxlength="40" data-dim="${escapeHtml(dim.id)}" /></span>
        </div>`;
    } else if (!dis) {
      const preview = dim.options.slice(0, 4).map((o) => o.label).join(' / ');
      bodyHtml = `<div class="pc-dim-preview">${escapeHtml(preview)} …</div>`;
    }
    sec.innerHTML = head + bodyHtml;
    dimsWrap.appendChild(sec);
  });
  wrap.appendChild(dimsWrap);

  // 展开/收起维度
  wrap.querySelectorAll('.pc-dim-hd').forEach((h) => {
    const toggle = () => personaDimToggle(h.dataset.dim);
    h.onclick = toggle;
    h.onkeydown = (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        toggle();
      }
    };
  });
  // 值多选
  wrap.querySelectorAll('.pc-opt').forEach((btn) => {
    btn.onclick = () => sendAction({ type: 'persona_pick', dim: btn.dataset.dim, value: btn.dataset.val }, false);
  });
  // 删自定义
  wrap.querySelectorAll('.pc-custom-x').forEach((x) => {
    x.onclick = (e) => {
      e.stopPropagation();
      sendAction({ type: 'persona_custom_remove', dim: x.dataset.dim, text: x.dataset.text }, false);
    };
  });
  // 加自定义（回车）
  wrap.querySelectorAll('.pc-custom-input input').forEach((inp) => {
    inp.onkeydown = (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        const text = inp.value.trim();
        if (text) sendAction({ type: 'persona_custom_add', dim: inp.dataset.dim, text }, false);
      }
    };
  });

  const bar = renderCanvasActions(canvas.canvas_actions, canvasAction);
  if (bar) wrap.appendChild(bar);
  return wrap;
}

function personaDimToggle(dim) {
  const p = personaCatalog || { selections: [], max_dims: 2 };
  const sels = p.selections || [];
  const on = sels.some((s) => s.dim === dim);
  if (!on && sels.length >= (p.max_dims || 2)) {
    showToast(`最多展开 ${p.max_dims || 2} 个维度，先收起一个再选`);
    return;
  }
  sendAction({ type: 'persona_dim_toggle', dim }, false);
}

async function canvasAction(id) {
  await sendAction({ type: 'canvas_action', action_id: id, value: id });
}

// ── 角色（Agent）身份视觉：头像 emoji + 徽章配色（多 Agent 协作） ──
function speakerMeta(name) {
  const host = window.HOST_DISPLAY_NAME || 'AI LIVE';
  const painter = window.PAINTER_DISPLAY_NAME || '绘画师';
  if (name === host || name === 'AI LIVE') return { avatar: '✦', cls: 'pink' };
  if (name === painter || name === '绘画师') return { avatar: '🎨', cls: 'paint' };
  if (name === '艺术总监') return { avatar: '🫧', cls: 'pink' };
  // 角色设计师 / 角色设计 及默认 → 金
  return { avatar: '🔥', cls: 'gold' };
}

function agentSpeakerOf(m) {
  if (!m || m.role !== 'agent') return null;
  return m.speaker || window.AGENT_DISPLAY_NAME || '角色设计师';
}

function roleBadgeHtml(speaker) {
  const meta = speakerMeta(speaker);
  return `<span class="badge-role ${meta.cls}"><span class="br-avatar">${meta.avatar}</span>${escapeHtml(speaker)}</span>`;
}

// 「X 加入协作」系统分隔行（每个新 Agent 首次出现时出现一次）
function joinDividerEl(speaker) {
  const meta = speakerMeta(speaker);
  const d = el('div', 'chat-sys');
  d.innerHTML = `<span class="chat-sys-line"></span>
    <span class="chat-sys-txt">${meta.avatar} <b>${escapeHtml(speaker)}</b> 加入协作</span>
    <span class="chat-sys-line"></span>`;
  return d;
}

function buildMsgEl(m) {
  const wrap = el('div', `msg ${m.role}`);
  if (m.role === 'agent') {
    if (m.kind === 'structured') {
      const speaker = agentSpeakerOf(m);
      const all = m.bullets || [];
      const head = all.slice(0, 3);
      const extra = all.slice(3);
      const headHtml = head.map((b) => `<li>${escapeHtml(b)}</li>`).join('');
      const extraHtml = extra.map((b) => `<li>${escapeHtml(b)}</li>`).join('');
      wrap.innerHTML = `
        ${roleBadgeHtml(speaker)}
        <div class="bubble">
          <div class="title">${escapeHtml(m.title || '')}</div>
          <ul>${headHtml}</ul>
          ${extra.length ? `<ul class="msg-more hidden">${extraHtml}</ul><button type="button" class="msg-more-btn">展开思考过程 ▾</button>` : ''}
          ${m.footer ? `<div class="footer">${escapeHtml(m.footer)}</div>` : ''}
        </div>`;
      if (extra.length) {
        const btn = wrap.querySelector('.msg-more-btn');
        const more = wrap.querySelector('.msg-more');
        btn.onclick = () => {
          const on = more.classList.toggle('hidden');
          btn.textContent = on ? '展开思考过程 ▾' : '收起 ▴';
        };
      }
    } else {
      wrap.innerHTML = `${roleBadgeHtml(agentSpeakerOf(m))}<div class="bubble">${escapeHtml(m.text || '')}</div>`;
    }
  } else if (m.role === 'user') {
    wrap.innerHTML = `<div class="bubble">${escapeHtml(m.text || m.label || m.id || '')}</div>`;
  }
  return wrap;
}

function clearWelcomeIntroTimers() {
  welcomeIntroTimers.forEach((t) => clearTimeout(t));
  welcomeIntroTimers = [];
}

function typingBubbleEl(speaker) {
  const wrap = el('div', 'msg agent typing-msg');
  wrap.innerHTML = `${roleBadgeHtml(speaker || (window.AGENT_DISPLAY_NAME || '角色设计师'))}
    <div class="bubble typing"><span class="tdot"></span><span class="tdot"></span><span class="tdot"></span></div>`;
  return wrap;
}

/** 首屏欢迎逐条揭示：先第 1 条（召唤员）并停在顶部，随后每条先「正在输入」再落地。 */
function playWelcomeIntro(box, messages) {
  clearWelcomeIntroTimers();
  box.innerHTML = '';
  const seen = new Set();
  const sp0 = agentSpeakerOf(messages[0]);
  if (sp0) seen.add(sp0);
  const first = buildMsgEl(messages[0]);
  first.classList.add('msg-in');
  box.appendChild(first);
  box.scrollTop = 0;
  let delay = 500; // 第 1 条后停约 0.5s 再出下一条
  for (let i = 1; i < messages.length; i++) {
    const m = messages[i];
    const speaker = agentSpeakerOf(m) || (window.AGENT_DISPLAY_NAME || '角色设计师');
    const isNew = !seen.has(speaker);
    if (isNew) seen.add(speaker);
    const tTyping = setTimeout(() => {
      if (isNew) box.appendChild(joinDividerEl(speaker));
      const tip = typingBubbleEl(speaker);
      box.appendChild(tip);
      box.scrollTop = 0;
    }, delay);
    const tShow = setTimeout(() => {
      const tip = box.querySelector('.typing-msg');
      if (tip) tip.remove();
      const elm = buildMsgEl(m);
      elm.classList.add('msg-in');
      box.appendChild(elm);
      box.scrollTop = 0; // 始终锚在顶部，确保先露出召唤员
    }, delay + 550);
    welcomeIntroTimers.push(tTyping, tShow);
    delay += 850;
  }
}

function renderMessages(messages) {
  const box = document.getElementById('messages');
  // 首屏欢迎态（只有 agent 开场、还没有任何用户消息）→ 逐条揭示一次
  const isWelcomeIntro = messages.length > 1 && !messages.some((m) => m.role === 'user');
  if (isWelcomeIntro && !welcomeIntroPlayed) {
    welcomeIntroPlayed = true;
    playWelcomeIntro(box, messages);
    return;
  }
  clearWelcomeIntroTimers();
  // 重建前记录滚动位置：只有用户本来就贴在底部时才自动跟到底，
  // 否则保留其查看历史消息的位置，避免每次轮询把用户拽回底部。
  const prevScrollTop = box.scrollTop;
  const wasNearBottom = (box.scrollHeight - prevScrollTop - box.clientHeight) < 80;
  box.innerHTML = '';
  const seen = new Set();
  for (const m of messages) {
    const sp = agentSpeakerOf(m);
    if (sp && !seen.has(sp)) {
      if (seen.size > 0) box.appendChild(joinDividerEl(sp)); // 首个 Agent 不显示「加入」
      seen.add(sp);
    }
    box.appendChild(buildMsgEl(m));
  }
  if (wasNearBottom) {
    box.scrollTop = box.scrollHeight;
  } else {
    box.scrollTop = prevScrollTop;
  }
}

function renderQuickReplies(qrs) {
  const area = document.getElementById('qr-area');
  area.innerHTML = '';
  for (const q of qrs || []) {
    const btn = el('button', `qr-btn${q.primary ? ' primary' : ''}`, escapeHtml(q.label));
    btn.type = 'button';
    btn.dataset.qrId = q.id;
    btn.dataset.qrLabel = q.label;
    if (actionPending) {
      btn.disabled = true;
      if (q.primary) btn.textContent = '处理中…';
    }
    area.appendChild(btn);
  }
}

function setPending(on, hint) {
  actionPending = on;
  document.getElementById('pending-hint').classList.toggle('hidden', !on);
  if (hint && on) document.getElementById('pending-hint').textContent = `⏳ ${hint}`;
  const input = document.getElementById('text-input');
  const sendBtn = document.getElementById('send-btn');
  const plusBtn = document.getElementById('plus-btn');
  if (input) input.disabled = on;
  if (sendBtn) sendBtn.disabled = on;
  if (plusBtn) plusBtn.disabled = on;
  document.querySelectorAll('.qr-btn').forEach((b) => {
    b.disabled = on;
    if (on && b.classList.contains('primary')) b.textContent = hint || '处理中…';
  });
  document.querySelectorAll('.chip').forEach((c) => c.classList.toggle('dim', on));
}

function renderChips(chips) {
  const area = document.getElementById('chips');
  area.innerHTML = '';
  if (!chips?.length) return;
  for (const c of chips) {
    const chip = el('span', `chip${c.on ? ' on' : ''}${actionPending ? ' dim' : ''}`);
    if (c.preview_url && c.status === 'ready') {
      const img = document.createElement('img');
      img.className = 'chip-thumb';
      img.src = c.preview_url;
      img.alt = '';
      img.loading = 'lazy';
      chip.appendChild(img);
    }
    const label = document.createElement('span');
    label.className = 'chip-label';
    label.textContent = c.label;
    chip.appendChild(label);
    chip.title = c.hint || '';
    if (!actionPending) chip.onclick = () => sendAction({ type: 'chip_toggle', chip_id: c.id });
    if ((c.gallery && c.gallery.length) || c.preview_url) {
      chip.onmouseenter = () =>
        showStylePreview(chip, { title: c.label, gallery: c.gallery, cover: c.preview_url, hint: c.hint });
      chip.onmouseleave = hideStylePreview;
    }
    area.appendChild(chip);
  }
}

// ── B档舞台缩放（画布观感） ──
let canvasZoom = 1;
const ZOOM_MIN = 0.4;
const ZOOM_MAX = 1.6;
const ZOOM_STEP = 0.1;

function applyCanvasZoom() {
  const st = document.getElementById('canvas-stage');
  if (st) st.style.transform = `scale(${canvasZoom})`;
  const lvl = document.getElementById('zoom-level');
  if (lvl) lvl.textContent = `${Math.round(canvasZoom * 100)}%`;
}

function setCanvasZoom(z) {
  canvasZoom = Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, Math.round(z * 100) / 100));
  applyCanvasZoom();
}

function initCanvasZoom() {
  const out = document.getElementById('zoom-out');
  const inc = document.getElementById('zoom-in');
  const fit = document.getElementById('zoom-fit');
  if (out) out.onclick = () => setCanvasZoom(canvasZoom - ZOOM_STEP);
  if (inc) inc.onclick = () => setCanvasZoom(canvasZoom + ZOOM_STEP);
  if (fit) fit.onclick = () => setCanvasZoom(1);
  // Ctrl/⌘ + 滚轮缩放画布（不干扰普通滚动）
  const bodyEl = document.getElementById('canvas-body');
  if (bodyEl) {
    bodyEl.addEventListener(
      'wheel',
      (e) => {
        if (!(e.ctrlKey || e.metaKey)) return;
        e.preventDefault();
        setCanvasZoom(canvasZoom + (e.deltaY < 0 ? ZOOM_STEP : -ZOOM_STEP));
      },
      { passive: false }
    );
  }
  applyCanvasZoom();
}

// ── P0 上传前处理：降采样(长边≤1536)+q0.9+EXIF摆正+HEIC浏览器解码，失败回退原图 ──
const UPLOAD_MAX_EDGE = 1536;
const UPLOAD_JPEG_QUALITY = 0.9;

async function preprocessImage(file) {
  const name = file.name || 'upload.jpg';
  const ext = (name.split('.').pop() || '').toLowerCase();
  const isHeic = ext === 'heic' || ext === 'heif' || /heic|heif/i.test(file.type || '');
  try {
    // imageOrientation:'from-image' → 按 EXIF 把像素摆正（同时 Safari 可原生解码 HEIC）
    const bmp = await createImageBitmap(file, { imageOrientation: 'from-image' });
    const longest = Math.max(bmp.width, bmp.height);
    const needResize = longest > UPLOAD_MAX_EDGE;
    // 避免二次 JPEG 级联：已是够小的 JPEG 且无需缩放 → 原样上传（EXIF 由浏览器/服务端处理）
    if (!needResize && !isHeic && (file.type === 'image/jpeg') && file.size <= 2_500_000) {
      if (bmp.close) bmp.close();
      return { blob: file, filename: name };
    }
    const scale = needResize ? UPLOAD_MAX_EDGE / longest : 1;
    const w = Math.round(bmp.width * scale);
    const h = Math.round(bmp.height * scale);
    const canvas = document.createElement('canvas');
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext('2d');
    ctx.drawImage(bmp, 0, 0, w, h);
    if (bmp.close) bmp.close();
    const blob = await new Promise((res) => canvas.toBlob(res, 'image/jpeg', UPLOAD_JPEG_QUALITY));
    if (!blob) return { blob: file, filename: name };
    const jpgName = name.replace(/\.(heic|heif|png|jpe?g)$/i, '') + '.jpg';
    return { blob, filename: jpgName };
  } catch (_) {
    // HEIC 在 Chrome 无法解码 / 其它异常 → 回退原图，交由服务端 sips 处理，行为不退化
    return { blob: file, filename: name };
  }
}

function renderVoiceGenerating(c) {
  const wrap = el('div', 'voice-card');
  const pct = Math.max(5, Math.min(100, c.progress || 8));
  wrap.innerHTML = `
    <div class="voice-hd">
      <span class="voice-badge">🎙️ 声音设计</span>
      ${c.character_name ? `<span class="voice-sub">为「${escapeHtml(c.character_name)}」定制音色</span>` : ''}
    </div>
    <div class="voice-progress"><div class="voice-progress-bar" style="width:${pct}%"></div></div>
    <p class="voice-status">${escapeHtml(c.voice_status || 'AI LIVE 正在配音…')} · ${pct}%</p>
    <p class="voice-empty-sub">美式英语 + 西语两版 15s 口播，稍等一下下～</p>`;
  return wrap;
}

function renderVoiceResult(voice, characterName) {
  const wrap = el('div', 'voice-card');
  const head = el('div', 'voice-hd');
  head.innerHTML = `<span class="voice-badge">🎙️ 配音完成</span>
    ${characterName ? `<span class="voice-sub">「${escapeHtml(characterName)}」专属音色</span>` : ''}`;
  wrap.appendChild(head);

  (voice.tracks || []).forEach((t) => {
    const row = el('div', 'voice-track');
    const dur = t.duration ? ` · ${t.duration}s` : '';
    row.innerHTML = `
      <div class="voice-track-hd">
        <span class="voice-lang">${escapeHtml(t.label || t.lang || '')}</span>
        <span class="voice-dur">${escapeHtml(dur)}</span>
      </div>
      <audio class="voice-audio" controls preload="none" src="${escapeHtml(t.url || '')}"></audio>
      <textarea class="voice-script-edit" rows="3" data-key="${escapeHtml(t.key || 'en')}"
        placeholder="口播脚本，可直接修改后重新合成…">${escapeHtml(t.script || '')}</textarea>
      <div class="voice-edit-row">
        <button type="button" class="voice-resynth">按新脚本重合成</button>
        <span class="voice-edit-hint">改完点这里，仅重跑配音（约半分钟，音色不变）</span>
      </div>`;
    const ta = row.querySelector('.voice-script-edit');
    row.querySelector('.voice-resynth').addEventListener('click', () => {
      if (actionPending) return;
      const script = (ta.value || '').trim();
      if (!script) { ta.focus(); return; }
      sendAction({ type: 'voice_edit', script, key: ta.dataset.key || 'en', label: '改脚本重合成' });
    });
    wrap.appendChild(row);
  });

  const n = (voice.tracks || []).length;
  const foot = el('p', 'voice-empty-sub',
    `${n > 1 ? '多语版' : '口播'}可试听 · 口播文案已附在下方 · 后续「样例视频」会自动用上这段声音`);
  wrap.appendChild(foot);
  return wrap;
}

function renderPlateGenerating(c) {
  const wrap = el('div', 'voice-card');
  const pct = Math.max(5, Math.min(100, c.progress || 8));
  wrap.innerHTML = `
    <div class="voice-hd">
      <span class="voice-badge">🖼️ 直播贴片</span>
      ${c.product_name ? `<span class="voice-sub">背景 + 「${escapeHtml(c.product_name)}」前景</span>` : ''}
    </div>
    <div class="voice-progress"><div class="voice-progress-bar" style="width:${pct}%"></div></div>
    <p class="voice-status">${escapeHtml(c.plate_status || 'AI LIVE 正在做贴片…')} · ${pct}%</p>
    <p class="voice-empty-sub">整屏背景 + 商品前景抠像，稍等一下下～</p>`;
  return wrap;
}

function renderPlateResult(plate, characterName) {
  const wrap = el('div', 'plate-card');
  const head = el('div', 'voice-hd');
  const pname = plate.foreground?.product_name;
  head.innerHTML = `<span class="voice-badge">🖼️ 直播贴片完成</span>
    ${characterName ? `<span class="voice-sub">「${escapeHtml(characterName)}」直播间</span>` : ''}`;
  wrap.appendChild(head);

  const bg = plate.background?.url || '';
  const fg = plate.foreground?.url || '';
  const stage = el('div', 'plate-stage');
  stage.innerHTML = `
    ${bg ? `<img class="plate-bg" src="${escapeHtml(bg)}" alt="背景" data-lightbox="${escapeHtml(bg)}" />` : ''}
    ${fg ? `<img class="plate-fg" src="${escapeHtml(fg)}" alt="前景贴片" />` : ''}
    <span class="plate-tag">直播间叠展预览</span>`;
  stage.querySelector('.plate-bg')?.addEventListener('click', () => openLightbox(bg));
  wrap.appendChild(stage);

  const layers = el('div', 'plate-layers');
  layers.innerHTML = `
    ${bg ? `<a class="plate-layer" href="${escapeHtml(bg)}" target="_blank" rel="noopener"><span>背景整屏</span></a>` : ''}
    ${fg ? `<a class="plate-layer" href="${escapeHtml(fg)}" target="_blank" rel="noopener"><span>透明前景贴片${pname ? ' · ' + escapeHtml(pname) : ''}</span></a>` : ''}`;
  wrap.appendChild(layers);

  wrap.appendChild(el('p', 'voice-empty-sub', '前景为透明 PNG，可直接进 OBS/直播画面最前层 · 后续「样例视频」会自动用上'));
  return wrap;
}

function renderVideoGenerating(c) {
  const wrap = el('div', 'voice-card');
  const pct = Math.max(4, Math.min(100, c.progress || 6));
  wrap.innerHTML = `
    <div class="voice-hd">
      <span class="voice-badge">🎬 样例视频</span>
      ${c.character_name ? `<span class="voice-sub">「${escapeHtml(c.character_name)}」直播预告</span>` : ''}
    </div>
    <div class="voice-progress"><div class="voice-progress-bar" style="width:${pct}%"></div></div>
    <p class="voice-status">${escapeHtml(c.video_status || 'AI LIVE 正在出片…')} · ${pct}%</p>
    <p class="voice-empty-sub">静音样片 + 混入配音，出片要点时间，稍等～</p>`;
  return wrap;
}

function renderVideoResult(video, characterName) {
  const wrap = el('div', 'video-card');
  const head = el('div', 'voice-hd');
  head.innerHTML = `<span class="voice-badge">🎬 样例视频完成</span>
    ${characterName ? `<span class="voice-sub">「${escapeHtml(characterName)}」直播预告</span>` : ''}`;
  wrap.appendChild(head);

  const url = video.final?.url || video.silent?.url || '';
  const stage = el('div', 'video-stage');
  stage.innerHTML = `<video class="video-player" controls playsinline preload="metadata" src="${escapeHtml(url)}"></video>`;
  wrap.appendChild(stage);

  const meta = el('div', 'video-meta');
  const dur = video.duration ? `${video.duration}s` : '';
  const audio = video.has_audio ? `已混入${video.audio_lang || ''}配音` : '静音样片';
  meta.innerHTML = `<span>${escapeHtml(dur)}</span><span>·</span><span>${escapeHtml(audio)}</span>`;
  wrap.appendChild(meta);

  // 可编辑叠层（CTA/倒计时/品牌）：改完仅 ffmpeg 重混，不重跑出片。
  if (video.silent) {
    const ov = video.overlay || {};
    const box = el('div', 'video-overlay-edit');
    box.innerHTML = `
      <div class="ovl-hd">✏️ 叠层微调 · 改完仅重混（几秒）</div>
      <label class="ovl-field">品牌 / 主播名
        <input type="text" class="ovl-brand" maxlength="40" value="${escapeHtml(ov.brand || '')}" /></label>
      <label class="ovl-field">行动号召 CTA
        <input type="text" class="ovl-cta" maxlength="40" value="${escapeHtml(ov.cta || '')}" /></label>
      <div class="ovl-row2">
        <label class="ovl-field">倒计时前缀
          <input type="text" class="ovl-cdlabel" maxlength="16" value="${escapeHtml(ov.countdown_label || 'LIVE IN')}" /></label>
        <label class="ovl-field">倒计时(秒·0关)
          <input type="number" class="ovl-cd" min="0" max="3600" value="${Number(ov.countdown_from || 0)}" /></label>
      </div>
      <div class="ovl-foot">
        <label class="ovl-show"><input type="checkbox" class="ovl-showchk" ${ov.show !== false ? 'checked' : ''}/> 显示叠层</label>
        <button type="button" class="ovl-apply">更新叠层</button>
      </div>`;
    box.querySelector('.ovl-apply').addEventListener('click', () => {
      if (actionPending) return;
      const overlay = {
        show: box.querySelector('.ovl-showchk').checked,
        brand: (box.querySelector('.ovl-brand').value || '').trim(),
        cta: (box.querySelector('.ovl-cta').value || '').trim(),
        countdown_label: (box.querySelector('.ovl-cdlabel').value || '').trim(),
        countdown_from: parseInt(box.querySelector('.ovl-cd').value, 10) || 0,
      };
      sendAction({ type: 'overlay_update', overlay, label: '更新叠层' });
    });
    wrap.appendChild(box);
  }

  const download = el('a', 'video-download', '下载 MP4');
  download.href = url;
  download.download = video.final?.file || 'avatars-studio-preview.mp4';
  wrap.appendChild(download);
  wrap.appendChild(el('p', 'voice-empty-sub', '下载后可用于任意直播或内容平台'));
  return wrap;
}

function renderStylePick(canvas) {
  const sp = canvas.style_pick || {};
  const f = sp.feature;
  const isG = !!sp.is_gifford;
  const selectedId = sp.selected_id;
  const wrap = el('div', 'style-pick');

  const head = el('div', 'spk-hd');
  head.innerHTML = `<span class="badge-role gold">角色设计师</span>
    <h3>${isG ? '选视觉风格 · 1:1 复刻' : '选视觉风格'}</h3>
    <p class="spk-sub">${
      isG
        ? '形象已按参考图锁定，只需挑 1 个「呈现风格」，已智能默认，可一键更换。'
        : '为这个角色挑 1 个直播间视觉风格；下方给了推荐，也可进风格库换。'
    }</p>`;
  wrap.appendChild(head);

  if (!f) {
    wrap.appendChild(el('p', 'spk-empty', '风格库暂无可用风格'));
    return wrap;
  }

  const isSel = selectedId && selectedId === f.id;
  const card = el('div', `spk-main${isSel ? ' sel' : ''}`);
  const thumb = isG && sp.reference_thumb ? sp.reference_thumb : f.preview_url;
  card.innerHTML = `
    <div class="spk-main-thumb">${thumb ? `<img src="${escapeHtml(thumb)}" alt="" />` : ''}</div>
    <div class="spk-main-body">
      <div class="spk-main-title">${escapeHtml(isG ? '使用这张图片的风格' : '推荐风格')}</div>
      <div class="spk-main-name">${escapeHtml(f.label)}</div>
      <div class="spk-main-hint">${escapeHtml(f.hint || '')}</div>
    </div>
    <div class="spk-main-state">${isSel ? '已选 ✓' : '点此选用 →'}</div>`;
  if ((f.gallery && f.gallery.length) || f.preview_url) {
    card.onmouseenter = () =>
      showStylePreview(card, { title: f.label, gallery: f.gallery, cover: f.preview_url, hint: f.hint });
    card.onmouseleave = hideStylePreview;
  }
  card.onclick = () => {
    if (!isSel && !actionPending) sendAction({ type: 'style_select', style_ids: [f.id] });
  };
  wrap.appendChild(card);

  const btns = el('div', 'spk-actions');
  const bAll = el('button', 'spk-btn');
  bAll.type = 'button';
  bAll.innerHTML = `<b>${sp.total || 12}</b> 种风格 <span>›</span>`;
  bAll.onclick = () => openStyleModal();
  const bUp = el('button', 'spk-btn ghost');
  bUp.type = 'button';
  bUp.innerHTML = `上传风格 <span>+</span>`;
  bUp.onclick = () => openStyleModal();
  btns.appendChild(bAll);
  btns.appendChild(bUp);
  wrap.appendChild(btns);

  const gal = (f.gallery || []).filter((g) => g && g.url).slice(0, 6);
  if (gal.length) {
    const pv = el('div', 'spk-preview');
    pv.appendChild(el('div', 'spk-preview-hd', `风格模板预览 · ${f.label}`));
    const row = el('div', 'spk-preview-row');
    gal.forEach((g) => {
      const im = document.createElement('img');
      im.src = g.url;
      im.alt = g.slot_cn || '';
      im.loading = 'lazy';
      im.onclick = () => openLightbox(g.url);
      row.appendChild(im);
    });
    pv.appendChild(row);
    wrap.appendChild(pv);
  }

  wrap.appendChild(
    el('p', 'spk-foot', '没有想要的风格？点上方「N 种风格」进风格库挑，或输入风格词 / 上传风格图。')
  );
  return wrap;
}

function renderCanvas(state) {
  const c = state.canvas || {};
  const meta = state.meta || {};
  // B档：内容渲染进可缩放的 stage（缩放 transform 挂在 stage 上，重渲染只清子节点、缩放不丢失）
  const body = document.getElementById('canvas-stage') || document.getElementById('canvas-body');
  document.getElementById('canvas-mode').innerHTML = `画布 · <b>${escapeHtml(MODE_LABELS[c.mode] || c.mode || '—')}</b>`;
  document.getElementById('revise-pill').textContent = `返修 ${meta.revise_left ?? 3}/3`;

  if (c.selected_product_ids) {
    selectedProducts = new Set(c.selected_product_ids);
  }

  body.innerHTML = '';
  const prompt = meta.prompt || c.prompt_preview || '';

  if (c.mode === 'welcome') {
    const stage = el('div', 'welcome-stage');
    stage.innerHTML = `
      <h2>今天想怎么创作角色？</h2>
      <p class="lead">有图就上传 · 没图就从商品构思 · 帮您设计两个角色选项，供您选择</p>`;
    const grid = el('div', 'mode-grid');
    MODE_CARDS.forEach((m) => {
      const card = el('div', 'mode-card');
      card.innerHTML = `
        <div class="mode-sample-wrap">
          <img class="mode-sample" src="${escapeHtml(m.sample)}" alt="${escapeHtml(m.sample_caption || '样例')}" data-lightbox="${escapeHtml(m.sample)}" />
          <button type="button" class="mode-zoom" aria-label="查看大图" title="查看大图">🔍</button>
        </div>
        <span class="mode-badge">${escapeHtml(m.badge)}</span>
        <h3>${escapeHtml(m.name)}</h3>
        <p>${escapeHtml(m.subtitle)}</p>
        <div class="sample-caption">${escapeHtml(m.sample_caption || '')}</div>
        <button type="button" class="mode-cta">${escapeHtml(m.cta)}</button>`;
      // 只有角标「🔍 查看大图」拦截冒泡开灯箱；点卡片任意其它位置（含大图）都选模式
      card.querySelector('.mode-zoom').onclick = (ev) => {
        ev.stopPropagation();
        openLightbox(m.sample);
      };
      card.onclick = () => sendAction({ type: 'quick_reply', value: m.action, label: m.cta });
      grid.appendChild(card);
    });
    stage.appendChild(grid);
    body.appendChild(stage);
    return;
  }

  if (c.mode === 'upload') {
    body.appendChild(renderUploadPanel(c, state));
    return;
  }

  if (c.mode === 'reference_grid') {
    body.appendChild(renderReferenceGrid(c.images));
    if (state.meta?.analyzing) body.appendChild(el('div', 'analyzing-banner', '⏳ 识图中…约 15–30 秒'));
    return;
  }

  if (c.mode === 'persona_card') {
    body.appendChild(renderPersonaCard(c.brief, c.images, c.canvas_actions));
    return;
  }

  if (c.mode === 'product_pick') {
    body.appendChild(renderProductPick(c));
    const bar = renderCanvasActions(c.canvas_actions, canvasAction);
    if (bar) body.appendChild(bar);
    return;
  }

  if (c.mode === 'dual_ip' && c.ips?.length) {
    const top = el('div', 'dual-wrap');
    top.innerHTML = `<h3 style="margin:0 0 4px;font-size:16px;">两个角色设计方案，请看方向后选择</h3>
      <p class="dual-lead">下方给出各自的设计方向与差异，选一个开始，或两个都保留、按场景切换。</p>`;
    if (c.products_selected?.length) {
      top.innerHTML += `<div class="selected-skus">已选商品：${c.products_selected.map((p) => escapeHtml(p.name_en)).join(' · ')}</div>`;
    }
    const grid = el('div', 'dual-ip');
    const rows = (ip) =>
      [
        ['设计方向', ip.direction],
        ['性格气质', ip.personality],
        ['外形配色', ip.appearance],
        ['卖点承接', ip.selling],
        ['直播场景', ip.scene],
      ]
        .filter(([, v]) => v)
        .map(
          ([k, v]) =>
            `<div class="ip-row"><span class="ip-k">${escapeHtml(k)}</span><span class="ip-v">${escapeHtml(v)}</span></div>`
        )
        .join('');
    c.ips.forEach((ip) => {
      const detail = rows(ip);
      grid.innerHTML += `<div class="ip-card">
        <div class="ip-hd"><span class="ip-badge">方案 ${escapeHtml(ip.key)}</span><h3>${escapeHtml(ip.name)}</h3></div>
        <p class="ip-summary">${escapeHtml(ip.summary || '')}</p>
        ${detail ? `<div class="ip-detail">${detail}</div>` : ''}
        ${ip.use ? `<div class="ip-use">🎬 ${escapeHtml(ip.use)}</div>` : ''}
      </div>`;
    });
    top.appendChild(grid);
    if (c.ip_diff) {
      top.appendChild(el('div', 'ip-diff', `⚖️ ${escapeHtml(c.ip_diff)}`));
    }
    top.appendChild(el('p', 'dual-foot', '在下方选择方案 A / 方案 B / 两个都保留'));
    body.appendChild(top);
    return;
  }

  if (c.mode === 'persona_customize') {
    body.appendChild(renderPersonaCustomize(c));
    return;
  }

  if (c.mode === 'plan_confirm') {
    body.appendChild(renderPlanConfirm(c, prompt));
    return;
  }

  if (c.mode === 'style_pick') {
    body.appendChild(renderStylePick(c));
    return;
  }

  if (c.mode === 'brief' && c.brief) {
    body.appendChild(renderArtboard({ tag: '人设确认', prompt: c.brief.character_brief_zh || '', clickable: false }));
    return;
  }

  if (c.mode === 'generating') {
    body.appendChild(renderArtboard({ tag: '绘稿中', generating: true, progress: c.progress || 5, painterLine: c.painter_line || '', prompt }));
    return;
  }

  if ((c.mode === 'compare' || c.mode === 'annotate') && c.current_image) {
    const board = renderArtboard({
      tag: c.mode === 'annotate' ? '返修对照' : '绘稿完成',
      imageUrl: c.current_image,
      prompt,
      refUrls: state.case === 'gifford' ? c.ref_images || c.images?.slice(0, 3) : [],
      clickable: true,
    });
    body.appendChild(board);
    const bar = renderCanvasActions(c.canvas_actions, canvasAction);
    if (bar) body.appendChild(bar);
    return;
  }

  if (c.mode === 'result' && c.images?.length) {
    if (c.complete_hint) {
      const lead = el('div', 'result-lead');
      lead.innerHTML = `<span class="result-done">✅ 创建完成</span><h3>${escapeHtml(c.complete_hint)}</h3><p>在左侧挑一个方向，让团队接力继续创作 →</p>`;
      body.appendChild(lead);
    }
    const track = el('div', 'artboard-track');
    c.images.forEach((url, i) => {
      const saved = meta.saved_avatars?.[i];
      track.appendChild(renderArtboard({ tag: saved ? `${saved.host_name} · Ready` : `Ready ${i + 1}`, imageUrl: url, prompt, clickable: !!prompt }));
    });
    body.appendChild(track);
    return;
  }

  if (c.mode === 'voice_generating') {
    body.appendChild(renderVoiceGenerating(c));
    return;
  }

  if (c.mode === 'voice_result' && c.voice?.tracks?.length) {
    body.appendChild(renderVoiceResult(c.voice, c.character_name));
    return;
  }

  if (c.mode === 'voice_error') {
    const card = el('div', 'voice-card');
    card.innerHTML = `<div class="voice-hd"><span class="voice-badge">🎙️ 声音设计</span></div>
      <p class="voice-empty">${escapeHtml(c.voice_status || '这次配音没成功，稍后重试～')}</p>
      <p class="voice-empty-sub">在左侧点「重试配音」即可再来一次。</p>`;
    body.appendChild(card);
    return;
  }

  if (c.mode === 'plate_generating') {
    body.appendChild(renderPlateGenerating(c));
    return;
  }

  if (c.mode === 'plate_result' && c.plate) {
    body.appendChild(renderPlateResult(c.plate, c.character_name));
    return;
  }

  if (c.mode === 'plate_error') {
    const card = el('div', 'voice-card');
    card.innerHTML = `<div class="voice-hd"><span class="voice-badge">🖼️ 直播贴片</span></div>
      <p class="voice-empty">${escapeHtml(c.plate_status || '这次贴片没成功，稍后重试～')}</p>
      <p class="voice-empty-sub">在左侧点「重试贴片」即可再来一次。</p>`;
    body.appendChild(card);
    return;
  }

  if (c.mode === 'video_generating') {
    body.appendChild(renderVideoGenerating(c));
    return;
  }

  if (c.mode === 'video_result' && c.video) {
    body.appendChild(renderVideoResult(c.video, c.character_name));
    return;
  }

  if (c.mode === 'video_error') {
    const card = el('div', 'voice-card');
    card.innerHTML = `<div class="voice-hd"><span class="voice-badge">🎬 样例视频</span></div>
      <p class="voice-empty">${escapeHtml(c.video_status || '这次出片没成功，稍后重试～')}</p>
      <p class="voice-empty-sub">在左侧点「重试出片」即可再来一次。</p>`;
    body.appendChild(card);
    return;
  }

  body.innerHTML = `<div class="welcome"><p>等待画布内容…</p></div>`;
}

function renderState(state) {
  currentCase = state.case || null;
  window.lastAssets = state.meta?.assets || {};
  document.getElementById('step-meta').innerHTML = `步骤 <b>${state.meta?.step || '—'}</b> · ${escapeHtml(state.meta?.step_name || '')}`;
  document.getElementById('case-meta').textContent = state.case
    ? `模式 · ${CASE_LABELS[state.case] || state.case}`
    : '未选模式';
  syncComposerStylesFromSession(state.meta);
  renderMessages(state.messages || []);
  renderQuickReplies(state.quick_replies || []);
  renderChips(state.chips || []);
  renderCanvas(state);
  const gen = state.meta?.generating;
  const analyzing = state.meta?.analyzing;
  const voiceGen = state.meta?.voice_generating;
  const plateGen = state.meta?.plate_generating;
  const videoGen = state.meta?.video_generating;
  if (gen) setPending(true, '绘画师绘稿中…');
  else if (analyzing) setPending(true, '识图中…');
  else if (voiceGen) setPending(true, 'AI LIVE 正在配音…');
  else if (plateGen) setPending(true, 'AI LIVE 正在做贴片…');
  else if (videoGen) setPending(true, 'AI LIVE 正在出片…');
  else if (!actionPending) setPending(false);
  if (gen || analyzing || voiceGen || plateGen || videoGen || state.stage?.endsWith('_generating')) startPoll();
  else stopPoll();
  manageGenTimer(!!gen);
}

function startPoll() {
  if (pollTimer) return;
  pollTimer = setInterval(async () => {
    if (!sessionId) return;
    const seq = ++stateReqSeq;
    try {
      const s = await api(`/api/sessions/${sessionId}`);
      if (seq < stateAppliedSeq) return; // 丢弃乱序返回的旧快照
      stateAppliedSeq = seq;
      if (!s.meta?.generating && !s.meta?.analyzing && !s.meta?.voice_generating && !s.meta?.plate_generating && !s.meta?.video_generating) setPending(false);
      renderState(s);
    } catch (_) {}
  }, 1500);
}

function stopPoll() {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

// 生成计时器：绘稿期间每秒刷新「已用时」，两次服务端进度之间也保持动感
function manageGenTimer(on) {
  if (on) {
    if (!genStartTs) genStartTs = Date.now();
    if (!genElapsedTimer) {
      genElapsedTimer = setInterval(() => {
        if (!genStartTs) return;
        const pct = genTimePct();
        const bar = document.getElementById('gen-bar');
        const pctNode = document.getElementById('gen-pct');
        const node = document.getElementById('gen-elapsed');
        if (bar) bar.style.width = pct + '%';
        if (pctNode) pctNode.textContent = pct + '%';
        if (node) node.textContent = genElapsedText();
      }, 1000);
    }
  } else {
    genStartTs = 0;
    if (genElapsedTimer) {
      clearInterval(genElapsedTimer);
      genElapsedTimer = null;
    }
  }
}

async function sendAction(body, managePending = true) {
  if (!sessionId) return;
  if (managePending && actionPending) return;
  if (body.value === 'new_session') {
    promptPanelOpen = false;
    selectedProducts = new Set();
    pendingLocalFiles = [];
    renderComposerAttach();
    await boot(true); // 显式新建：不恢复旧会话
    return;
  }
  const isGpt = body.type === 'quick_reply' || body.type === 'text';
  if (managePending) setPending(true, isGpt ? '角色设计师 思考中…' : '处理中…');
  const seq = ++stateReqSeq;
  try {
    const s = await api(`/api/sessions/${sessionId}/actions`, { method: 'POST', body: JSON.stringify(body) });
    // POST 是权威结果：标记为已应用的最新序号，压过更早发起的轮询响应
    stateAppliedSeq = Math.max(stateAppliedSeq, seq);
    if (s.meta?.generating) setPending(true, '绘画师绘稿中…');
    else if (s.meta?.analyzing) setPending(true, '识图中…');
    else if (managePending) setPending(false);
    renderState(s);

    // 欢迎态暂存图 → 进入「有参考图」模式后自动灌入空槽
    if (
      body.value === 'case_gifford' &&
      pendingLocalFiles.length &&
      s.stage === 'gifford_upload'
    ) {
      const files = pendingLocalFiles.slice(0, 3);
      pendingLocalFiles = [];
      renderComposerAttach();
      let slot = 0;
      for (const f of files) {
        await uploadFile(slot, f);
        slot += 1;
      }
    }
  } catch (e) {
    if (managePending) setPending(false);
    showToast(String(e.message || e));
  }
}

function showToast(msg) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.classList.remove('hidden');
  setTimeout(() => t.classList.add('hidden'), 4000);
}

const SESSION_KEY = 'avatars_session_id';

async function boot(forceNew = false) {
  stopPoll();
  welcomeIntroPlayed = false; // 每次进入/回首页都重放开场逐条揭示
  clearWelcomeIntroTimers();
  await loadStyleCopy();
  applyStyleCopyToModal();
  try {
    const health = await api('/api/health');
    window.AGENT_DISPLAY_NAME = health.agent_display || '角色设计师';
    window.PAINTER_DISPLAY_NAME = health.painter_display || '绘画师';
    window.AGENTS_ENABLED = !!health.agents_enabled;
    window.HOST_DISPLAY_NAME = health.host_display || window.AGENT_DISPLAY_NAME;
    window.CHARACTER_AGENT = health.character_agent || null;
    window.AGENT_REGISTRY = health.agent_registry || [];
  } catch (_) {
    window.AGENT_DISPLAY_NAME = '角色设计师';
    window.PAINTER_DISPLAY_NAME = '绘画师';
    window.AGENTS_ENABLED = false;
    window.HOST_DISPLAY_NAME = '角色设计师';
    window.CHARACTER_AGENT = null;
    window.AGENT_REGISTRY = [];
  }
  // AI LIVE 召唤层：启用时聊天头 = 主持 AI LIVE，并把技能药丸收敛成一个「Agent ▾」入口。
  const hostName = window.AGENTS_ENABLED ? window.HOST_DISPLAY_NAME : window.AGENT_DISPLAY_NAME;
  const hd = document.getElementById('chat-hd-label');
  if (hd) hd.textContent = hostName;
  const hdSub = document.querySelector('.chat-hd-brand .hd-sub');
  if (hdSub && window.AGENTS_ENABLED) hdSub.textContent = '多 Agent 召唤 · 创作中';
  document.getElementById('top-badge').textContent = `${hostName} · 画布真理源`;
  // 工具条技能按钮：显示当前激活技能名（如「⚡ 角色设计 ▾」），
  // 点击仍打开技能面板；不再覆盖成通用「Agent」。
  const agentPill = document.getElementById('skill-role');
  if (agentPill && window.AGENTS_ENABLED) {
    const cur = window.CHARACTER_AGENT || {};
    agentPill.textContent = `${cur.icon || '⚡'} ${cur.display || '角色设计'} ▾`;
  }
  try {
    const catalog = await api('/api/styles');
    if (!styleCatalog.length) styleCatalog = catalog.styles || [];
  } catch (_) {}

  // #4 会话持久化（收窄）：默认每次进入都回到统一首页（选模式）。
  // 仅当上次会话正处于「生图中」时才恢复——避免刷新丢掉 ~2 分钟的绘制；
  // 其余情况（已选模式、看对照、已完成等）一律新建，防止旧会话劫持首页。
  let s = null;
  if (!forceNew) {
    const saved = localStorage.getItem(SESSION_KEY);
    if (saved) {
      try {
        const prev = await api(`/api/sessions/${saved}`);
        if (prev && prev.meta && prev.meta.generating) {
          s = prev; // 生图中：恢复，继续看进度
        }
      } catch (_) {
        s = null; // 服务端已无此会话（重启/过期）→ 落到新建
      }
    }
  }
  if (!s) {
    s = await api('/api/sessions', { method: 'POST' });
    selectedProducts = new Set();
  }
  sessionId = s.session_id;
  try {
    localStorage.setItem(SESSION_KEY, sessionId);
  } catch (_) {}
  document.getElementById('sid').textContent = sessionId;
  renderState(s);
}

document.getElementById('qr-area').addEventListener('click', (e) => {
  const btn = e.target.closest('.qr-btn');
  if (!btn || btn.disabled || actionPending) return;
  const qid = btn.dataset.qrId || '';
  sendAction({ type: 'quick_reply', value: qid, label: btn.dataset.qrLabel });
});

document.getElementById('send-btn').onclick = () => {
  const input = document.getElementById('text-input');
  const v = input.value.trim();
  if (!v) return;
  input.value = '';
  sendAction({ type: 'text', value: v });
};

document.getElementById('text-input').onkeydown = (e) => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    document.getElementById('send-btn').click();
  }
};

function renderComposerAttach() {
  const box = document.getElementById('composer-attach');
  if (!box) return;
  if (!pendingLocalFiles.length) {
    box.classList.add('hidden');
    box.innerHTML = '';
    return;
  }
  box.classList.remove('hidden');
  box.innerHTML = '';
  pendingLocalFiles.forEach((f, i) => {
    const thumb = el('div', 'thumb');
    const img = document.createElement('img');
    img.src = URL.createObjectURL(f);
    thumb.appendChild(img);
    const del = el('button', '', '×');
    del.type = 'button';
    del.onclick = () => {
      pendingLocalFiles.splice(i, 1);
      renderComposerAttach();
    };
    thumb.appendChild(del);
    box.appendChild(thumb);
  });
}

document.getElementById('plus-btn').onclick = () => {
  if (actionPending) return;
  document.getElementById('plus-file').click();
};

document.getElementById('plus-file').onchange = async (e) => {
  const files = [...(e.target.files || [])];
  e.target.value = '';
  if (!files.length) return;

  // 已在上传参考图态：直接填槽
  try {
    const s = await api(`/api/sessions/${sessionId}`);
    if (s.case === 'gifford' && (s.stage === 'gifford_upload' || s.stage === 'gifford_upload_ready')) {
      const filled = (s.canvas?.upload_slots || []).filter(Boolean).length;
      let slot = filled;
      for (const f of files) {
        if (slot >= 3) break;
        await uploadFile(slot, f);
        slot += 1;
      }
      return;
    }
  } catch (_) {}

  // 欢迎态：暂存预览，并提示选模式
  pendingLocalFiles = [...pendingLocalFiles, ...files].slice(0, 6);
  renderComposerAttach();
  showToast('图片已暂存 · 请先选「有参考图 · 上传生成」，再继续');
};

document.getElementById('skill-role').onclick = () => {
  if (window.AGENTS_ENABLED) {
    agentPanelOpen ? closeAgentPanel() : openAgentPanel();
  } else {
    showToast('角色设计：我会帮您选模式、整理参考，再交给绘画师出稿');
  }
};
document.getElementById('agent-panel-close').onclick = closeAgentPanel;
document.getElementById('agent-panel-backdrop').onclick = closeAgentPanel;
document.getElementById('agent-create-btn').onclick = () =>
  showToast('自定义技能创建入口即将开放 · 现有技能可直接点选召唤');

// 右上角「回到首页 · 重新开始」：开启新会话，回到统一模式选择首页
document.getElementById('home-btn').onclick = () => {
  if (currentCase && !confirm('回到首页会开启新的创作，当前进度将不再保留。确定回到首页？')) return;
  boot(true);
};
document.getElementById('skill-style').onclick = () => {
  openStyleModal();
};

document.getElementById('style-modal-close').onclick = closeStyleModal;
document.getElementById('style-modal-backdrop').onclick = closeStyleModal;
document.getElementById('style-confirm-btn').onclick = confirmStyleSelection;
document.getElementById('style-search').oninput = (e) => {
  styleModalQuery = e.target.value.trim();
  clearTimeout(window._styleSearchTimer);
  window._styleSearchTimer = setTimeout(() => fetchStyleCatalog(), 280);
};
document.getElementById('style-tabs').onclick = (e) => {
  const tab = e.target.closest('.style-tab');
  if (!tab) return;
  styleModalTab = tab.dataset.tab || 'all';
  document.querySelectorAll('.style-tab').forEach((b) => b.classList.toggle('on', b === tab));
  fetchStyleCatalog();
};

document.getElementById('skill-asset').onclick = () => {
  showToast('资产库本期预览中 · 商品资产请走「无参考图 · 从商品构思」');
};

document.getElementById('chat-expand-btn').onclick = () => setChatExpanded(!chatExpanded);
document.getElementById('chat-expand-backdrop').onclick = () => setChatExpanded(false);
document.getElementById('lightbox-close').onclick = closeLightbox;
document.getElementById('lightbox').onclick = (e) => {
  if (e.target.id === 'lightbox') closeLightbox();
};
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    if (agentPanelOpen) closeAgentPanel();
    else if (styleModalOpen) closeStyleModal();
    else if (document.getElementById('lightbox').classList.contains('open')) closeLightbox();
    else if (chatExpanded) setChatExpanded(false);
  }
});

// 画布/消息里的图可点大图
document.getElementById('canvas-body').addEventListener('click', (e) => {
  const img = e.target.closest('img');
  if (img && img.src && !img.classList.contains('mode-sample')) openLightbox(img.src);
});
document.getElementById('messages').addEventListener('click', (e) => {
  const img = e.target.closest('img');
  if (img && img.src) openLightbox(img.src);
});

window.addEventListener('scroll', hideStylePreview, true);

initCanvasZoom();
boot().catch((e) => showToast('启动失败: ' + e.message));
