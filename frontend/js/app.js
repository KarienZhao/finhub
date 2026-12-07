/* ============================================================
   基金与股票研判中心 · 前端逻辑
   无构建步骤，原生 JS。所有模块数据来自一次 /api/analyze 响应，
   侧边栏只负责切换「展示哪个模块」。
   ============================================================ */

(function () {
  'use strict';

  var state = {
    meta: null,
    assetType: 'stock',
    data: null,          // /api/analyze 响应
    view: 'search',
    statement: 'income',
    periodMode: 'annual',
    reportCategory: '全部',
    klineRange: 120,
    navRange: 250,
    trend: 'revenue',
    watchCache: []
  };

  var STATEMENT_TITLES = { income: '利润表', balance: '资产负债表', cashflow: '现金流量表' };
  var RATIO_ROWS = [
    { key: 'revenue', label: '营业总收入', type: 'money' },
    { key: 'net_profit', label: '归母净利润', type: 'money' },
    { key: 'deduct_net_profit', label: '扣非归母净利润', type: 'money' },
    { key: 'gross_margin', label: '销售毛利率', type: 'pct' },
    { key: 'net_margin', label: '销售净利率', type: 'pct' },
    { key: 'roe', label: 'ROE（加权）', type: 'pct' },
    { key: 'roa', label: '总资产收益率', type: 'pct' },
    { key: 'revenue_yoy', label: '营收同比', type: 'pct', colored: true },
    { key: 'profit_yoy', label: '净利同比', type: 'pct', colored: true },
    { key: 'debt_ratio', label: '资产负债率', type: 'pct' },
    { key: 'current_ratio', label: '流动比率', type: 'num' },
    { key: 'asset_turnover', label: '总资产周转率', type: 'num' },
    { key: 'equity_multiplier', label: '权益乘数', type: 'num' },
    { key: 'ocf', label: '经营现金流净额', type: 'money' },
    { key: 'fcf', label: '自由现金流', type: 'money' },
    { key: 'ocf_to_profit', label: '净现比', type: 'num' },
    { key: 'cash_to_revenue', label: '收现比', type: 'num' },
    { key: 'inventory_days', label: '存货周转天数', type: 'num' },
    { key: 'receivable_days', label: '应收周转天数', type: 'num' },
    { key: 'expense_ratio', label: '三费占比', type: 'pct' }
  ];

  var QUICK = [
    { asset: 'stock', code: '600519', name: '贵州茅台' },
    { asset: 'stock', code: '000858', name: '五粮液' },
    { asset: 'stock', code: '300750', name: '宁德时代' },
    { asset: 'stock', code: '600036', name: '招商银行' },
    { asset: 'fund', code: '000001', name: '华夏成长混合' },
    { asset: 'fund', code: '110011', name: '易方达中小盘' }
  ];

  var MODULE_GUIDE = [
    { title: '概览与行情', desc: '实时价格、估值指标、前复权日线、关键财务快照。' },
    { title: '三大报表', desc: '利润表 / 资产负债表 / 现金流量表，可只看年报。' },
    { title: '财务分析', desc: '五维评分、杜邦分解、核心指标趋势、比率明细。' },
    { title: '年报与公告', desc: '定期报告与公告清单，年报可直接打开 PDF。' },
    { title: '财经资讯', desc: '采集网页财经内容并落库去重，可回看历史。' },
    { title: '研判结论', desc: '亮点、风险提示与综合评级，一键沉淀到自选。' }
  ];

  // ---------------------------------------------------------------- 工具

  function $(id) { return document.getElementById(id); }

  function esc(text) {
    return String(text == null ? '' : text)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function num(value) {
    if (value == null || value === '' || isNaN(value)) return null;
    return Number(value);
  }

  function fmtMoney(value) {
    var v = num(value);
    if (v == null) return '—';
    var abs = Math.abs(v);
    if (abs >= 1e8) return (v / 1e8).toFixed(2) + ' 亿';
    if (abs >= 1e4) return (v / 1e4).toFixed(2) + ' 万';
    return v.toFixed(2);
  }

  function fmtPct(value, digits) {
    var v = num(value);
    if (v == null) return '—';
    return v.toFixed(digits == null ? 2 : digits) + '%';
  }

  function fmtNum(value, digits) {
    var v = num(value);
    if (v == null) return '—';
    return v.toFixed(digits == null ? 2 : digits);
  }

  function fmtValue(value, type) {
    if (type === 'money') return fmtMoney(value);
    if (type === 'pct') return fmtPct(value);
    return fmtNum(value);
  }

  function colored(value, text) {
    var v = num(value);
    if (v == null) return esc(text);
    var cls = v > 0 ? 'num-up' : (v < 0 ? 'num-down' : '');
    return '<span class="' + cls + '">' + esc(text) + '</span>';
  }

  function toast(message, isError) {
    var el = $('toast');
    el.textContent = message;
    el.className = 'toast' + (isError ? ' is-error' : '');
    el.hidden = false;
    clearTimeout(el._timer);
    el._timer = setTimeout(function () { el.hidden = true; }, 3200);
  }

  function api(path, options) {
    return fetch(path, options).then(function (resp) {
      if (!resp.ok) {
        return resp.json().catch(function () { return {}; }).then(function (body) {
          throw new Error(body.detail || ('请求失败：' + resp.status));
        });
      }
      return resp.json();
    });
  }

  // ---------------------------------------------------------------- 初始化

  function init() {
    bindEvents();
    api('/api/meta').then(function (meta) {
      state.meta = meta;
      renderSourcePill();
      renderQuickChips();
      renderModuleGuide();
      renderWatchStatusOptions();
      // 深链接场景下分析结果可能先于元信息返回，这里补渲染一次（报表科目名依赖元信息）
      if (state.data) renderAll();
    }).catch(function (err) {
      toast('元信息加载失败：' + err.message, true);
    });
    refreshWatchlist();
    applyDeepLink();
  }

  // 支持 ?asset=stock&code=600519&view=stock-statements 直接打开某个标的的指定模块
  function applyDeepLink() {
    var params = new URLSearchParams(window.location.search);
    var code = (params.get('code') || params.get('q') || '').trim();
    if (!code) return;
    var asset = params.get('asset') === 'fund' ? 'fund' : 'stock';
    state.deepView = params.get('view') || '';
    setAssetType(asset);
    $('searchInput').value = code;
    analyze(code, asset, params.get('refresh') === '1');
  }

  function renderSourcePill() {
    var sources = (state.meta && state.meta.sources) || [];
    var real = sources.filter(function (s) { return s.configured && !s.is_demo; });
    var label = real.length ? real[0].label : '内置演示数据';
    $('sourceLabel').textContent = label;
    $('btnSource').classList.toggle('is-demo', !real.length);
  }

  function renderQuickChips() {
    $('quickChips').innerHTML = QUICK.map(function (item) {
      return '<button class="chip" data-code="' + item.code + '" data-asset="' + item.asset + '">' +
        esc(item.name) + ' · ' + item.code + '</button>';
    }).join('');
  }

  function renderModuleGuide() {
    $('moduleGuide').innerHTML = MODULE_GUIDE.map(function (m) {
      return '<div class="module-card"><b>' + esc(m.title) + '</b><span>' + esc(m.desc) + '</span></div>';
    }).join('');
  }

  function renderWatchStatusOptions() {
    var statuses = (state.meta && state.meta.watch_statuses) || [];
    var options = statuses.map(function (s) {
      return '<option value="' + s.key + '">' + esc(s.label) + '</option>';
    }).join('');
    ['watchStatus', 'fundWatchStatus'].forEach(function (id) { $(id).innerHTML = options; });
    $('watchFilter').innerHTML = '<option value="">全部状态</option>' + options;
  }

  // ---------------------------------------------------------------- 事件

  function bindEvents() {
    // 侧边导航
    document.querySelectorAll('[data-view]').forEach(function (node) {
      node.addEventListener('click', function () {
        showView(node.getAttribute('data-view'));
      });
    });
    document.querySelectorAll('[data-toggle]').forEach(function (node) {
      node.addEventListener('click', function () {
        node.parentElement.classList.toggle('nav__group--open');
      });
    });

    // 标的类型
    $('assetTabs').addEventListener('click', function (event) {
      var btn = event.target.closest('[data-asset]');
      if (!btn) return;
      setAssetType(btn.getAttribute('data-asset'));
    });

    // 搜索
    var input = $('searchInput');
    var timer = null;
    input.addEventListener('input', function () {
      clearTimeout(timer);
      var keyword = input.value.trim();
      if (!keyword) { hideSuggest(); return; }
      timer = setTimeout(function () { suggest(keyword); }, 260);
    });
    input.addEventListener('keydown', function (event) {
      if (event.key === 'Enter') {
        hideSuggest();
        var keyword = input.value.trim();
        if (keyword) analyze(keyword, state.assetType, false);
      }
    });
    document.addEventListener('click', function (event) {
      if (!event.target.closest('.searchbox')) hideSuggest();
    });

    $('btnAnalyze').addEventListener('click', function () {
      var keyword = input.value.trim();
      if (!keyword) { toast('请输入代码或名称'); return; }
      hideSuggest();
      analyze(keyword, state.assetType, false);
    });

    $('suggest').addEventListener('click', function (event) {
      var item = event.target.closest('[data-code]');
      if (!item) return;
      hideSuggest();
      input.value = item.getAttribute('data-code');
      setAssetType(item.getAttribute('data-asset') || state.assetType);
      analyze(item.getAttribute('data-code'), item.getAttribute('data-asset') || state.assetType, false);
    });

    $('quickChips').addEventListener('click', function (event) {
      var chip = event.target.closest('[data-code]');
      if (!chip) return;
      setAssetType(chip.getAttribute('data-asset'));
      $('searchInput').value = chip.getAttribute('data-code');
      analyze(chip.getAttribute('data-code'), chip.getAttribute('data-asset'), false);
    });

    $('btnRefresh').addEventListener('click', function () {
      if (!state.data) return;
      analyze(state.data.code, state.data.asset_type, true);
    });

    $('btnWatch').addEventListener('click', function () {
      if (!state.data) return;
      saveWatch(state.data, $('watchNote').value || $('fundWatchNote').value, currentStatusSelect().value);
    });
    $('btnSaveWatch').addEventListener('click', function () {
      if (!state.data) return;
      saveWatch(state.data, $('watchNote').value, $('watchStatus').value);
    });
    $('btnSaveFundWatch').addEventListener('click', function () {
      if (!state.data) return;
      saveWatch(state.data, $('fundWatchNote').value, $('fundWatchStatus').value);
    });

    $('btnSource').addEventListener('click', function () { showView('sources'); });

    // 模块内 tab
    $('statementTabs').addEventListener('click', function (event) {
      var tab = event.target.closest('[data-statement]');
      if (!tab) return;
      state.statement = tab.getAttribute('data-statement');
      markActive('statementTabs', 'data-statement', state.statement);
      renderStatements();
    });
    $('periodTabs').addEventListener('click', function (event) {
      var tab = event.target.closest('[data-period]');
      if (!tab) return;
      state.periodMode = tab.getAttribute('data-period');
      markActive('periodTabs', 'data-period', state.periodMode);
      renderStatements();
    });
    $('reportTabs').addEventListener('click', function (event) {
      var tab = event.target.closest('[data-category]');
      if (!tab) return;
      state.reportCategory = tab.getAttribute('data-category');
      renderReports();
    });
    $('klineRange').addEventListener('click', function (event) {
      var btn = event.target.closest('[data-range]');
      if (!btn) return;
      state.klineRange = Number(btn.getAttribute('data-range'));
      markActive('klineRange', 'data-range', String(state.klineRange));
      renderKline();
    });
    $('navRange').addEventListener('click', function (event) {
      var btn = event.target.closest('[data-range]');
      if (!btn) return;
      state.navRange = Number(btn.getAttribute('data-range'));
      markActive('navRange', 'data-range', String(state.navRange));
      renderFundNav();
    });
    $('trendTabs').addEventListener('click', function (event) {
      var btn = event.target.closest('[data-trend]');
      if (!btn) return;
      state.trend = btn.getAttribute('data-trend');
      markActive('trendTabs', 'data-trend', state.trend);
      renderTrend();
    });

    $('watchFilter').addEventListener('change', refreshWatchlist);
    $('watchList').addEventListener('click', function (event) {
      var open = event.target.closest('[data-open]');
      if (open) {
        var asset = open.getAttribute('data-asset');
        var code = open.getAttribute('data-open');
        setAssetType(asset);
        $('searchInput').value = code;
        analyze(code, asset, false);
        return;
      }
      var remove = event.target.closest('[data-remove]');
      if (remove) {
        api('/api/watchlist/' + remove.getAttribute('data-asset') + '/' + remove.getAttribute('data-remove'), { method: 'DELETE' })
          .then(function () { toast('已移出自选'); refreshWatchlist(); })
          .catch(function (err) { toast(err.message, true); });
      }
    });
    $('watchList').addEventListener('change', function (event) {
      var select = event.target.closest('[data-status-code]');
      if (!select) return;
      var code = select.getAttribute('data-status-code');
      var asset = select.getAttribute('data-status-asset');
      api('/api/watchlist/' + asset + '/' + code, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ status: select.value })
      }).then(function () { toast('状态已更新'); refreshWatchlist(); })
        .catch(function (err) { toast(err.message, true); });
    });
  }

  function markActive(containerId, attr, value) {
    document.querySelectorAll('#' + containerId + ' [' + attr + ']').forEach(function (node) {
      node.classList.toggle('is-active', node.getAttribute(attr) === value);
    });
  }

  function currentStatusSelect() {
    return state.data && state.data.asset_type === 'fund' ? $('fundWatchStatus') : $('watchStatus');
  }

  function setAssetType(asset) {
    state.assetType = asset;
    document.querySelectorAll('#assetTabs [data-asset]').forEach(function (node) {
      node.classList.toggle('is-active', node.getAttribute('data-asset') === asset);
    });
    $('searchInput').placeholder = asset === 'fund'
      ? '输入基金代码或名称，如 000001 / 华夏成长'
      : '输入股票代码或名称，如 600519 / 茅台';
  }

  // ---------------------------------------------------------------- 检索

  function suggest(keyword) {
    api('/api/search?q=' + encodeURIComponent(keyword) + '&asset_type=' + state.assetType)
      .then(function (data) {
        var box = $('suggest');
        if (!data.items.length) {
          box.innerHTML = '<div class="suggest__empty">没有匹配的标的，可直接点击「开始分析」按代码查询</div>';
        } else {
          box.innerHTML = data.items.map(function (item) {
            return '<div class="suggest__item" data-code="' + esc(item.code) + '" data-asset="' + esc(item.asset_type) + '">' +
              '<span class="suggest__name">' + esc(item.name) + '</span>' +
              '<span class="suggest__code">' + esc(item.code) + '</span>' +
              '<span class="tag-source">' + (item.asset_type === 'fund' ? '基金' : '股票') + '</span>' +
              '</div>';
          }).join('');
        }
        box.hidden = false;
      })
      .catch(function () { hideSuggest(); });
  }

  function hideSuggest() { $('suggest').hidden = true; }

  // ---------------------------------------------------------------- 分析

  function analyze(code, assetType, refresh) {
    var btn = $('btnAnalyze');
    btn.disabled = true;
    btn.textContent = '分析中…';
    showLoading();

    api('/api/analyze', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ asset_type: assetType, code: code, periods: 24, refresh: !!refresh })
    }).then(function (data) {
      state.data = data;
      // 地址栏同步成可分享的深链接
      if (window.history && window.history.replaceState) {
        window.history.replaceState(
          null, '', '?asset=' + data.asset_type + '&code=' + encodeURIComponent(data.code)
        );
      }
      renderSubject();
      renderAll();
      showView(state.deepView || (assetType === 'fund' ? 'fund-overview' : 'stock-overview'));
      state.deepView = '';
      if (data.notes && data.notes.length) {
        $('noteNotice').textContent = data.notes.join('；');
        $('noteNotice').hidden = false;
      } else {
        $('noteNotice').hidden = true;
      }
      toast('分析完成：' + (data.name || data.code));
    }).catch(function (err) {
      toast(err.message, true);
      showView('search');
    }).finally(function () {
      btn.disabled = false;
      btn.textContent = '开始分析';
    });
  }

  function showLoading() {
    var target = state.assetType === 'fund' ? 'view-fund-overview' : 'view-stock-overview';
    document.querySelectorAll('.view').forEach(function (v) { v.classList.remove('is-active'); });
    $(target).classList.add('is-active');
    $('klineChart').innerHTML = '<div class="skeleton"></div>';
    $('navChart').innerHTML = '<div class="skeleton"></div>';
  }

  // ---------------------------------------------------------------- 视图切换

  function showView(name) {
    state.view = name;
    var needs = null;
    if (name.indexOf('stock-') === 0) needs = 'stock';
    if (name.indexOf('fund-') === 0) needs = 'fund';

    var target = 'view-' + name;
    if (needs && (!state.data || state.data.asset_type !== needs)) {
      $('phTitle').textContent = needs === 'fund' ? '请先分析一只基金' : '请先分析一只股票';
      $('phDesc').textContent = '在顶部搜索框输入代码或名称，点击「开始分析」后即可查看该模块。';
      target = 'view-placeholder';
    }

    document.querySelectorAll('.view').forEach(function (view) {
      view.classList.toggle('is-active', view.id === target);
    });
    document.querySelectorAll('.nav__subitem').forEach(function (node) {
      node.classList.toggle('is-active', node.getAttribute('data-view') === name);
    });
    document.querySelectorAll('.nav__item[data-view]').forEach(function (node) {
      node.classList.toggle('is-active', node.getAttribute('data-view') === name);
    });

    if (name === 'watchlist') refreshWatchlist();
    if (name === 'sources') renderSources();
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  // ---------------------------------------------------------------- 抬头

  function renderSubject() {
    var data = state.data;
    $('subject').hidden = false;
    $('subjectName').textContent = data.name || data.code;
    $('subjectCode').textContent = (data.asset_type === 'fund' ? '基金' : '股票') + ' · ' + data.code;

    var source = $('subjectSource');
    source.textContent = data.source_name || '';
    source.className = 'tag-source ' + (data.is_demo ? 'is-demo' : 'is-real');

    var cache = $('subjectCache');
    cache.hidden = !data.from_cache;
    cache.textContent = '缓存 ' + (data.cached_at || '').slice(11, 16);

    // 模块级数据源：主数据源之外还有补齐来源时明确标注
    var mixed = $('subjectMixed');
    var sources = (data.bundle && data.bundle.module_sources) || {};
    var extra = {};
    Object.keys(sources).forEach(function (k) {
      if (sources[k] && sources[k] !== data.source_name) extra[sources[k]] = true;
    });
    var extraNames = Object.keys(extra);
    if (extraNames.length) {
      mixed.textContent = '部分模块来自 ' + extraNames.join(' / ');
      mixed.hidden = false;
    } else {
      mixed.hidden = true;
    }

    var quote = data.bundle.quote;
    if (quote && quote.price) {
      var up = quote.change_pct >= 0;
      $('subjectPrice').innerHTML =
        '<span class="price-main ' + (up ? 'is-up' : 'is-down') + '">' + fmtNum(quote.price) + '</span>' +
        '<span class="price-change ' + (up ? 'is-up' : 'is-down') + '">' +
        (up ? '+' : '') + fmtNum(quote.change) + '　' + (up ? '+' : '') + fmtNum(quote.change_pct) + '%</span>' +
        '<span class="subject__code">数据源：' + esc(data.source_name) + '</span>';
    } else if (data.bundle.fund_profile) {
      var navList = data.bundle.fund_nav || [];
      var latest = navList.length ? navList[navList.length - 1] : null;
      $('subjectPrice').innerHTML = latest
        ? '<span class="price-main">' + fmtNum(latest.nav, 4) + '</span><span class="subject__code">单位净值 · ' + esc(latest.date) + '</span>'
        : '<span class="subject__code">暂无净值</span>';
    } else {
      $('subjectPrice').innerHTML = '';
    }

    var demo = $('demoNotice');
    demo.hidden = !data.is_demo;
    $('demoNoticeText').textContent = data.is_demo
      ? '真实数据源当前不可用（' + (data.notes.join('；') || '上游无响应') + '），以下内容为虚构示例。'
      : '';
  }

  function renderAll() {
    if (!state.data) return;
    if (state.data.asset_type === 'stock') {
      renderQuote();
      renderKline();
      renderSnapshot();
      renderStatements();
      renderAnalysis();
      renderReports();
      renderNews();
      renderConclusion();
    } else {
      renderFundProfile();
      renderFundNav();
      renderFundHoldings();
      renderFundNews();
      renderFundConclusion();
    }
  }

  // ---------------------------------------------------------------- 个股：概览

  function metricCard(label, value, sub, cls) {
    return '<div class="metric ' + (cls || '') + '"><div class="metric__label">' + esc(label) + '</div>' +
      '<div class="metric__value">' + esc(value) + '</div>' +
      (sub ? '<div class="metric__sub">' + esc(sub) + '</div>' : '') + '</div>';
  }

  function renderQuote() {
    var q = state.data.bundle.quote;
    if (!q) { $('quoteMetrics').innerHTML = '<div class="empty">暂无行情</div>'; return; }
    $('quoteMetrics').innerHTML = [
      metricCard('最新价', fmtNum(q.price), '', q.change_pct >= 0 ? 'is-up' : 'is-down'),
      metricCard('涨跌幅', (q.change_pct >= 0 ? '+' : '') + fmtNum(q.change_pct) + '%', '振幅 ' + fmtNum(q.amplitude_pct) + '%', q.change_pct >= 0 ? 'is-up' : 'is-down'),
      metricCard('市盈率 TTM', fmtNum(q.pe_ttm), '市净率 ' + fmtNum(q.pb)),
      metricCard('总市值', fmtMoney(q.total_mv), '流通 ' + fmtMoney(q.circ_mv)),
      metricCard('成交额', fmtMoney(q.amount), '换手 ' + fmtNum(q.turnover_pct) + '%'),
      metricCard('今开 / 昨收', fmtNum(q.open) + ' / ' + fmtNum(q.prev_close), '最高 ' + fmtNum(q.high) + ' · 最低 ' + fmtNum(q.low))
    ].join('');
  }

  function renderKline() {
    var points = state.data.bundle.kline || [];
    var slice = points.slice(-state.klineRange);
    Charts.candle($('klineChart'), { points: slice });
  }

  function renderSnapshot() {
    var a = state.data.analysis;
    var latest = a.latest || {};
    $('snapshotMetrics').innerHTML = [
      metricCard('营业总收入', fmtMoney(latest.revenue), latest.period_label),
      metricCard('归母净利润', fmtMoney(latest.net_profit), '同比 ' + fmtPct(latest.profit_yoy)),
      metricCard('ROE', fmtPct(latest.roe), '净利率 ' + fmtPct(latest.net_margin)),
      metricCard('毛利率', fmtPct(latest.gross_margin), '三费占比 ' + fmtPct(latest.expense_ratio)),
      metricCard('资产负债率', fmtPct(latest.debt_ratio), '流动比率 ' + fmtNum(latest.current_ratio)),
      metricCard('净现比', fmtNum(latest.ocf_to_profit), '经营现金流 ' + fmtMoney(latest.ocf)),
      metricCard('每股收益', fmtNum(latest.eps), '每股净资产 ' + fmtNum(latest.bps)),
      metricCard('综合评分', a.scores.total == null ? '—' : fmtNum(a.scores.total, 1), a.scores.rating + ' · ' + a.scores.rating_label)
    ].join('');
  }

  // ---------------------------------------------------------------- 个股：三大报表

  function renderStatements() {
    var bundle = state.data.bundle;
    var rows = bundle[state.statement] || [];
    if (state.periodMode === 'annual') {
      var annual = rows.filter(function (r) { return r.is_annual; });
      if (annual.length) rows = annual;
    }
    rows = rows.slice(0, 8);
    $('statementTitle').textContent = STATEMENT_TITLES[state.statement];
    $('statementCount').textContent = rows.length + ' 期';

    if (!rows.length) {
      $('statementTable').innerHTML = '<div class="empty"><strong>暂无报表数据</strong>该模块在上游未返回内容。</div>';
      return;
    }

    var labels = (state.meta && state.meta.statement_labels) || {};
    var keys = Object.keys(rows[0].items || {});
    var head = '<thead><tr><th>科目</th>' + rows.map(function (r) {
      return '<th>' + esc(r.period_label || r.report_date) + '</th>';
    }).join('') + '</tr></thead>';

    var body = keys.map(function (key) {
      var cells = rows.map(function (r) {
        var value = r.items[key];
        var isRatio = /RATIO$/.test(key);
        return '<td>' + (isRatio ? fmtNum(value) : fmtMoney(value)) + '</td>';
      }).join('');
      return '<tr><td class="is-key">' + esc(labels[key] || key) + '</td>' + cells + '</tr>';
    }).join('');

    $('statementTable').innerHTML = '<table class="table">' + head + '<tbody>' + body + '</tbody></table>';
  }

  // ---------------------------------------------------------------- 个股：财务分析

  function renderAnalysis() {
    var a = state.data.analysis;
    var dims = a.scores.dimensions || {};
    var items = Object.keys(dims).map(function (key) {
      return { label: dims[key].label, value: dims[key].score };
    });
    Charts.radar($('radarChart'), { items: items });

    var list = Object.keys(dims).map(function (key) {
      var d = dims[key];
      var score = d.score == null ? 0 : d.score;
      return '<div class="score-row"><div class="score-row__head"><span>' + esc(d.label) + '</span>' +
        '<b>' + (d.score == null ? '—' : d.score.toFixed(1)) + '</b></div>' +
        '<div class="score-bar"><i style="width:' + score + '%"></i></div></div>';
    }).join('');
    var total = a.scores.total;
    $('scoreList').innerHTML =
      '<div class="total-score"><span class="total-score__num">' + (total == null ? '—' : total.toFixed(1)) + '</span>' +
      '<span class="total-score__rating">' + esc(a.scores.rating + ' · ' + a.scores.rating_label) + '</span></div>' + list;

    var d = a.dupont;
    $('dupontBox').innerHTML =
      '<div class="dupont">' +
      '<div class="dupont__node"><b>' + fmtPct(d.net_margin) + '</b><small>销售净利率</small></div>' +
      '<span class="dupont__op">×</span>' +
      '<div class="dupont__node"><b>' + fmtNum(d.asset_turnover) + '</b><small>总资产周转率</small></div>' +
      '<span class="dupont__op">×</span>' +
      '<div class="dupont__node"><b>' + fmtNum(d.equity_multiplier) + '</b><small>权益乘数</small></div>' +
      '<span class="dupont__op">=</span>' +
      '<div class="dupont__node"><b>' + fmtPct(d.implied_roe) + '</b><small>推算 ROE</small></div>' +
      '</div>' +
      '<p class="dupont__note">' + esc(d.formula) + '；报表披露的加权 ROE 为 ' + fmtPct(d.reported_roe) +
      '，两者差异来自加权口径与平均资产口径的不同。</p>';

    renderTrend();
    renderRatioTable();
  }

  function renderTrend() {
    var series = (state.data.analysis.series || []).slice().reverse();
    var labels = series.map(function (r) { return r.period_label; });
    var config = {
      revenue: { bars: series.map(function (r) { return r.revenue; }), line: series.map(function (r) { return r.net_profit; }), barLabel: '营业总收入', lineLabel: '归母净利润', lineColor: '#f53f3f' },
      margin: { bars: series.map(function (r) { return r.gross_margin; }), line: series.map(function (r) { return r.net_margin; }), barLabel: '毛利率(%)', lineLabel: '净利率(%)', lineColor: '#f53f3f' },
      roe: { bars: series.map(function (r) { return r.roe; }), line: series.map(function (r) { return r.roa; }), barLabel: 'ROE(%)', lineLabel: 'ROA(%)', lineColor: '#f53f3f' },
      cash: { bars: series.map(function (r) { return r.ocf; }), line: series.map(function (r) { return r.fcf; }), barLabel: '经营现金流', lineLabel: '自由现金流', lineColor: '#f53f3f' }
    }[state.trend];
    Charts.dual($('trendChart'), Object.assign({ labels: labels }, config));
  }

  function renderRatioTable() {
    var series = (state.data.analysis.series || []).slice(0, 8);
    if (!series.length) {
      $('ratioTable').innerHTML = '<div class="empty">暂无比率数据</div>';
      return;
    }
    var head = '<thead><tr><th>指标</th>' + series.map(function (r) {
      return '<th>' + esc(r.period_label) + '</th>';
    }).join('') + '</tr></thead>';
    var body = RATIO_ROWS.map(function (row) {
      var cells = series.map(function (r) {
        var text = fmtValue(r[row.key], row.type);
        return '<td>' + (row.colored ? colored(r[row.key], text) : esc(text)) + '</td>';
      }).join('');
      return '<tr><td class="is-key">' + esc(row.label) + '</td>' + cells + '</tr>';
    }).join('');
    $('ratioTable').innerHTML = '<table class="table">' + head + '<tbody>' + body + '</tbody></table>';
  }

  // ---------------------------------------------------------------- 个股：年报与公告

  function renderReports() {
    var reports = state.data.bundle.reports || [];
    var categories = ['全部'];
    reports.forEach(function (r) {
      if (categories.indexOf(r.category) === -1) categories.push(r.category);
    });
    if (categories.indexOf(state.reportCategory) === -1) state.reportCategory = '全部';

    $('reportTabs').innerHTML = categories.map(function (cat) {
      return '<button class="tab' + (cat === state.reportCategory ? ' is-active' : '') + '" data-category="' + esc(cat) + '">' + esc(cat) + '</button>';
    }).join('');

    var list = state.reportCategory === '全部'
      ? reports
      : reports.filter(function (r) { return r.category === state.reportCategory; });

    $('reportCount').textContent = list.length + ' 条';
    if (!list.length) {
      $('reportList').innerHTML = '<div class="empty"><strong>暂无公告</strong>上游未返回公告数据。</div>';
      return;
    }
    $('reportList').innerHTML = list.map(function (r) {
      var link = r.pdf_url || r.url;
      return '<div class="item"><div class="item__body">' +
        '<div class="item__meta"><span class="tag-category' + (r.is_annual ? ' is-annual' : '') + '">' + esc(r.category) + '</span>' +
        '<span>' + esc(r.date) + '</span></div>' +
        '<h3 class="item__title">' + (link ? '<a href="' + esc(link) + '" target="_blank" rel="noopener">' + esc(r.title) + '</a>' : esc(r.title)) + '</h3>' +
        '</div>' +
        (link ? '<div class="item__actions"><a class="btn btn--outline btn--sm" href="' + esc(link) + '" target="_blank" rel="noopener">' + (r.pdf_url ? '打开 PDF' : '查看') + '</a></div>' : '') +
        '</div>';
    }).join('');
  }

  // ---------------------------------------------------------------- 资讯

  function newsHtml(items) {
    if (!items.length) {
      return '<div class="empty"><strong>暂无资讯</strong>上游未返回相关内容。</div>';
    }
    return items.map(function (n) {
      return '<div class="item"><div class="item__body">' +
        '<div class="item__meta"><span class="tag-source">' + esc(n.media_name || '资讯') + '</span>' +
        '<span>' + esc(n.published_at) + '</span>' +
        (n.source_name ? '<span class="tag-source is-real">' + esc(n.source_name) + '</span>' : '') + '</div>' +
        '<h3 class="item__title">' + (n.url ? '<a href="' + esc(n.url) + '" target="_blank" rel="noopener">' + esc(n.title) + '</a>' : esc(n.title)) + '</h3>' +
        '<p class="item__summary">' + esc(n.summary) + '</p>' +
        '</div></div>';
    }).join('');
  }

  function renderNews() {
    var items = state.data.bundle.news || [];
    $('newsCount').textContent = items.length + ' 条';
    $('newsList').innerHTML = newsHtml(items);
  }

  // ---------------------------------------------------------------- 结论

  function conclusionHtml(a) {
    var scores = a.scores || {};
    var highlights = (a.highlights || []).map(function (h) { return '<li>' + esc(h) + '</li>'; }).join('');
    return '<div class="total-score"><span class="total-score__num">' +
      (scores.total == null ? '—' : scores.total.toFixed(1)) + '</span>' +
      '<span class="total-score__rating">' + esc((scores.rating || '') + ' · ' + (scores.rating_label || '')) + '</span></div>' +
      '<ul class="conclusion__highlights">' + highlights + '</ul>' +
      '<p class="hint">评分为规则化打分（盈利 30% / 成长 20% / 偿债 15% / 营运 15% / 现金流 20%），' +
      '基于公开财报数据自动计算，仅供研究参考，不构成投资建议。</p>';
  }

  function riskHtml(risks) {
    return (risks || []).map(function (r) {
      return '<div class="risk risk--' + esc(r.level) + '"><div><div class="risk__title">' + esc(r.title) + '</div>' +
        '<div class="risk__detail">' + esc(r.detail) + '</div></div></div>';
    }).join('');
  }

  function renderConclusion() {
    var a = state.data.analysis;
    $('conclusionBox').innerHTML = conclusionHtml(a);
    $('riskList').innerHTML = riskHtml(a.risks);
  }

  // ---------------------------------------------------------------- 基金

  function renderFundProfile() {
    var p = state.data.bundle.fund_profile;
    var a = state.data.analysis;
    if (!p) {
      $('fundProfile').innerHTML = '<div class="empty">暂无基金概况</div>';
    } else {
      var rows = [
        ['基金全称', p.full_name], ['基金简称', p.name], ['基金代码', p.code],
        ['基金类型', p.fund_type], ['基金管理人', p.manager], ['基金托管人', p.custodian],
        ['基金经理', p.fund_manager], ['成立日期', p.establish_date], ['成立规模', p.establish_scale],
        ['净资产规模', p.net_asset], ['份额规模', p.share_scale], ['业绩比较基准', p.benchmark],
        ['跟踪标的', p.tracking], ['管理费率', p.manage_fee], ['托管费率', p.custody_fee],
        ['成立来分红', p.dividend]
      ];
      $('fundProfile').innerHTML = '<table class="table"><tbody>' + rows.map(function (r) {
        return '<tr><td class="is-key" style="width:160px">' + esc(r[0]) + '</td><td style="text-align:left">' + esc(r[1] || '—') + '</td></tr>';
      }).join('') + '</tbody></table>';
    }

    var stage = a.stage_returns || {};
    var names = { '1m': '近1月', '3m': '近3月', '6m': '近6月', '1y': '近1年', '2y': '近2年', '3y': '近3年' };
    $('fundStage').innerHTML = Object.keys(names).map(function (key) {
      var value = stage[key];
      var cls = value == null ? '' : (value > 0 ? 'is-up' : (value < 0 ? 'is-down' : ''));
      return metricCard(names[key], value == null ? '—' : fmtPct(value), '', cls);
    }).join('');
  }

  function renderFundNav() {
    var a = state.data.analysis;
    var all = state.data.bundle.fund_nav || [];
    var nav = all.slice(-state.navRange);
    var first = nav.length ? nav[0] : null;
    var last = nav.length ? nav[nav.length - 1] : null;
    // 区间收益跟随图表当前选中的区间，避免与走势图的区间不一致
    var rangeReturn = null;
    if (first && last) {
      var base = first.acc_nav || first.nav;
      var end = last.acc_nav || last.nav;
      if (base) rangeReturn = (end / base - 1) * 100;
    }
    $('fundMetrics').innerHTML = [
      metricCard('区间收益', fmtPct(rangeReturn), first && last ? first.date + ' → ' + last.date : '—', (rangeReturn || 0) >= 0 ? 'is-up' : 'is-down'),
      metricCard('年化收益', fmtPct(a.annual_return), '全样本 ' + a.nav_points + ' 个净值点', (a.annual_return || 0) >= 0 ? 'is-up' : 'is-down'),
      metricCard('年化波动', fmtPct(a.volatility), '最大回撤 ' + fmtPct(a.max_drawdown)),
      metricCard('夏普比率', fmtNum(a.sharpe), '卡玛 ' + fmtNum(a.calmar)),
      metricCard('持仓集中度', fmtPct(a.concentration), '前十大合计'),
      metricCard('综合评分', a.scores.total == null ? '—' : fmtNum(a.scores.total, 1), a.scores.rating + ' · ' + a.scores.rating_label)
    ].join('');

    Charts.line($('navChart'), {
      labels: nav.map(function (p) { return p.date; }),
      values: nav.map(function (p) { return p.acc_nav || p.nav; }),
      color: '#1890ff'
    });
  }

  function renderFundHoldings() {
    var holdings = state.data.bundle.fund_holdings || [];
    $('holdingsReport').textContent = state.data.bundle.holdings_report || '—';
    if (!holdings.length) {
      $('holdingsTable').innerHTML = '<div class="empty"><strong>暂无持仓</strong>该基金未披露股票持仓明细。</div>';
      return;
    }
    var body = holdings.map(function (h) {
      return '<tr><td class="is-key">' + h.rank + '</td><td style="text-align:left">' + esc(h.code) + '</td>' +
        '<td style="text-align:left">' + esc(h.name) + '</td><td>' + fmtPct(h.ratio) + '</td>' +
        '<td>' + fmtNum(h.shares) + '</td><td>' + fmtNum(h.market_value) + '</td></tr>';
    }).join('');
    $('holdingsTable').innerHTML = '<table class="table"><thead><tr><th>序号</th><th>代码</th><th>名称</th>' +
      '<th>占净值比</th><th>持股数(万股)</th><th>持仓市值(万元)</th></tr></thead><tbody>' + body + '</tbody></table>';
  }

  function renderFundNews() {
    var items = state.data.bundle.news || [];
    $('fundNewsCount').textContent = items.length + ' 条';
    $('fundNewsList').innerHTML = newsHtml(items);
  }

  function renderFundConclusion() {
    var a = state.data.analysis;
    $('fundConclusionBox').innerHTML = conclusionHtml(a);
    $('fundRiskList').innerHTML = riskHtml(a.risks);
  }

  // ---------------------------------------------------------------- 自选

  function saveWatch(data, note, status) {
    var scores = (data.analysis && data.analysis.scores) || {};
    api('/api/watchlist', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        asset_type: data.asset_type,
        code: data.code,
        name: data.name || '',
        note: note || '',
        rating: scores.rating || '',
        score: scores.total || 0
      })
    }).then(function () {
      if (status) {
        return api('/api/watchlist/' + data.asset_type + '/' + data.code, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ status: status, note: note || '' })
        });
      }
      return null;
    }).then(function () {
      toast('已沉淀到自选');
      refreshWatchlist();
    }).catch(function (err) { toast(err.message, true); });
  }

  function refreshWatchlist() {
    var status = $('watchFilter') ? $('watchFilter').value : '';
    api('/api/watchlist' + (status ? '?status=' + status : '')).then(function (data) {
      state.watchCache = data.items || [];
      $('watchBadge').textContent = data.items.length;
      $('watchCount').textContent = data.items.length + ' 条';
      if (!data.items.length) {
        $('watchList').innerHTML = '<div class="empty"><strong>自选库为空</strong>分析完标的后点击「加入自选」即可沉淀。</div>';
        return;
      }
      var statuses = (state.meta && state.meta.watch_statuses) || [];
      $('watchList').innerHTML = data.items.map(function (item) {
        var options = statuses.map(function (s) {
          return '<option value="' + s.key + '"' + (s.key === item.status ? ' selected' : '') + '>' + esc(s.label) + '</option>';
        }).join('');
        return '<div class="item"><div class="item__body">' +
          '<div class="item__meta"><span class="tag-category">' + (item.asset_type === 'fund' ? '基金' : '股票') + '</span>' +
          '<span>' + esc(item.code) + '</span>' +
          (item.rating ? '<span class="tag-source is-real">' + esc(item.rating) + ' · ' + fmtNum(item.score, 1) + '</span>' : '') +
          '<span>更新于 ' + esc((item.updated_at || '').slice(0, 16)) + '</span></div>' +
          '<h3 class="item__title">' + esc(item.name || item.code) + '</h3>' +
          (item.note ? '<p class="item__summary">' + esc(item.note) + '</p>' : '') +
          '</div>' +
          '<div class="item__actions">' +
          '<select class="select select--sm" data-status-code="' + esc(item.code) + '" data-status-asset="' + esc(item.asset_type) + '">' + options + '</select>' +
          '<button class="btn btn--outline btn--sm" data-open="' + esc(item.code) + '" data-asset="' + esc(item.asset_type) + '">重新分析</button>' +
          '<button class="btn btn--ghost btn--sm" data-remove="' + esc(item.code) + '" data-asset="' + esc(item.asset_type) + '">移出</button>' +
          '</div></div>';
      }).join('');
    }).catch(function (err) { toast(err.message, true); });
  }

  // ---------------------------------------------------------------- 数据源与任务

  function renderSources() {
    api('/api/sources').then(function (data) {
      $('sourceList').innerHTML = (data.sources || []).map(function (s) {
        var status = s.configured
          ? '<span class="source__status is-ok">可用</span>'
          : '<span class="source__status is-off">不可用</span>';
        return '<div class="source"><div class="source__head"><span class="source__name">' + esc(s.label) + '</span>' + status +
          (s.is_demo ? '<span class="tag-source is-demo">演示数据</span>' : '') +
          '<span class="tag-source">优先级 ' + s.priority + '</span></div>' +
          '<p class="source__desc">' + esc(s.description) + '</p>' +
          '<div class="source__meta">' +
          '<span>标的：' + esc(s.asset_types.join(' / ')) + '</span>' +
          '<span>模块：' + esc(s.datasets.length) + ' 个</span>' +
          (s.requires_credential ? '<span>凭据：<code>' + esc(s.credential_env) + '</code></span>' : '<span>无需凭据</span>') +
          (s.unavailable_reason ? '<span>原因：' + esc(s.unavailable_reason) + '</span>' : '') +
          '</div></div>';
      }).join('') +
        '<p class="hint">本地缓存快照：' + (data.cache.total || 0) + ' 条，最近更新 ' + esc(data.cache.latest || '—') + '。</p>';
    }).catch(function (err) { toast(err.message, true); });

    api('/api/jobs?limit=20').then(function (data) {
      var jobs = data.jobs || [];
      $('jobCount').textContent = jobs.length + ' 条';
      if (!jobs.length) {
        $('jobTable').innerHTML = '<div class="empty">暂无任务记录</div>';
        return;
      }
      var body = jobs.map(function (j) {
        return '<tr><td class="is-key">' + j.id + '</td><td style="text-align:left">' +
          (j.asset_type === 'fund' ? '基金' : '股票') + '</td><td style="text-align:left">' + esc(j.code) + '</td>' +
          '<td style="text-align:left">' + esc(j.name || '') + '</td><td>' + esc(j.status) + '</td>' +
          '<td>' + j.total + '</td><td style="text-align:left">' + esc(j.source_name || '') + '</td>' +
          '<td style="text-align:left">' + esc(j.created_at) + '</td></tr>';
      }).join('');
      $('jobTable').innerHTML = '<table class="table"><thead><tr><th>ID</th><th>类型</th><th>代码</th><th>名称</th>' +
        '<th>状态</th><th>模块数</th><th>数据源</th><th>时间</th></tr></thead><tbody>' + body + '</tbody></table>';
    }).catch(function () {});
  }

  document.addEventListener('DOMContentLoaded', init);
})();
