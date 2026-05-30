let currentPid = '';
let selectedImageName = '';
let imageList = [];
let uploadFile = null;
let uploadPreviewUrl = '';
let currentMode = 'patent';

// 与页面同源时使用相对地址；也可改为固定后端地址
const SERVER_URL = window.location.origin && window.location.origin !== 'null'
  ? window.location.origin
  : 'http://127.0.0.1:8084';

const pidInput = document.getElementById('pidInput');
const loadBtn = document.getElementById('loadBtn');
const searchBtn = document.getElementById('searchBtn');
const uploadSearchBtn = document.getElementById('uploadSearchBtn');
const uploadClearBtn = document.getElementById('uploadClearBtn');
const uploadInput = document.getElementById('uploadInput');
const uploadZone = document.getElementById('uploadZone');
const uploadFilename = document.getElementById('uploadFilename');
const resultsGrid = document.getElementById('resultsGrid');
const stateBox = document.getElementById('stateBox');
const gridContainer = document.getElementById('gridContainer');
const topkSlider = document.getElementById('topkSlider');
const topkInput = document.getElementById('topkInput');
const onlyTextToggle = document.getElementById('onlyTextToggle');
const onlyTextRow = document.getElementById('onlyTextRow');
const toggleStatus = document.getElementById('toggleStatus');
const dedupeToggle = document.getElementById('dedupeToggle');
const dedupeStatus = document.getElementById('dedupeStatus');
const semanticsToggle = document.getElementById('semanticsToggle');
const semanticsStatus = document.getElementById('semanticsStatus');
const rerankToggle = document.getElementById('rerankToggle');
const rerankStatus = document.getElementById('rerankStatus');
const latexPreviewBox = document.getElementById('latexPreviewBox');
const modeTabPatent = document.getElementById('modeTabPatent');
const modeTabUpload = document.getElementById('modeTabUpload');
const patentModePanel = document.getElementById('patentModePanel');
const uploadModePanel = document.getElementById('uploadModePanel');

(function checkDom() {
  const required = {
    pidInput, loadBtn, searchBtn, uploadSearchBtn, resultsGrid, stateBox,
    gridContainer, topkSlider, topkInput, dedupeToggle,
  };
  const missing = Object.entries(required).filter(([, el]) => !el).map(([k]) => k);
  if (missing.length) {
    console.error('[app.js] 缺少以下 DOM 元素，请检查 index.html：', missing);
  }
})();

if (topkSlider && topkInput) {
  topkSlider.addEventListener('input', () => { topkInput.value = topkSlider.value; });
  topkInput.addEventListener('input', () => {
    const v = Math.max(1, Math.min(200, parseInt(topkInput.value, 10) || 1));
    topkInput.value = v;
    topkSlider.value = v;
  });
}

function getSearchOptions() {
  return {
    top_k: parseInt(topkInput?.value, 10) || 200,
    dedupe_by_pid: dedupeToggle ? dedupeToggle.checked : true,
    only_text_search: onlyTextToggle ? onlyTextToggle.checked : true,
    enable_semantics_candidate: semanticsToggle ? semanticsToggle.checked : false,
    enable_rerank: rerankToggle ? rerankToggle.checked : false,
  };
}

function setTogglesEnabled(enabled) {
  if (onlyTextToggle) onlyTextToggle.disabled = !enabled;
  if (dedupeToggle) dedupeToggle.disabled = !enabled;
  if (semanticsToggle) semanticsToggle.disabled = !enabled;
  if (rerankToggle) rerankToggle.disabled = !enabled;
}

function bindToggle(toggle, statusEl, label) {
  if (!toggle) return;
  toggle.addEventListener('change', () => {
    if (statusEl) statusEl.textContent = toggle.checked ? '开启' : '关闭';
    showToast(`${label}已${toggle.checked ? '开启' : '关闭'}`, 'success');
  });
}

bindToggle(onlyTextToggle, toggleStatus, '仅文本检索');
bindToggle(dedupeToggle, dedupeStatus, '按申请号去重');
bindToggle(semanticsToggle, semanticsStatus, '语义候选');
bindToggle(rerankToggle, rerankStatus, 'Rerank');

// 上传模式：始终启用检索选项；专利模式：选中附图后才启用
setTogglesEnabled(false);
if (onlyTextToggle && toggleStatus) toggleStatus.textContent = onlyTextToggle.checked ? '开启' : '关闭';

function switchMode(mode) {
  currentMode = mode;
  const isUpload = mode === 'upload';

  modeTabPatent?.classList.toggle('active', !isUpload);
  modeTabUpload?.classList.toggle('active', isUpload);
  patentModePanel?.classList.toggle('active', !isUpload);
  uploadModePanel?.classList.toggle('active', isUpload);

  if (onlyTextRow) {
    onlyTextRow.style.display = isUpload ? 'none' : 'flex';
  }

  if (isUpload) {
    setTogglesEnabled(true);
    hideLatexPreview();
    resetResultsArea('上传图片检索', '选择本地公式附图后点击「上传并检索」。');
  } else {
    setTogglesEnabled(!!selectedImageName);
    hideLatexPreview();
    if (imageList.length > 0) {
      renderImageList(imageList);
    } else {
      resetResultsArea('等待输入', '请输入申请号并加载图片，选择一张图片后开始检索。');
    }
  }
}

modeTabPatent?.addEventListener('click', () => switchMode('patent'));
modeTabUpload?.addEventListener('click', () => switchMode('upload'));

function resetResultsArea(title, hint) {
  gridContainer.style.display = 'none';
  stateBox.style.display = 'flex';
  stateBox.dataset.mode = '';
  stateBox.innerHTML = `
    <div class="state-icon">🔭</div>
    <h3>${escapeHtml(title)}</h3>
    <p>${escapeHtml(hint)}</p>
  `;
  document.getElementById('resultsTitle').textContent = title;
  document.getElementById('resultsMeta').innerHTML = '';
}

function showLatexPreview(latex) {
  if (!latexPreviewBox) return;
  latexPreviewBox.textContent = latex;
  latexPreviewBox.classList.add('visible');
}

function hideLatexPreview() {
  if (!latexPreviewBox) return;
  latexPreviewBox.textContent = '';
  latexPreviewBox.classList.remove('visible');
}

function setReferenceImage(src) {
  const preview = document.getElementById('referencePreview');
  const refImg = document.getElementById('refImg');
  if (preview && refImg && src) {
    refImg.src = src;
    preview.style.display = 'block';
  }
}

function resolveImageUrl(path) {
  if (!path) return '';
  if (path.startsWith('http') || path.startsWith('data:')) return path;
  return SERVER_URL + (path.startsWith('/') ? '' : '/') + path;
}

async function loadImages() {
  const app_number = pidInput.value.trim();
  if (!app_number) {
    showToast('请输入申请号 (PID)', 'error');
    return;
  }
  currentPid = app_number;
  selectedImageName = '';
  searchBtn.disabled = true;
  setTogglesEnabled(false);
  hideLatexPreview();

  const preview = document.getElementById('referencePreview');
  const refImg = document.getElementById('refImg');
  if (preview) preview.style.display = 'none';
  if (refImg) refImg.src = '';

  setLoading(true, 'loading');

  try {
    const res = await fetch(`${SERVER_URL}/api/images?app_number=${encodeURIComponent(app_number)}`);
    if (!res.ok) {
      const errorData = await res.json();
      throw new Error(errorData.detail || `HTTP error! status: ${res.status}`);
    }
    const data = await res.json();
    if (!data.success) {
      showError(data.detail || '加载失败');
      return;
    }

    imageList = data.data;
    if (imageList.length === 0) {
      showError('未找到该申请号下的图片');
      return;
    }

    renderImageList(imageList);
    showToast(`成功加载 ${imageList.length} 张图片`, 'success');
  } catch (e) {
    console.error('Load images error:', e);
    showError('网络错误：' + e.message);
  } finally {
    setLoading(false, 'loading');
  }
}

function renderImageList(images) {
  stateBox.style.display = 'none';
  gridContainer.style.display = 'block';
  resultsGrid.innerHTML = '';
  document.getElementById('resultsTitle').textContent = '选择参考图片';
  document.getElementById('resultsMeta').innerHTML = `<span class="tag">✦ ${images.length} 张</span>`;

  images.forEach((img) => {
    const card = document.createElement('div');
    card.className = 'result-card';
    card.onclick = () => selectImage(img.image_name, card);

    const imgSrc = resolveImageUrl(img.image_path);

    card.innerHTML = `
      <div class="card-image-wrap">
        <img src="${escapeHtml(imgSrc)}" alt="${escapeHtml(img.image_name)}" onerror="this.src='data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHdpZHRoPSIxMDAiIGhlaWdodD0iMTAwIiB2aWV3Qm94PSIwIDAgMTAwIDEwMCI+PHJlY3Qgd2lkdGg9IjEwMCIgaGVpZ2h0PSIxMDAiIGZpbGw9IiMxYTFhMjYiLz48dGV4dCB4PSI1MCIgeT0iNTUiIGZvbnQtZmFtaWx5PSJzYW5zLXNlcmlmIiBmb250LXNpemU9IjEyIiBmaWxsPSIjN2E3ODkwIiB0ZXh0LWFuY2hvcj0ibWlkZGxlIj5ObyBJbWFnZTwvdGV4dD48L3N2Zz4='" />
      </div>
      <div class="card-body">
        <div class="card-name" title="${escapeHtml(img.image_name)}">${escapeHtml(img.image_name)}</div>
      </div>
    `;
    resultsGrid.appendChild(card);
  });
}

function selectImage(imageName, cardElement) {
  selectedImageName = imageName;
  searchBtn.disabled = false;
  setTogglesEnabled(true);

  document.querySelectorAll('.result-card').forEach((c) => c.classList.remove('selected'));
  cardElement.classList.add('selected');

  document.getElementById('resultsTitle').textContent = `已选择: ${imageName}`;
  showToast('图片已选择，点击「开始向量检索」', 'success');
}

async function doSearch() {
  if (!currentPid || !selectedImageName) return;

  const opts = getSearchOptions();
  const selectedCard = document.querySelector('.result-card.selected');
  if (selectedCard) {
    const selectedImgEl = selectedCard.querySelector('img');
    if (selectedImgEl) setReferenceImage(selectedImgEl.src);
  }

  hideLatexPreview();
  gridContainer.style.display = 'none';
  setLoading(true, 'searching');

  try {
    const res = await fetch(`${SERVER_URL}/api/search`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        pid: currentPid,
        image_name: selectedImageName,
        ...opts,
      }),
    });

    const data = await res.json();
    if (!res.ok || !data.success) {
      showError(data.detail || '检索失败');
      return;
    }

    renderSearchResults(data.data);
  } catch (e) {
    showError('网络错误：' + e.message);
  } finally {
    setLoading(false, 'searching');
  }
}

function fileToDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(new Error('读取图片失败'));
    reader.readAsDataURL(file);
  });
}

function mimeFromFile(file) {
  if (file.type) return file.type;
  const name = (file.name || '').toLowerCase();
  if (name.endsWith('.png')) return 'image/png';
  if (name.endsWith('.webp')) return 'image/webp';
  return 'image/jpeg';
}

function handleUploadFile(file) {
  if (!file || !file.type.startsWith('image/')) {
    showToast('请选择图片文件 (JPG/PNG)', 'error');
    return;
  }
  if (file.size > 15 * 1024 * 1024) {
    showToast('图片过大，请小于 15MB', 'error');
    return;
  }

  uploadFile = file;
  if (uploadFilename) uploadFilename.textContent = file.name;
  if (uploadSearchBtn) uploadSearchBtn.disabled = false;
  if (uploadClearBtn) uploadClearBtn.disabled = false;

  if (uploadPreviewUrl) URL.revokeObjectURL(uploadPreviewUrl);
  uploadPreviewUrl = URL.createObjectURL(file);
  setReferenceImage(uploadPreviewUrl);
  hideLatexPreview();
  showToast('图片已选择，可开始检索', 'success');
}

function clearUpload() {
  uploadFile = null;
  if (uploadFilename) uploadFilename.textContent = '';
  if (uploadInput) uploadInput.value = '';
  if (uploadSearchBtn) uploadSearchBtn.disabled = true;
  if (uploadClearBtn) uploadClearBtn.disabled = true;
  if (uploadPreviewUrl) {
    URL.revokeObjectURL(uploadPreviewUrl);
    uploadPreviewUrl = '';
  }
  hideLatexPreview();
  const preview = document.getElementById('referencePreview');
  const refImg = document.getElementById('refImg');
  if (preview) preview.style.display = 'none';
  if (refImg) refImg.src = '';
}

async function doUploadSearch() {
  if (!uploadFile) {
    showToast('请先选择图片', 'error');
    return;
  }

  const opts = getSearchOptions();
  gridContainer.style.display = 'none';
  hideLatexPreview();
  setLoading(true, 'uploadSearch');

  try {
    const dataUrl = await fileToDataUrl(uploadFile);
    const res = await fetch(`${SERVER_URL}/api/search/image`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        image_base64: dataUrl,
        mime_type: mimeFromFile(uploadFile),
        top_k: opts.top_k,
        dedupe_by_pid: opts.dedupe_by_pid,
        enable_semantics_candidate: opts.enable_semantics_candidate,
        enable_rerank: opts.enable_rerank,
        semantics_pid: opts.enable_semantics_candidate && currentPid ? currentPid : null,
      }),
    });

    const data = await res.json();
    if (!res.ok || !data.success) {
      showError(data.detail || '上传检索失败');
      return;
    }

    const payload = data.data || {};
    if (payload.latex) {
      showLatexPreview(payload.latex);
    }
    renderSearchResults(payload.results || [], { title: '上传图片检索结果', showLatex: true });
  } catch (e) {
    console.error('Upload search error:', e);
    showError('网络错误：' + e.message);
  } finally {
    setLoading(false, 'uploadSearch');
  }
}

function renderSearchResults(results, meta = {}) {
  stateBox.style.display = 'none';
  gridContainer.style.display = 'block';
  resultsGrid.innerHTML = '';

  const title = meta.title || '检索结果 (Top-K)';
  document.getElementById('resultsTitle').textContent = title;
  document.getElementById('resultsMeta').innerHTML = `<span class="tag">✦ ${results.length} 条匹配</span>`;

  if (results.length === 0) {
    showError('未找到相似图片');
    return;
  }

  results.forEach((r, i) => {
    try {
      const card = document.createElement('div');
      card.className = 'result-card';
      card.style.animationDelay = `${i * 20}ms`;

      const imgSrc = resolveImageUrl(r.image_path);
      const scoreNum = Number(r.rrf_score ?? r.score);
      const scoreText = Number.isFinite(scoreNum) ? scoreNum.toFixed(4) : 'N/A';
      const scoreLabel = r.rrf_score != null ? 'RRF' : 'Score';

      const pidText = r.pid || r.app_number || '—';
      const pubText = r.pub_number || r.pubNumber || '—';
      const imageCount = r.image_count || (Array.isArray(r.merged_images) ? r.merged_images.length : 1);
      const countBadge = imageCount > 1
        ? `<div class="score-badge" style="left:auto;right:8px;top:auto;bottom:8px;" title="该申请号命中附图数">共${imageCount}图</div>`
        : '';

      card.innerHTML = `
        <div class="card-image-wrap">
          <div class="score-badge" title="${escapeHtml(scoreLabel)}">
            <span class="score-label">${escapeHtml(scoreLabel)}</span>
            <span>${escapeHtml(scoreText)}</span>
          </div>
          ${countBadge}
          <button class="magnify-btn" type="button" title="查看大图">🔍</button>
          <img src="${escapeHtml(imgSrc)}" alt="${escapeHtml(r.image_name)}" onerror="this.src='data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHdpZHRoPSIxMDAiIGhlaWdodD0iMTAwIiB2aWV3Qm94PSIwIDAgMTAwIDEwMCI+PHJlY3Qgd2lkdGg9IjEwMCIgaGVpZ2h0PSIxMDAiIGZpbGw9IiMxYTFhMjYiLz48dGV4dCB4PSI1MCIgeT0iNTUiIGZvbnQtZmFtaWx5PSJzYW5zLXNlcmlmIiBmb250LXNpemU9IjEyIiBmaWxsPSIjN2E3ODkwIiB0ZXh0LWFuY2hvcj0ibWlkZGxlIj5ObyBJbWFnZTwvdGV4dD48L3N2Zz4='" />
        </div>
        <div class="card-body">
          <div class="card-name" title="${escapeHtml(r.image_name)}">${escapeHtml(r.image_name)}</div>
          <div class="card-pid"><span class="pid-label">PID</span>${escapeHtml(pidText)}</div>
          <div class="card-pid"><span class="pub-label">PUB</span>${escapeHtml(pubText)}</div>
        </div>
      `;

      const magnifyBtn = card.querySelector('.magnify-btn');
      magnifyBtn?.addEventListener('click', (ev) => {
        ev.stopPropagation();
        openImageViewer(imgSrc);
      });

      resultsGrid.appendChild(card);
    } catch (err) {
      console.error('渲染卡片失败', r, err);
    }
  });

  const refImg = document.getElementById('refImg');
  if (refImg?.getAttribute('src')) {
    document.getElementById('referencePreview').style.display = 'block';
  }

  showToast(`检索完成，共 ${results.length} 条结果`, 'success');
}

function setLoading(on, type) {
  if (type === 'loading') {
    loadBtn.disabled = on;
    loadBtn.querySelector('span').textContent = on ? '加载中…' : '📂 加载图片列表';
  } else if (type === 'searching') {
    searchBtn.disabled = on || !selectedImageName;
    searchBtn.querySelector('span').textContent = on ? '检索中…' : '🔍 开始向量检索';
  } else if (type === 'uploadSearch') {
    uploadSearchBtn.disabled = on || !uploadFile;
    uploadSearchBtn.querySelector('span').textContent = on ? '识别检索中…' : '🔍 上传并检索';
  }

  const refImg = document.getElementById('refImg');
  const preview = document.getElementById('referencePreview');
  const hasLockedRef = refImg && refImg.src && !refImg.src.endsWith('#');

  if (on) {
    stateBox.style.display = 'flex';
    stateBox.dataset.mode = 'loading';
    const messages = {
      loading: '正在从数据库获取图片列表…',
      searching: '正在进行向量相似度检索…',
      uploadSearch: '正在 OCR 识别公式并检索相似附图…',
    };
    stateBox.innerHTML = `
      <div class="spinner"></div>
      <h3>正在处理</h3>
      <p>${messages[type] || '处理中…'}</p>
    `;
    if (type === 'searching' || type === 'uploadSearch') {
      if (preview && hasLockedRef) preview.style.display = 'block';
      resultsGrid.innerHTML = '';
    } else {
      gridContainer.style.display = 'none';
    }
  } else if (stateBox.dataset.mode !== 'error') {
    stateBox.style.display = 'none';
    if (type === 'searching' || type === 'uploadSearch') {
      gridContainer.style.display = 'block';
      if (preview && hasLockedRef) preview.style.display = 'block';
    }
  }
}

function showError(msg) {
  stateBox.style.display = 'flex';
  stateBox.dataset.mode = 'error';
  stateBox.innerHTML = `
    <div class="state-icon">⚠️</div>
    <h3 style="color:#ff6b8a">操作失败</h3>
    <p style="color:#ff6b8a;word-break:break-all">${escapeHtml(msg)}</p>
  `;
  gridContainer.style.display = 'none';

  const refImg = document.getElementById('refImg');
  if (refImg?.getAttribute('src')) {
    document.getElementById('referencePreview').style.display = 'block';
  }

  showToast(msg, 'error');
}

function showToast(msg, type = 'success') {
  const container = document.getElementById('toastContainer');
  const toast = document.createElement('div');
  toast.className = `toast ${type}`;
  toast.innerHTML = `<span>${type === 'success' ? '✓' : '✕'}</span><span>${escapeHtml(msg)}</span>`;
  container.appendChild(toast);
  setTimeout(() => {
    toast.style.opacity = '0';
    toast.style.transform = 'translateX(20px)';
    toast.style.transition = 'all 0.3s';
    setTimeout(() => toast.remove(), 300);
  }, 3000);
}

function escapeHtml(text) {
  if (text === null || text === undefined) return '';
  const div = document.createElement('div');
  div.textContent = String(text);
  return div.innerHTML;
}

// 上传区交互
uploadZone?.addEventListener('click', () => uploadInput?.click());

uploadZone?.addEventListener('dragover', (e) => {
  e.preventDefault();
  uploadZone.classList.add('dragover');
});

uploadZone?.addEventListener('dragleave', () => {
  uploadZone.classList.remove('dragover');
});

uploadZone?.addEventListener('drop', (e) => {
  e.preventDefault();
  uploadZone.classList.remove('dragover');
  const file = e.dataTransfer?.files?.[0];
  if (file) handleUploadFile(file);
});

uploadInput?.addEventListener('change', () => {
  const file = uploadInput.files?.[0];
  if (file) handleUploadFile(file);
});

uploadClearBtn?.addEventListener('click', clearUpload);
uploadSearchBtn?.addEventListener('click', doUploadSearch);
loadBtn?.addEventListener('click', loadImages);
searchBtn?.addEventListener('click', doSearch);

window.loadImages = loadImages;
window.doSearch = doSearch;
window.doUploadSearch = doUploadSearch;
window.selectImage = selectImage;

function openImageViewer(src) {
  const modal = document.getElementById('imageModal');
  const img = document.getElementById('modalImage');
  if (modal && img) {
    img.src = src;
    modal.classList.add('active');
    document.body.style.overflow = 'hidden';
  }
}

function closeImageViewer(event) {
  if (event.target.id === 'imageModal' || event.target.classList.contains('modal-close')) {
    closeModal();
  }
}

function closeModal() {
  const modal = document.getElementById('imageModal');
  if (modal) {
    modal.classList.remove('active');
    document.body.style.overflow = '';
    setTimeout(() => {
      document.getElementById('modalImage').src = '';
    }, 300);
  }
}

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    const modal = document.getElementById('imageModal');
    if (modal?.classList.contains('active')) closeModal();
  }
});

window.openImageViewer = openImageViewer;
window.closeImageViewer = closeImageViewer;
