// ======== 通用工具 ========
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

function showToast(msg, type = "info") {
  const t = document.createElement("div");
  t.className = `toast ${type}`;
  t.textContent = msg;
  document.body.appendChild(t);
  setTimeout(() => t.remove(), 2500);
}

async function api(url, options = {}) {
  const opts = {
    headers: { "Content-Type": "application/json" },
    ...options,
  };
  if (opts.body && typeof opts.body !== "string") {
    opts.body = JSON.stringify(opts.body);
  }
  const resp = await fetch(url, opts);
  const data = await resp.json().catch(() => ({}));
  if (!data.ok && opts._silent !== true) {
    showToast(data.msg || "请求失败", "error");
  }
  return data;
}

function formatMoney(n) {
  return "¥" + (Number(n) || 0).toFixed(2);
}

function confirmDialog(msg) {
  return new Promise(resolve => {
    const mask = document.createElement("div");
    mask.className = "modal-mask show";
    mask.innerHTML = `
      <div class="modal" style="width:360px">
        <div class="modal-header">操作确认</div>
        <div class="modal-body">${msg}</div>
        <div class="modal-footer">
          <button class="btn" data-act="cancel">取消</button>
          <button class="btn btn-danger" data-act="ok">确定</button>
        </div>
      </div>`;
    document.body.appendChild(mask);
    mask.querySelectorAll("button").forEach(b => {
      b.onclick = () => {
        const result = b.dataset.act === "ok";
        mask.remove();
        resolve(result);
      };
    });
  });
}

// 简易路由高亮
(function highlightNav() {
  const path = location.pathname;
  $$(".sidebar nav a").forEach(a => {
    if (a.getAttribute("href") === path) a.classList.add("active");
  });
})();

// ============ 定价预览弹窗（选品市场 & 定价上架 共用）============
let _shopCatsCache = null;
const _LAUNCH_RATES = [0.10, 0.20, 0.30, 0.50, 1.00];

async function openLaunchPreviewModal(products, opts = {}) {
  /**
   * products: [{ id?, goods_id, title, goods_image, purchase_price, markup_rate?, sales_count?, cat_missing?, shop_category_id? }]
   * opts: { direct: true } —— 从选品市场直接上架（不走选品池）
   */
  const isDirect = !!opts.direct;
  let currentRate = products[0]?.markup_rate || 0.20;

  function calcSalePrice(p, rate) { return +(p.purchase_price * (1 + rate)).toFixed(2); }
  function calcProfit(p, salePrice) { return salePrice > 0 ? +((salePrice - p.purchase_price) / salePrice * 100).toFixed(1) : 0; }

  // 判断缺类目（动态计算，因为类目选择后会更新 products）
  const getMissingCat = () => products.filter(p => !p.shop_category_id);

  // 先预加载店铺类目（选品市场直接上架模式需要在弹窗内选类目）
  if (isDirect && getMissingCat().length) {
    if (!_shopCatsCache) {
      const d = await api("/api/shop_categories", { _silent: true });
      _shopCatsCache = d.ok ? (d.leaf_categories || []) : [];
    }
  }

  // 🆕 预加载拼多多店铺列表 —— 每行商品独立选店铺
  let _shops = [];
  try {
    const sd = await api("/api/shops", { _silent: true });
    if (sd.ok) _shops = sd.data || [];
  } catch(e) {}
  // 每行默认值 = 当前活跃店铺（没有则第一个）
  _shops.sort((a,b) => (b.is_active ? 1 : 0) - (a.is_active ? 1 : 0));
  const defaultShopId = _shops.find(s => s.is_active)?.id || _shops[0]?.id || null;
  // 给每个 product 注入 target_shop_id（如果还没有）
  products.forEach(p => { if (!p.target_shop_id) p.target_shop_id = defaultShopId; });

  // 生成行内店铺下拉 HTML
  function shopSelectHtml(rowIdx) {
    if (!_shops.length) return `<span style="color:#ff4d4f; font-size:11px">⚠️ 未绑定店铺</span>`;
    return `
      <select class="select row-shop-select" data-idx="${rowIdx}" style="width:110px; font-size:12px; height:30px; padding:0 6px">
        ${_shops.map(s => `<option value="${s.id}" ${s.id === products[rowIdx].target_shop_id ? 'selected' : ''}>
          ${s.shop_name}</option>`).join("")}
      </select>`;
  }

  const mask = document.createElement("div");
  mask.className = "modal-mask show";

  function buildSummary() {
    const s = { totalPurchase: 0, totalSale: 0, totalProfit: 0 };
    products.forEach(p => {
      const sale = calcSalePrice(p, currentRate);
      s.totalPurchase += p.purchase_price;
      s.totalSale += sale;
      s.totalProfit += (sale - p.purchase_price);
    });
    s.avgMargin = s.totalSale > 0 ? (s.totalProfit / s.totalSale * 100).toFixed(1) : "0";
    return s;
  }

  function ratePresetBtnHtml(activeRate) {
    return _LAUNCH_RATES.map(r =>
      `<button class="launch-preset ${activeRate === r ? 'active' : ''}" data-rate="${r}">+${Math.round(r*100)}%</button>`
    ).join("");
  }

  function rowHtml(p, idx) {
    const sale = calcSalePrice(p, currentRate);
    const margin = calcProfit(p, sale);
    const profit = +(sale - p.purchase_price).toFixed(2);
    const catHtml = p.shop_category_id
      ? `<span class="badge badge-info" style="margin-top:4px">${p.shop_category_name || '已选'}</span>`
      : `<button class="btn btn-sm pick-cat-inline" data-idx="${idx}" data-no="1"
                 style="margin-top:4px; background:#1890ff; border-color:#1890ff">📁 选类目</button>`;
    return `
      <div class="launch-row" data-idx="${idx}">
        <div class="launch-img"><img src="${p.goods_image || ''}" onerror="this.style.display='none'"></div>
        <div class="launch-info">
          <div class="launch-title" title="${p.title}">${p.title}</div>
          <div class="launch-meta">
            <span>📦 拿货价 <b>￥${p.purchase_price.toFixed(2)}</b></span>
            ${p.sales_count != null ? `<span class="launch-meta-gap">📈 参考销量 <b>${(p.sales_count || 0).toLocaleString()}</b></span>` : ''}
          </div>
          <div class="launch-meta" style="margin-top:4px">
            🎯 上架到：${shopSelectHtml(idx)}
            ${catHtml}
          </div>
        </div>
        <div class="launch-price-col">
          <div class="launch-sale">￥<b>${sale.toFixed(2)}</b></div>
          <div class="launch-profit">利润 ￥${profit.toFixed(2)} · ${margin}%</div>
        </div>
      </div>
    `;
  }

  function render() {
    const stats = buildSummary();
    const rowsHtml = products.map((p, i) => rowHtml(p, i)).join("");
    const headerTitle = isDirect ? "🚀 直接上架预览（保存+上架一步完成）" : "🚀 批量定价 & 上架预览";

    mask.innerHTML = `
      <div class="modal modal-launch">
        <div class="modal-header">
          ${headerTitle}
          <span class="launch-count">共 ${products.length} 件商品</span>
        </div>
        ${_shops.length ? `
          <div class="launch-shop-banner">
            🏪 你绑定了 <b>${_shops.length}</b> 个店铺 —— 每行商品可独立选目标店铺
          </div>` : `
          <div class="launch-shop-banner" style="color:#d97706">
            ⚠️ 还没绑定拼多多店铺 → 请先去「🏪 拼多多管理」绑定
          </div>`}
        <div class="launch-summary">
          <div class="launch-stat"><div class="launch-stat-label">拿货总成本</div><div class="launch-stat-value">￥${stats.totalPurchase.toFixed(2)}</div></div>
          <div class="launch-stat-arrow">→</div>
          <div class="launch-stat"><div class="launch-stat-label">预计总售价</div><div class="launch-stat-value launch-stat-sale">￥${stats.totalSale.toFixed(2)}</div></div>
          <div class="launch-stat-arrow">→</div>
          <div class="launch-stat"><div class="launch-stat-label">预计总利润</div><div class="launch-stat-value launch-stat-profit">￥${stats.totalProfit.toFixed(2)}</div></div>
          <div class="launch-stat"><div class="launch-stat-label">平均利润率</div><div class="launch-stat-value launch-stat-profit">${stats.avgMargin}%</div></div>
        </div>
        <div class="launch-rate-control">
          <span class="launch-rate-label">加价率：</span>
          <input class="input launch-rate-input" type="range" min="-0.50" max="3.00" step="0.01" value="${currentRate}">
          <input class="input launch-rate-num" type="number" min="-0.50" max="9.00" step="0.01" value="${currentRate.toFixed(2)}">
          <span class="launch-rate-unit">= 加价 <b>${Math.round(currentRate * 100)}%</b></span>
          <div class="launch-rate-presets">${ratePresetBtnHtml(currentRate)}</div>
          <div class="launch-rate-hint">💡 负数=清仓，0=平出，正数=加价；拼多多售价最低不能低于拿货价</div>
        </div>
        <div class="modal-body launch-body">${rowsHtml}</div>
        <div class="modal-footer">
          <button class="btn" id="launchCancelBtn">取消</button>
          <button class="btn btn-primary" id="launchConfirmBtn">
            ✅ 确认上架 ${products.length} 件
            ${getMissingCat().length ? `<span style="color:#ff4d4f">（⚠️ ${getMissingCat().length}件缺类目）</span>` : ''}
          </button>
        </div>
      </div>
    `;
    bindControls();
  }

  function bindControls() {
    const slider = mask.querySelector(".launch-rate-input");
    const num = mask.querySelector(".launch-rate-num");
    const pctLabel = slider.parentElement.querySelector(".launch-rate-unit b");

    const applyRate = () => {
      slider.value = currentRate;
      num.value = currentRate.toFixed(2);
      pctLabel.textContent = Math.round(currentRate * 100) + "%";
      updatePrices(); updateSummary(); updatePresets();
    };
    slider.oninput = () => { currentRate = parseFloat(slider.value); applyRate(); };
    num.oninput = () => { let v = parseFloat(num.value); if (!isNaN(v)) { currentRate = v; applyRate(); } };

    mask.querySelectorAll(".launch-preset").forEach(btn => {
      btn.onclick = () => { currentRate = parseFloat(btn.dataset.rate); applyRate(); };
    });

    mask.querySelector("#launchCancelBtn").onclick = () => mask.remove();

    // 选类目按钮
    mask.querySelectorAll(".pick-cat-inline").forEach(btn => {
      btn.onclick = (e) => { e.stopPropagation(); pickCategoryForRow(+btn.dataset.idx); };
    });

    // 🆕 行内店铺 select 变更 —— 直接写回 product.target_shop_id
    mask.querySelectorAll(".row-shop-select").forEach(sel => {
      sel.onchange = () => { products[+sel.dataset.idx].target_shop_id = +sel.value; };
    });

    mask.querySelector("#launchConfirmBtn").onclick = async () => {
      const mc = getMissingCat();
      if (mc.length) {
        showToast(`⚠️ ${mc.length} 件商品未选店铺类目，上架会失败！请先选类目`, "warning");
        return;
      }
      mask.querySelector("#launchConfirmBtn").disabled = true;
      mask.querySelector("#launchConfirmBtn").innerHTML = "⏳ 上架中...";
      await doLaunch(isDirect);
    };
  }

  function pickCategoryForRow(idx) {
    const cats = _shopCatsCache || [];
    if (!cats.length) { showToast("店铺没有可发布类目", "warning"); return; }
    const catRows = cats.map(c =>
      `<div class="cat-option" data-idx="${idx}" data-cat-id="${c.cat_id}" data-cat-name="${c.cat_name}"
           style="padding:8px 12px; cursor:pointer; border-bottom:1px solid #f0f0f0">
         ${'　'.repeat(c.level - 1)}${c.cat_name}
       </div>`).join("");
    const catMask = document.createElement("div");
    catMask.className = "modal-mask show";
    catMask.innerHTML = `
      <div class="modal" style="width:480px">
        <div class="modal-header">📁 选择店铺类目</div>
        <div class="modal-body" style="max-height:380px; overflow-y:auto">${catRows}</div>
        <div class="modal-footer"><button class="btn" id="catCancel">取消</button></div>
      </div>`;
    document.body.appendChild(catMask);
    catMask.querySelectorAll(".cat-option").forEach(el => {
      el.onclick = () => {
        products[idx].shop_category_id = +el.dataset.catId;
        products[idx].shop_category_name = el.dataset.catName;
        catMask.remove();
        // 重渲染弹窗（保持加价率等状态）
        render();
      };
    });
    catMask.querySelector("#catCancel").onclick = () => catMask.remove();
  }

  function updatePrices() {
    mask.querySelectorAll(".launch-row").forEach(row => {
      const idx = +row.dataset.idx, p = products[idx];
      const sale = calcSalePrice(p, currentRate);
      const margin = calcProfit(p, sale);
      const profit = +(sale - p.purchase_price).toFixed(2);
      row.querySelector(".launch-sale b").textContent = sale.toFixed(2);
      row.querySelector(".launch-profit").textContent = `利润 ￥${profit.toFixed(2)} · ${margin}%`;
    });
  }
  function updateSummary() {
    const s = buildSummary();
    const vals = mask.querySelectorAll(".launch-stat-value");
    vals[0].textContent = "￥" + s.totalPurchase.toFixed(2);
    vals[1].textContent = "￥" + s.totalSale.toFixed(2);
    vals[2].textContent = "￥" + s.totalProfit.toFixed(2);
    vals[3].textContent = s.avgMargin + "%";
  }
  function updatePresets() {
    mask.querySelectorAll(".launch-preset").forEach(b => {
      b.classList.toggle("active", parseFloat(b.dataset.rate) === currentRate);
    });
  }

  async function doLaunch(isDirect) {
    let ids = [];
    let launchPlan = [];  // 🆕 每行的 {product_id, shop_id} 对应关系
    try {
      if (isDirect) {
        const saveData = {
          items: products.map(p => ({
            goods_id: p.goods_id, title: p.title, image: p.goods_image,
            group_price: p.purchase_price, origin_price: +(p.purchase_price * 1.3).toFixed(2),
            cat_id: p.cat_id || 0,
            shop_category_id: p.shop_category_id,
            shop_category_name: p.shop_category_name,
          }))
        };
        const saveResp = await api("/api/save_to_pool", { method: "POST", body: saveData });
        if (!saveResp.ok) { mask.remove(); return; }
        ids = saveResp.saved_ids || saveResp.ids || [];
      } else {
        ids = products.map(p => p.id);
      }

      // 🆕 收集每行的店铺目标（支持同商品不同店铺）
      launchPlan = ids.map((pid, i) => ({
        product_id: pid,
        shop_id: products[i].target_shop_id,
      }));

      const d = await api("/api/launch", {
        method: "POST", body: { launch_plan: launchPlan, markup_rate: currentRate, publish_now: true }
      });
      mask.remove();
      if (!d.ok) return;
      const succ = d.results.filter(r => r.ok).length;
      const fail = d.results.length - succ;
      showToast(succ === d.results.length
        ? `🎉 全部 ${succ} 件成功上架！`
        : `✅ 成功 ${succ} 件，❌ 失败 ${fail} 件`,
        succ ? "success" : "error");
      if (typeof window.loadPool === "function") window.loadPool();
      // 清掉选品市场的选中
      selected?.clear && selected.clear();
    } catch (e) {
      mask.remove();
      showToast("上架异常: " + e.message, "error");
    }
  }

  document.body.appendChild(mask);
  render();
}
