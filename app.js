/* =========================================
   TWSE 券商分點查詢 - 前端 JavaScript
========================================= */
const API_BASE = "http://127.0.0.1:5001/api";

// ========== 狀態管理 ==========
const state = {
  captchaLoaded: false,
  ocrGuess: "",
  rawData: [],        // 完整查詢結果
  currentTab: "all", // buy | sell | all
  stockId: "",
  searchKeyword: "",
  sortColumn: "買賣超股數", // 預設依買賣超排序
  sortDirection: "desc",   // desc | asc
};

// ========== DOM 元素 ==========
const $ = (id) => document.getElementById(id);
const stockInput    = $("stockInput");
const captchaInput  = $("captchaInput");
const captchaImg    = $("captchaImg");
const captchaBox    = $("captchaBox");
const captchaPlaceholder = $("captchaPlaceholder");
const ocrHint       = $("ocrHint");
const ocrValue      = $("ocrValue");
const ocrApply      = $("ocrApply");
const refreshBtn    = $("refreshCaptcha");
const queryBtn      = $("queryBtn");
const resultSection = $("resultSection");
const tableContainer = $("tableContainer");
const tableEmpty    = $("tableEmpty");
const tableSearch   = $("tableSearch");
const exportBtn     = $("exportBtn");
const loadingOverlay = $("loadingOverlay");
const loadingText   = $("loadingText");
const toastContainer = $("toastContainer");
const serverStatus  = $("serverStatus");

// ========== 初始化 ==========
document.addEventListener("DOMContentLoaded", () => {
  initParticles();
  checkServerHealth();
  bindEvents();
});

// ========== 背景粒子 ==========
function initParticles() {
  const container = $("bgParticles");
  const count = 40;
  for (let i = 0; i < count; i++) {
    const p = document.createElement("div");
    p.className = "particle";
    p.style.cssText = `
      left: ${Math.random() * 100}%;
      top: ${Math.random() * 100}%;
      width: ${Math.random() * 3 + 1}px;
      height: ${Math.random() * 3 + 1}px;
      animation-duration: ${Math.random() * 20 + 10}s;
      animation-delay: ${Math.random() * 10}s;
      opacity: ${Math.random() * 0.5 + 0.1};
    `;
    container.appendChild(p);
  }
}

// ========== 伺服器狀態 ==========
async function checkServerHealth() {
  const dot  = serverStatus.querySelector(".status-dot");
  const text = serverStatus.querySelector(".status-text");
  try {
    const res = await fetch(`${API_BASE}/health`, { signal: AbortSignal.timeout(3000) });
    if (res.ok) {
      dot.className  = "status-dot online";
      text.textContent = "伺服器連線正常";
    } else throw new Error();
  } catch {
    dot.className  = "status-dot offline";
    text.textContent = "伺服器未回應（請啟動 server.py）";
    showToast("⚠️ 請先執行 python server.py", "error", 6000);
  }
}

// ========== 事件綁定 ==========
function bindEvents() {
  // 快速股票按鈕
  document.querySelectorAll(".quick-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      stockInput.value = btn.dataset.code;
      updateQueryBtn();
      stockInput.focus();
    });
  });

  // 股票輸入框
  stockInput.addEventListener("input", updateQueryBtn);
  stockInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") doQuery();
  });

  // 驗證碼輸入
  captchaInput.addEventListener("input", () => {
    captchaInput.value = captchaInput.value.toUpperCase();
    updateQueryBtn();
  });
  captchaInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") doQuery();
  });

  // 刷新驗證碼
  refreshBtn.addEventListener("click", loadCaptcha);
  captchaBox.addEventListener("click", () => {
    if (!state.captchaLoaded) loadCaptcha();
  });

  // OCR 套用
  ocrApply.addEventListener("click", () => {
    captchaInput.value = state.ocrGuess;
    updateQueryBtn();
    captchaInput.focus();
  });

  // Radio 切換
  document.querySelectorAll('input[name="txType"]').forEach(radio => {
    radio.addEventListener("change", () => {
      document.querySelectorAll(".radio-label").forEach(l => l.classList.remove("active"));
      radio.closest(".radio-label").classList.add("active");
      // 交易類型切換時，因為驗證碼與 ViewState 綁定，必須取得對應模式的驗證碼與 GUID
      loadCaptcha();
    });
  });

  // 查詢按鈕
  queryBtn.addEventListener("click", doQuery);

  // Tab 切換
  document.querySelectorAll(".tab-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      state.currentTab = btn.dataset.tab;
      
      if (state.currentTab === "dashboard") {
        $("dashboardWrapper").style.display = "grid";
        $("detailTableWrapper").style.display = "none";
      } else {
        $("dashboardWrapper").style.display = "none";
        $("detailTableWrapper").style.display = "block";
        renderTable();
      }
    });
  });

  // 搜尋
  tableSearch.addEventListener("input", (e) => {
    state.searchKeyword = e.target.value.toLowerCase();
    renderTable();
  });

  // 匯出 CSV
  exportBtn.addEventListener("click", exportCSV);
}

// ========== 更新查詢按鈕狀態 ==========
function updateQueryBtn() {
  const ok = stockInput.value.trim().length >= 4;
  queryBtn.disabled = !ok;
}

// ========== 載入驗證碼 ==========
async function loadCaptcha() {
  state.captchaLoaded = false;
  updateQueryBtn();

  captchaImg.style.display = "none";
  captchaPlaceholder.style.display = "flex";
  captchaPlaceholder.innerHTML = `<div class="spinner"></div><span>載入中...</span>`;
  ocrHint.style.display = "none";

  const txType = document.querySelector('input[name="txType"]:checked')?.value || "normal";

  try {
    const res = await fetch(`${API_BASE}/captcha?transaction_type=${txType}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();

    if (data.success && data.captcha_image) {
      captchaImg.src = data.captcha_image;
      captchaImg.style.display = "block";
      captchaPlaceholder.style.display = "none";
      state.captchaLoaded = true;

      // OCR 結果
      if (data.ocr_guess && data.ocr_guess.length >= 4) {
        state.ocrGuess = data.ocr_guess;
        ocrValue.textContent = data.ocr_guess;
        ocrHint.style.display = "flex";
        captchaInput.value = data.ocr_guess;
        updateQueryBtn();
        return true;
      } else {
        state.ocrGuess = "";
        captchaInput.value = "";
        updateQueryBtn();
        return false;
      }
    } else {
      throw new Error(data.error || "取得驗證碼失敗");
    }
  } catch (err) {
    captchaPlaceholder.innerHTML = `<span style="color:#fc8181">❌ ${err.message}</span><span style="font-size:11px">點擊重試</span>`;
    showToast("驗證碼載入失敗：" + err.message, "error");
    state.ocrGuess = "";
    captchaInput.value = "";
    updateQueryBtn();
    return false;
  }
}

// ========== 執行查詢 ==========
async function doQuery() {
  if (queryBtn.disabled) return;

  const stockId = stockInput.value.trim();
  showLoading(`正在向證交所查詢 ${stockId} (一般與鉅額交易)...`);

  try {
    const res = await fetch(`${API_BASE}/query`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ stock_id: stockId }),
    });
    const data = await res.json();
    hideLoading();

    if (data.success) {
      state.stockId = stockId;
      state.rawData = data.data || [];
      renderResult(data);
      showToast(`✅ 查詢成功！共 ${data.total_rows} 筆資料`, "success");
    } else {
      showToast("❌ " + (data.error || "查詢失敗"), "error", 5000);
    }
  } catch (err) {
    hideLoading();
    showToast("網路錯誤：" + err.message, "error");
  }
}


// ========== 資料彙整邏輯 ==========
function aggregateData(rawData) {
  const brokers = {};
  let totalBuy = 0;
  let totalSell = 0;

  rawData.forEach(row => {
    const broker = row["證券商"];
    const buyQty = parseInt(row["買進股數"] || "0") || 0;
    const sellQty = parseInt(row["賣出股數"] || "0") || 0;

    totalBuy += buyQty;
    totalSell += sellQty;

    if (!brokers[broker]) {
      brokers[broker] = {
        name: broker,
        buy: 0,
        sell: 0,
        net: 0
      };
    }
    brokers[broker].buy += buyQty;
    brokers[broker].sell += sellQty;
    brokers[broker].net += (buyQty - sellQty);
  });

  const brokerList = Object.values(brokers);
  const uniqueBrokersCount = brokerList.length;

  return {
    brokerList,
    totalBuy,
    totalSell,
    uniqueBrokersCount
  };
}

// ========== 渲染統計卡片 ==========
function renderStatsCards(stats, rawDataLength) {
  const grid = $("statSummaryGrid");
  grid.innerHTML = `
    <div class="stat-summary-card">
      <span class="stat-num">${stats.uniqueBrokersCount.toLocaleString("zh-TW")}</span>
      <span class="stat-label">分點家數</span>
    </div>
    <div class="stat-summary-card">
      <span class="stat-num">${rawDataLength.toLocaleString("zh-TW")}</span>
      <span class="stat-label">明細筆數</span>
    </div>
    <div class="stat-summary-card">
      <span class="stat-num">${stats.totalBuy.toLocaleString("zh-TW")}</span>
      <span class="stat-label">總買進 (股)</span>
    </div>
    <div class="stat-summary-card">
      <span class="stat-num">${stats.totalSell.toLocaleString("zh-TW")}</span>
      <span class="stat-label">總賣出 (股)</span>
    </div>
  `;
}

// ========== 渲染主力看板 (Top 20) ==========
function renderDashboard(brokerList) {
  const container = $("dashboardWrapper");

  // 篩選與排序買超/賣超前 20 名
  const buyList = brokerList
    .filter(b => b.net > 0)
    .sort((a, b) => b.net - a.net)
    .slice(0, 20);

  const sellList = brokerList
    .filter(b => b.net < 0)
    .sort((a, b) => a.net - b.net)
    .slice(0, 20);

  // 取得最大絕對淨超值以設定進度條比例
  const maxNet = Math.max(
    ...buyList.map(b => b.net),
    ...sellList.map(b => Math.abs(b.net)),
    1
  );

  const buyHtml = buyList.map(b => {
    const pct = ((b.net / maxNet) * 100).toFixed(1);
    return `
      <div class="broker-row-item">
        <div class="broker-row-header">
          <span class="broker-row-name">${b.name}</span>
          <span class="broker-row-net buy">+${b.net.toLocaleString("zh-TW")}</span>
        </div>
        <div class="broker-progress-container">
          <div class="broker-progress-bar buy" style="width: ${pct}%"></div>
        </div>
        <div class="broker-row-detail">
          買 ${b.buy.toLocaleString("zh-TW")} · 賣 ${b.sell.toLocaleString("zh-TW")} 股
        </div>
      </div>
    `;
  }).join("");

  const sellHtml = sellList.map(b => {
    const pct = ((Math.abs(b.net) / maxNet) * 100).toFixed(1);
    return `
      <div class="broker-row-item">
        <div class="broker-row-header">
          <span class="broker-row-name">${b.name}</span>
          <span class="broker-row-net sell">${b.net.toLocaleString("zh-TW")}</span>
        </div>
        <div class="broker-progress-container">
          <div class="broker-progress-bar sell" style="width: ${pct}%"></div>
        </div>
        <div class="broker-row-detail">
          買 ${b.buy.toLocaleString("zh-TW")} · 賣 ${b.sell.toLocaleString("zh-TW")} 股
        </div>
      </div>
    `;
  }).join("");

  container.innerHTML = `
    <div class="top20-column">
      <h3 class="top20-title buy">▲ 主力買超 Top 20</h3>
      <div class="top20-list">
        ${buyHtml || '<div class="table-empty"><div class="empty-icon">📭</div><div>無買超分點資料</div></div>'}
      </div>
    </div>
    <div class="top20-column">
      <h3 class="top20-title sell">▼ 主力賣超 Top 20</h3>
      <div class="top20-list">
        ${sellHtml || '<div class="table-empty"><div class="empty-icon">📭</div><div>無賣超分點資料</div></div>'}
      </div>
    </div>
  `;
}

// ========== 渲染結果 ==========
function renderResult(data) {
  // 顯示結果區域
  resultSection.style.display = "flex";
  resultSection.style.flexDirection = "column";
  resultSection.style.gap = "16px";
  resultSection.scrollIntoView({ behavior: "smooth", block: "start" });

  // 標題資訊
  $("resultStockBadge").textContent = data.stock_id;
  $("resultTitle").textContent = data.title || ("股票代碼：" + data.stock_id);
  $("resultDate").textContent = data.date ? "📅 " + data.date : "📅 今日資料";

  // 動態更新產生日期/時間
  const now = new Date();
  const timeStr = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')} ${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}:${String(now.getSeconds()).padStart(2, '0')}`;
  $("resultSource").textContent = `資料來源：TWSE 券商買賣證券日報表 (公開資料) · 驗證碼由本 lab 辨識器自動辨識 · 產生於 ${timeStr}`;

  // 進行資料彙整
  const stats = aggregateData(data.data || []);

  // 渲染頂部卡片
  renderStatsCards(stats, (data.data || []).length);

  // 渲染主力看板
  renderDashboard(stats.brokerList);

  // 預設依買賣超降序排列
  state.sortColumn = "買賣超股數";
  state.sortDirection = "desc";

  // 預設顯示主力看板，隱藏明細
  state.currentTab = "dashboard";
  document.querySelectorAll(".tab-btn").forEach(b => {
    b.classList.toggle("active", b.dataset.tab === "dashboard");
  });
  $("dashboardWrapper").style.display = "grid";
  $("detailTableWrapper").style.display = "none";
}

// ========== 處理表頭排序 ==========
window.handleSort = function(column) {
  if (state.sortColumn === column) {
    state.sortDirection = state.sortDirection === "asc" ? "desc" : "asc";
  } else {
    state.sortColumn = column;
    state.sortDirection = "desc";
  }
  renderTable();
};

// ========== 格式化股數為股數與張數 ==========
function formatVolume(valStr) {
  const num = parseFloat(valStr.replace(/,/g, ""));
  if (isNaN(num)) return valStr;
  const formattedShares = num.toLocaleString("zh-TW");
  const lots = num / 1000;
  const formattedLots = lots.toLocaleString("zh-TW", { minimumFractionDigits: 0, maximumFractionDigits: 2 });
  return `<div class="vol-container">
    <span class="vol-shares">${formattedShares}</span>
    <span class="vol-lots">${formattedLots} 張</span>
  </div>`;
}

// ========== 渲染表格 ==========
function renderTable() {
  const { rawData, currentTab, searchKeyword, sortColumn, sortDirection } = state;

  if (!rawData || rawData.length === 0) {
    tableContainer.innerHTML = "";
    tableEmpty.style.display = "flex";
    return;
  }

  // 過濾資料
  let rows = [...rawData];

  // 關鍵字搜尋
  if (searchKeyword) {
    rows = rows.filter(r => Object.values(r).some(v => v.toLowerCase?.().includes(searchKeyword)));
  }

  // 排序資料
  if (sortColumn) {
    const dir = sortDirection === "asc" ? 1 : -1;
    rows.sort((a, b) => {
      let valA = a[sortColumn] || "";
      let valB = b[sortColumn] || "";

      const numA = parseFloat(valA.replace(/,/g, ""));
      const numB = parseFloat(valB.replace(/,/g, ""));

      if (!isNaN(numA) && !isNaN(numB)) {
        return (numA - numB) * dir;
      }
      return valA.localeCompare(valB, "zh-TW") * dir;
    });
  }

  if (rows.length === 0) {
    tableContainer.innerHTML = "";
    tableEmpty.style.display = "flex";
    return;
  }
  tableEmpty.style.display = "none";

  // 產生表頭
  const headers = Object.keys(rows[0]);
  const headerHtml = headers.map(h => {
    const isSorted = sortColumn === h;
    const icon = isSorted ? (sortDirection === "asc" ? " ▲" : " ▼") : "";
    let cls = "sortable";
    if (h.includes("股數") || h.includes("買") || h.includes("賣") || h.includes("單價")) {
      cls += " text-right";
    }
    return `<th class="${cls}" onclick="handleSort('${h}')">${h}<span class="sort-icon">${icon}</span></th>`;
  }).join("");

  // 產生表格列
  const rowsHtml = rows.map((row, idx) => {
    const cells = headers.map(h => {
      const val = row[h] || "";
      const num = parseFloat(val.replace(/,/g, ""));

      // 決定 class/align
      let cls = "";
      if (h.includes("買進") || h.includes("買")) cls = "cell-buy text-right";
      if (h.includes("賣出") || h.includes("賣")) cls = "cell-sell text-right";
      if (h.includes("買賣超") || h.includes("淨")) {
        // 配合主力看板，買超綠色，賣超紅色
        cls = num >= 0 ? "cell-net-buy text-right" : "cell-net-sell text-right";
      }
      if (h.includes("單價") || h.includes("價格")) {
        cls = "cell-price text-right";
      }

      // 名次 badge
      if ((h.includes("名次") || h.includes("排") || h.includes("序")) && !isNaN(num)) {
        const rankClass = num === 1 ? "gold" : num === 2 ? "silver" : num === 3 ? "bronze" : "normal";
        return `<td><span class="rank-badge ${rankClass}">${val}</span></td>`;
      }

      // 股數欄位格式化（顯示 股數 與 張數）
      if (h.includes("股數") && !isNaN(num)) {
        return `<td class="${cls}">${formatVolume(val)}</td>`;
      }

      // 數字格式化
      if (!isNaN(num) && val && !h.includes("代號") && !h.includes("ID")) {
        const formatted = num.toLocaleString("zh-TW");
        return `<td class="${cls}">${formatted}</td>`;
      }

      return `<td class="${cls}">${val}</td>`;
    }).join("");
    return `<tr>${cells}</tr>`;
  }).join("");

  tableContainer.innerHTML = `
    <table class="data-table">
      <thead><tr>${headerHtml}</tr></thead>
      <tbody>${rowsHtml}</tbody>
    </table>
  `;
}

// ========== 匯出 CSV ==========
function exportCSV() {
  if (!state.rawData.length) return;

  const headers = Object.keys(state.rawData[0]);
  const csvRows = [headers.join(",")];
  state.rawData.forEach(row => {
    const vals = headers.map(h => `"${(row[h] || "").replace(/"/g, '""')}"`);
    csvRows.push(vals.join(","));
  });

  const blob = new Blob(["\uFEFF" + csvRows.join("\n")], { type: "text/csv;charset=utf-8;" });
  const url  = URL.createObjectURL(blob);
  const a    = document.createElement("a");
  a.href     = url;
  a.download = `TWSE_${state.stockId}_${new Date().toISOString().slice(0,10)}.csv`;
  a.click();
  URL.revokeObjectURL(url);
  showToast("📥 CSV 已匯出", "success");
}

// ========== Loading ==========
function showLoading(msg = "載入中...") {
  loadingText.textContent = msg;
  loadingOverlay.style.display = "flex";
}

function hideLoading() {
  loadingOverlay.style.display = "none";
}

// ========== Toast 通知 ==========
function showToast(msg, type = "info", duration = 3500) {
  const icons = { success: "✅", error: "❌", info: "ℹ️" };
  const toast = document.createElement("div");
  toast.className = `toast ${type}`;
  toast.innerHTML = `<span>${icons[type] || "ℹ️"}</span><span>${msg}</span>`;
  toastContainer.appendChild(toast);
  setTimeout(() => {
    toast.style.animation = "toastIn 0.3s ease reverse";
    setTimeout(() => toast.remove(), 300);
  }, duration);
}

// ========== 工具函式 ==========
function formatNum(n) {
  if (n >= 1000) return (n / 1000).toFixed(1) + "K";
  return n.toLocaleString("zh-TW");
}
