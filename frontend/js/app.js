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
    reportSelected: {},   // art_code -> true，批量下载的勾选状态
    klineRange: 120,
    navRange: 250,
    trend: 'revenue',
    watchCache: [],
    picks: null,
    picksLoading: null,
    potentialKind: 'stocks',
    classicKind: 'stocks',
    policies: null,
    policyFilter: 'all',
    verdict: null,
    verdictAsset: 'stock',
    universe: null,
    universeQuery: '',
    universeMarket: '',
    universePage: 1,
    deepView: '',
    jobPage: 1,
    jobPages: 1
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

  // 指标名词解释：分模块组织，同时用于指标卡的悬浮提示与卡片底部的折叠面板
  var GLOSSARY = {
    quote: [
      { term: '最新价', meaning: '最近一笔成交的价格，盘中实时更新（A 股行情约 3 秒一跳）。' },
      { term: '涨跌幅', meaning: '相对昨日收盘价的涨跌百分比；A股主板限制 ±10%，创业板/科创板 ±20%。' },
      { term: '振幅', meaning: '（当日最高-最低）/ 昨收，衡量日内波动剧烈程度。' },
      { term: '市盈率 TTM', meaning: '总市值 / 最近 12 个月归母净利润，衡量估值水平：大致代表“按当前盈利多少年回本”。同行业内越低越“便宜”，亏损时为负。' },
      { term: '市净率', meaning: '总市值 / 净资产（每股市价 / 每股净资产），重资产行业常用估值锚，破净（<1）说明市场认为资产在减值。' },
      { term: '总市值', meaning: '全部股本 × 现价，代表整个公司的市场定价。' },
      { term: '流通市值', meaning: '可自由交易股份 × 现价；限售股解禁会增大流通盘。' },
      { term: '成交额', meaning: '当日累计成交金额，反映交投活跃度。' },
      { term: '换手率', meaning: '成交量 / 流通股本，短线活跃度指标；异常放大常伴随消息或情绪波动。' },
      { term: '今开 / 昨收', meaning: '今日开盘集合竞价价格 / 昨日收盘价，跳空高开或低开反映隔夜预期变化。' },
      { term: '前复权', meaning: 'K 线把历史分红除权的影响折算进价格，使走势可直接比较，不影响涨跌幅计算。' }
    ],
    snapshot: [
      { term: '营业总收入', meaning: '报告期内经营活动取得的全部收入，观察规模与成长性的第一指标。' },
      { term: '归母净利润', meaning: '扣除全部成本税费后归属母公司股东的利润，直接衡量为股东赚到多少钱。' },
      { term: 'ROE', meaning: '净利润 / 加权平均净资产，股东每 1 元投入一年能赚多少；长期 >15% 通常代表优质生意。' },
      { term: '毛利率', meaning: '（营业收入-营业成本）/ 收入，扣除直接成本后的利润空间，体现产品定价权与竞争壁垒。' },
      { term: '净利率', meaning: '净利润 / 营业收入，每 1 元收入最终转化为多少利润。' },
      { term: '三费占比', meaning: '（销售+管理+财务费用）/ 营业收入，衡量费用管控能力，越低经营越“省”。' },
      { term: '资产负债率', meaning: '总负债 / 总资产，40%-60% 较常见；高于 70% 偿债压力偏大（银行等金融类除外）。' },
      { term: '流动比率', meaning: '流动资产 / 流动负债，衡量短期偿债能力，2 左右较健康。' },
      { term: '净现比', meaning: '经营现金流 / 净利润，接近或大于 1 说明利润有真金白银支撑，长期偏低需警惕。' },
      { term: '经营现金流', meaning: '经营活动实际收付的现金净额，用来验证利润的“含金量”。' },
      { term: '每股收益（EPS）', meaning: '归母净利润 / 总股本，每股赚多少钱，是估值计算的基础。' },
      { term: '每股净资产（BPS）', meaning: '净资产 / 总股本，市净率 = 股价 / BPS。' },
      { term: '综合评分', meaning: '对盈利、成长、偿债、营运、现金流五个维度的规则化加权评分（0-100），非投资建议。' }
    ],
    score: [
      { term: '五维评分', meaning: '把财务表现拆成五个维度打分：盈利、成长、偿债、营运、现金流，雷达图一眼看出强弱分布。' },
      { term: '盈利能力', meaning: '净利率、ROE、毛利率等，衡量“赚钱效率”。' },
      { term: '成长能力', meaning: '营收 / 净利同比增速，衡量“扩张速度”。' },
      { term: '偿债能力', meaning: '资产负债率、流动比率等，衡量“抗风险能力”。' },
      { term: '营运效率', meaning: '总资产周转率、存货 / 应收周转天数等，衡量“资产转得快不快”。' },
      { term: '现金流质量', meaning: '净现比、收现比等，衡量“利润是不是真金白银”。' },
      { term: '评级', meaning: '按综合评分映射的 A/B/C/D 档，仅描述财务强弱，不构成买卖建议。' }
    ],
    dupont: [
      { term: '杜邦分析', meaning: '把 ROE 拆成三个因子的框架：ROE = 销售净利率 × 总资产周转率 × 权益乘数。' },
      { term: '销售净利率', meaning: '“赚得多不多”：每 1 元收入留下多少利润。' },
      { term: '总资产周转率', meaning: '“转得快不快”：同样的资产做了多少生意，高周转是零售、制造类公司的典型模式。' },
      { term: '权益乘数', meaning: '“杠杆高不高”：总资产 / 股东权益，杠杆放大 ROE 也放大风险。' },
      { term: '推算 ROE', meaning: '三个因子相乘还原的 ROE；与报表披露的加权 ROE 有口径差异，趋势对比更有意义。' }
    ],
    trend: [
      { term: '营业总收入 / 归母净利润', meaning: '规模与利润的搭配看质量：增收不增利可能在打价格战，增利不增收可能在收缩换利润。' },
      { term: '毛利率 / 净利率', meaning: '两条线同向说明成本费用稳定；毛利率稳而净利率降，多半是费用或税负上升。' },
      { term: 'ROE / ROA', meaning: 'ROE 含杠杆成分，ROA 剔除杠杆；两者差距大说明回报依赖负债。' },
      { term: '经营现金流 / 自由现金流', meaning: '经营现金流持续低于净利润要排查应收账款；自由现金流是分红与再投资的真实弹药。' }
    ],
    ratio: RATIO_ROWS.map(function (row) {
      var map = {
        '营业总收入': '报告期内经营活动取得的全部收入，观察规模与成长性的第一指标。',
        '归母净利润': '扣除全部成本税费后归属母公司股东的利润，直接衡量为股东赚到多少钱。',
        '扣非归母净利润': '剔除一次性损益（出售资产、政府补助等）后的净利润，反映主业真实盈利。',
        '销售毛利率': '（营业收入-营业成本）/营业收入，每 1 元收入扣除直接成本后的利润空间。',
        '销售净利率': '净利润/营业收入，每 1 元收入最终转化为多少利润。',
        'ROE（加权）': '净利润/加权平均净资产，股东每 1 元投入一年能赚多少，衡量长期回报的核心指标。',
        '总资产收益率': '净利润/平均总资产，衡量全部资产的赚钱效率，剔除杠杆影响。',
        '营收同比': '营业收入较上年同期的增速，判断成长快慢；持续两位数增长通常代表扩张期。',
        '净利同比': '净利润较上年同期的增速，与营收同比对比可看出规模是否带来利润。',
        '资产负债率': '总负债/总资产，40%-60% 较常见；高于 70% 偿债压力偏大（金融类除外）。',
        '流动比率': '流动资产/流动负债，衡量短期偿债能力，2 左右通常较健康。',
        '总资产周转率': '营业收入/平均总资产，同样的资产做了多少生意，越高运营效率越高。',
        '权益乘数': '总资产/股东权益，财务杠杆的度量，越大杠杆越高、ROE 被放大但风险也放大。',
        '经营现金流净额': '经营活动实际收付的现金净额，用来验证利润的“含金量”。',
        '自由现金流': '经营现金流净额-资本开支，企业还完投资后可自由支配的现金。',
        '净现比': '经营现金流/净利润，接近或大于 1 说明利润有真金白银支撑。',
        '收现比': '销售商品收到的现金/营业收入，大于 1 说明回款良好、收入质量高。',
        '存货周转天数': '存货变现平均需要的天数，越短存货管理与销售能力越好。',
        '应收周转天数': '收回应收账款平均需要的天数，越短回款越快，越长越可能积压坏账。',
        '三费占比': '（销售+管理+财务费用）/营业收入，衡量费用管控能力。'
      };
      return { term: row.label, meaning: map[row.label] || '' };
    }),
    fundStage: [
      { term: '阶段收益', meaning: '各时间区间内单位净值的变化率（含分红再投资的口径以累计净值为准），衡量短中期业绩。' },
      { term: '近1月/3月/6月', meaning: '近 30/90/180 个自然日的净值增长率，观察短期表现与市场风格适配度。' },
      { term: '近1年/2年/3年', meaning: '中长区间净值增长率，时间越长越能过滤运气成分；3 年为空通常是基金历史不足或数据未覆盖。' }
    ],
    fundNav: [
      { term: '区间收益', meaning: '图表当前区间首尾累计净值的变化率，跟随区间切换按钮联动。' },
      { term: '年化收益', meaning: '把区间总收益折算成一年的复合收益率，便于跨区间、跨基金比较。' },
      { term: '年化波动', meaning: '日收益率标准差 × √250，数值越大净值起伏越大；偏股基金常见 15%-25%。' },
      { term: '最大回撤', meaning: '历史净值从高点跌到低点的最大幅度，衡量“最痛时刻”，风险承受力的直接参照。' },
      { term: '夏普比率', meaning: '（年化收益-无风险利率）/ 年化波动，每承担 1 份波动换来多少超额回报，>1 通常不错。' },
      { term: '卡玛比率', meaning: '年化收益 / 最大回撤，每承受 1 份回撤换来多少收益，回撤敏感型投资者更应关注。' },
      { term: '持仓集中度', meaning: '前十大重仓股占净值比例，越高越“押注”风格越锐利、分散度越低。' },
      { term: '综合评分', meaning: '对收益、风险、回撤、集中度的规则化评分（0-100），非投资建议。' }
    ]
  };

  // 风险标识统一说明：强调「当前状态提示」而非「近期退市预测」，避免误读引发恐慌
  var RISK_EXPLAIN_HTML =
    '<div class="risk-explain__lead">' +
      '<strong>这是风险提示，不是退市预测。</strong>该标识表示公司当前被交易所实施了风险警示，' +
      '并不等于近期一定会退市；不少 ST 公司经整改后可以撤销警示。' +
    '</div>' +
    '<details class="glossary risk-explain__more">' +
      '<summary>这个标识到底代表什么？点击展开说明</summary>' +
      '<dl>' +
        '<div class="glossary__row"><dt>ST（其他风险警示）</dt><dd>公司经营或内控出现需要提醒投资者的情形，已被交易所标记；整改达标后可申请撤销，退市风险相对低。</dd></div>' +
        '<div class="glossary__row"><dt>*ST（退市风险警示）</dt><dd>触及退市风险相关的财务或规范指标，风险高于普通 ST。若下一年度仍未达标，才可能被终止上市，并非「马上退市」。</dd></div>' +
        '<div class="glossary__row"><dt>退市整理期</dt><dd>名称带「退」字，已被决定终止上市，处于最后交易阶段，流动性差、风险最高，普通账户通常无法买入。</dd></div>' +
        '<div class="glossary__row"><dt>平台如何判定</dt><dd>仅按股票名称、证券类型中的 ST / *ST /「退市」字样做规则识别，不读财报、不计算退市概率，因此只作风险提示，不代表退市时间判断。</dd></div>' +
      '</dl>' +
      '<p class="risk-explain__foot">具体状态以交易所与公司公告为准，本说明不构成投资建议。</p>' +
    '</details>';

  function mountRiskExplain() {
    ['subjectRiskExplain', 'eligRiskExplain', 'universeRiskExplain'].forEach(function (id) {
      var el = $(id);
      if (el && !el.dataset.riskMounted) {
        el.innerHTML = RISK_EXPLAIN_HTML;
        el.dataset.riskMounted = '1';
      }
    });
  }

  // 指标卡悬浮提示：label 命中即自动加 title
  var METRIC_HINTS = {};
  Object.keys(GLOSSARY).forEach(function (group) {
    GLOSSARY[group].forEach(function (entry) {
      if (!(entry.term in METRIC_HINTS) && entry.meaning) {
        METRIC_HINTS[entry.term] = entry.meaning;
      }
    });
  });
  // 常用的卡片标题别名
  var METRIC_ALIAS = {
    '市盈率 TTM': '市盈率 TTM', '市净率': '市净率', '总市值': '总市值', '成交额': '成交额',
    '净现比': '净现比', 'ROE': 'ROE', '毛利率': '毛利率', '资产负债率': '资产负债率',
    '每股收益': '每股收益（EPS）', '每股净资产': '每股净资产（BPS）', '综合评分': '综合评分',
    '经营现金流': '经营现金流', '换手率': '换手率', '涨跌幅': '涨跌幅', '最新价': '最新价',
    '年化收益': '年化收益', '年化波动': '年化波动', '夏普比率': '夏普比率',
    '持仓集中度': '持仓集中度', '区间收益': '区间收益'
  };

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

  // 二进制下载：请求接口拿到 blob 后触发浏览器保存（带中文文件名）
  function downloadBlob(url, options, filename) {
    return fetch(url, options).then(function (resp) {
      if (!resp.ok) {
        return resp.json().catch(function () { return {}; }).then(function (body) {
          throw new Error(body.detail || ('下载失败：' + resp.status));
        });
      }
      return resp.blob().then(function (blob) {
        var objectUrl = URL.createObjectURL(blob);
        var a = document.createElement('a');
        a.href = objectUrl;
        a.download = filename || 'download';
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        setTimeout(function () { URL.revokeObjectURL(objectUrl); }, 2000);
      });
    });
  }

  // ---------------------------------------------------------------- 初始化

  function init() {
    mountRiskExplain();
    bindEvents();
    api('/api/meta').then(function (meta) {
      state.meta = meta;
      renderSourcePill();
      renderQuickChips();
      renderModuleGuide();
      renderWatchStatusOptions();
      renderAskModeHint();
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
    var view = params.get('view') || '';
    var code = (params.get('code') || params.get('q') || '').trim();
    if (!code) {
      // 任何存在的视图都允许直接通过 ?view=xxx 打开，不再局限于榜单视图
      if (view && document.getElementById('view-' + view)) showView(view);
      return;
    }
    var asset = params.get('asset') === 'fund' ? 'fund' : 'stock';
    // 买入评估视图：直接执行评估，不必先跑一遍完整研判
    if (view === 'verdict') {
      state.verdictAsset = asset;
      markActive('verdictAssetTabs', 'data-asset', asset);
      $('verdictInput').value = code;
      showView('verdict');
      runVerdict(code, asset);
      return;
    }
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
    // 点击抬头风险徽章：展开下方说明，避免只看到警示字样产生误解
    $('subjectRisk').addEventListener('click', function () {
      var details = $('subjectRiskExplain').querySelector('details');
      if (!details) return;
      details.open = true;
      $('subjectRiskExplain').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    });

    // 智能问答：提问按钮、示例中问题（回车提交，Shift+Enter 换行）
    $('btnAsk').addEventListener('click', function () { runAsk(); });
    $('askInput').addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); runAsk(); }
    });
    $('askExamples').addEventListener('click', function (e) {
      var chip = e.target.closest('[data-question]');
      if (!chip) return;
      $('askInput').value = chip.getAttribute('data-question');
      runAsk();
    });

    // 侧边导航：普通视图
    document.querySelectorAll('[data-view]').forEach(function (node) {
      node.addEventListener('click', function () {
        navigate(node.getAttribute('data-view'));
      });
    });
    // 分组标题：点击进入该模块的默认视图；右侧箭头只负责展开/收起
    document.querySelectorAll('[data-toggle]').forEach(function (node) {
      node.addEventListener('click', function (event) {
        if (event.target.closest('[data-collapse]')) return;
        var group = node.closest('.nav__group');
        if (group) group.classList.add('nav__group--open');
        var tab = node.getAttribute('data-asset-tab');
        if (tab) setAssetType(tab);
        var target = node.getAttribute('data-open');
        if (target) {
          navigate(target);
          // 尚未分析过该类型时，直接把焦点交给搜索框
          var need = target.indexOf('fund-') === 0 ? 'fund' : 'stock';
          if (target === 'stock-overview' || target === 'fund-overview') {
            if (!state.data || state.data.asset_type !== need) {
              setTimeout(function () { $('searchInput').focus(); }, 80);
            }
          }
        }
      });
    });
    document.querySelectorAll('[data-collapse]').forEach(function (node) {
      node.addEventListener('click', function (event) {
        event.stopPropagation();
        var group = node.closest('.nav__group');
        if (group) group.classList.toggle('nav__group--open');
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
    $('btnPlaceholderSearch').addEventListener('click', function () {
      navigate('search');
      setTimeout(function () { $('searchInput').focus(); }, 80);
    });

    // 一键清空任务历史
    $('btnClearJobs').addEventListener('click', function () {
      if (!window.confirm('确定清空全部分析任务记录吗？此操作不可恢复。')) return;
      api('/api/jobs', { method: 'DELETE' }).then(function (data) {
        state.jobPage = 1;
        loadJobs(1);
        toast('已清空 ' + (data.deleted || 0) + ' 条任务记录');
      }).catch(function (err) { toast(err.message, true); });
    });

    // 任务历史分页：首页 / 上一页 / 下一页 / 尾页 / 指定页
    $('jobPager').addEventListener('click', function (event) {
      var btn = event.target.closest('[data-job-page]');
      if (btn && !btn.disabled) {
        loadJobs(parseInt(btn.getAttribute('data-job-page'), 10));
        return;
      }
      if (event.target.closest('#jobPageGo')) {
        var value = parseInt($('jobPageInput').value, 10);
        if (!value || value < 1 || value > state.jobPages) {
          toast('请输入 1 到 ' + state.jobPages + ' 之间的页码', true);
          return;
        }
        loadJobs(value);
      }
    });
    $('jobPager').addEventListener('keydown', function (event) {
      if (event.key === 'Enter' && event.target.id === 'jobPageInput') {
        event.preventDefault();
        $('jobPageGo').click();
      }
    });

    // 榜单：股票 / 基金切换
    ['potential', 'classic'].forEach(function (group) {
      $(group + 'Tabs').addEventListener('click', function (event) {
        var btn = event.target.closest('[data-kind]');
        if (!btn) return;
        state[group + 'Kind'] = btn.getAttribute('data-kind');
        markActive(group + 'Tabs', 'data-kind', state[group + 'Kind']);
        renderPickList(group);
      });
    });

    // 政策雷达筛选
    $('policyTabs').addEventListener('click', function (event) {
      var btn = event.target.closest('[data-filter]');
      if (!btn) return;
      state.policyFilter = btn.getAttribute('data-filter');
      markActive('policyTabs', 'data-filter', state.policyFilter);
      renderPolicies();
    });

    // 买入评估
    $('verdictAssetTabs').addEventListener('click', function (event) {
      var btn = event.target.closest('[data-asset]');
      if (!btn) return;
      state.verdictAsset = btn.getAttribute('data-asset');
      markActive('verdictAssetTabs', 'data-asset', state.verdictAsset);
    });
    $('btnVerdict').addEventListener('click', function () {
      runVerdict($('verdictInput').value.trim(), state.verdictAsset || 'stock');
    });
    $('verdictInput').addEventListener('keydown', function (event) {
      if (event.key === 'Enter') runVerdict($('verdictInput').value.trim(), state.verdictAsset || 'stock');
    });

    // 榜单 / 政策 / 评估结果里的跳转按钮（事件委托）
    document.addEventListener('click', function (event) {
      var refreshBtn = event.target.closest('[data-refresh]');
      if (refreshBtn) {
        var rcode = (state.data && state.data.code) || $('searchInput').value.trim();
        var rasset = (state.data && state.data.asset_type) || state.assetType || 'stock';
        if (rcode) analyze(rcode, rasset, true);
        return;
      }
      var analyzeBtn = event.target.closest('[data-analyze]');
      if (analyzeBtn) {
        var code = analyzeBtn.getAttribute('data-analyze');
        var asset = analyzeBtn.getAttribute('data-asset') || 'stock';
        setAssetType(asset);
        $('searchInput').value = code;
        analyze(code, asset, false);
        return;
      }
      var verdictBtn = event.target.closest('[data-verdict]');
      if (verdictBtn) {
        var vcode = verdictBtn.getAttribute('data-verdict');
        var vasset = verdictBtn.getAttribute('data-asset') || 'stock';
        state.verdictAsset = vasset;
        markActive('verdictAssetTabs', 'data-asset', vasset);
        $('verdictInput').value = vcode;
        showView('verdict');
        runVerdict(vcode, vasset);
      }
    });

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
    $('btnExportStatements').addEventListener('click', exportStatementsExcel);
    $('btnExportRatios').addEventListener('click', exportRatiosExcel);
    $('reportTabs').addEventListener('click', function (event) {
      var tab = event.target.closest('[data-category]');
      if (!tab) return;
      state.reportCategory = tab.getAttribute('data-category');
      renderReports();
    });
    // 公告勾选 / 批量下载
    $('reportList').addEventListener('change', function (event) {
      var box = event.target.closest('.report-check');
      if (!box) return;
      var art = box.getAttribute('data-art');
      if (box.checked) state.reportSelected[art] = true;
      else delete state.reportSelected[art];
      updateDownloadButtons();
    });
    $('btnDownloadSelected').addEventListener('click', function () {
      batchDownload(Object.keys(state.reportSelected).filter(function (k) { return state.reportSelected[k]; }));
    });
    $('btnDownloadAll').addEventListener('click', function () {
      batchDownload(currentReports().map(function (r) { return r.art_code; }).filter(Boolean));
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

    // 账户可购买性查询
    $('btnEligCheck').addEventListener('click', runEligibility);
    $('eligInput').addEventListener('keydown', function (event) {
      if (event.key === 'Enter') runEligibility();
    });

    // 自选同步：保存快照 / 导出 / 导入
    $('btnWatchSnapshot').addEventListener('click', function () {
      api('/api/watchlist/snapshot', { method: 'POST' }).then(function (data) {
        toast('已保存快照（' + data.count + ' 条）到 data/watchlist.json，记得提交到 GitHub');
      }).catch(function (err) { toast(err.message, true); });
    });
    $('btnWatchExport').addEventListener('click', function () {
      api('/api/watchlist/export').then(function (data) {
        var blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
        var url = URL.createObjectURL(blob);
        var a = document.createElement('a');
        a.href = url;
        a.download = 'finhub_watchlist_' + (data.exported_at || '').slice(0, 10) + '.json';
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
        toast('自选 JSON 已导出');
      }).catch(function (err) { toast(err.message, true); });
    });
    $('btnWatchImport').addEventListener('click', function () { $('watchImportFile').click(); });
    $('watchImportFile').addEventListener('change', function (event) {
      var file = event.target.files && event.target.files[0];
      if (!file) return;
      var reader = new FileReader();
      reader.onload = function () {
        var data;
        try { data = JSON.parse(reader.result); }
        catch (e) { toast('JSON 格式错误', true); return; }
        var items = data.items || (Array.isArray(data) ? data : []);
        api('/api/watchlist/import', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ items: items })
        }).then(function (result) {
          toast('已导入 ' + result.imported + ' 条自选');
          refreshWatchlist();
        }).catch(function (err) { toast(err.message, true); });
      };
      reader.readAsText(file);
      event.target.value = '';
    });

    // 全市场样本池
    $('btnUniverseRefresh').addEventListener('click', function () { loadUniverse(true); });
    var univInput = $('universeQuery');
    if (univInput) {
      var univTimer = null;
      univInput.addEventListener('input', function () {
        clearTimeout(univTimer);
        univTimer = setTimeout(function () {
          state.universeQuery = univInput.value.trim();
          state.universePage = 1;
          loadUniverse(false);
        }, 300);
      });
    }
    $('universeMarket').addEventListener('change', function () {
      state.universeMarket = this.value;
      state.universePage = 1;
      loadUniverse(false);
    });
    $('universeTable').addEventListener('click', function (event) {
      var open = event.target.closest('[data-open]');
      if (!open) return;
      setAssetType('stock');
      $('searchInput').value = open.getAttribute('data-open');
      analyze(open.getAttribute('data-open'), 'stock', false);
      showView('stock-overview');
    });
    $('universePager').addEventListener('click', function (event) {
      var btn = event.target.closest('[data-univ-page]');
      if (!btn || btn.disabled) return;
      state.universePage = parseInt(btn.getAttribute('data-univ-page'), 10);
      loadUniverse(false);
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
      ? '输入基金代码、名称或简称，如 110011 / 易方达优质精选'
      : '输入股票代码、名称或简称，如 600519 / 宁德时代 / 宁王';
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
      state.reportSelected = {};
      // 搜索框替换成官方标准全名（用户输入代码或简称后，回显规范名称）
      var canonical = data.canonical_name || data.name;
      if (canonical && canonical !== code) {
        $('searchInput').value = canonical;
      }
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

  // 用户主动导航时同步地址栏，刷新后仍停留在同一模块
  function navigate(name) {
    showView(name);
    try {
      var url = new URL(window.location.href);
      url.searchParams.set('view', name);
      history.replaceState(null, '', url.pathname + url.search);
    } catch (err) { /* 地址栏不可写时不影响导航 */ }
  }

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
    // 分组标题：当前视图属于该分组时高亮，并保持子菜单展开
    document.querySelectorAll('.nav__item[data-toggle]').forEach(function (node) {
      var group = node.closest('.nav__group');
      var views = group ? Array.prototype.map.call(
        group.querySelectorAll('.nav__subitem'),
        function (item) { return item.getAttribute('data-view'); }
      ) : [];
      var active = node.getAttribute('data-open') === name || views.indexOf(name) !== -1;
      node.classList.toggle('is-active', active);
      if (active && group) group.classList.add('nav__group--open');
    });

    if (name === 'watchlist') refreshWatchlist();
    if (name === 'sources') { renderSources(); if (!state.universe) loadUniverse(false); }
    if (name === 'potential' || name === 'classic' || name === 'top') {
      ensurePicks().catch(function () {});
    }
    if (name === 'policy') ensurePolicies().catch(function () {});
    if (name === 'verdict') renderVerdictChips();
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  // ---------------------------------------------------------------- 抬头

  function renderSubject() {
    var data = state.data;
    $('subject').hidden = false;
    $('subjectName').textContent = data.name || data.code;
    $('subjectCode').textContent = (data.asset_type === 'fund' ? '基金' : '股票') + ' · ' + data.code;
    // 风险警示标的：名称含 ST/*ST 时显著标识，提醒退市风险
    var isRisk = data.asset_type === 'stock' && /ST|退/.test((data.name || '').toUpperCase());
    $('subjectRisk').hidden = !isRisk;
    $('subjectRiskExplain').hidden = !isRisk;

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
      renderGlossaryPanel('quoteGlossary', GLOSSARY.quote);
      renderGlossaryPanel('snapshotGlossary', GLOSSARY.snapshot);
      renderGlossaryPanel('scoreGlossary', GLOSSARY.score);
      renderGlossaryPanel('dupontGlossary', GLOSSARY.dupont);
      renderGlossaryPanel('trendGlossary', GLOSSARY.trend);
      renderGlossaryPanel('ratioGlossary', GLOSSARY.ratio);
    } else {
      renderFundProfile();
      renderFundNav();
      renderFundHoldings();
      renderFundNews();
      renderFundConclusion();
      renderGlossaryPanel('fundStageGlossary', GLOSSARY.fundStage);
      renderGlossaryPanel('fundNavGlossary', GLOSSARY.fundNav);
    }
  }

  // ---------------------------------------------------------------- 个股：概览

  function metricCard(label, value, sub, cls) {
    var hint = METRIC_HINTS[label] || METRIC_HINTS[METRIC_ALIAS[label] || ''];
    return '<div class="metric ' + (cls || '') + '"' + (hint ? ' title="' + esc(hint) + '"' : '') + '>' +
      '<div class="metric__label">' + esc(label) + (hint ? ' <span class="metric__q" aria-hidden="true">?</span>' : '') + '</div>' +
      '<div class="metric__value">' + esc(value) + '</div>' +
      (sub ? '<div class="metric__sub">' + esc(sub) + '</div>' : '') + '</div>';
  }

  // 模块底部的指标说明折叠面板：默认收起，点击展开
  function renderGlossaryPanel(id, entries) {
    var el = $(id);
    if (!el) return;
    if (!entries || !entries.length) { el.innerHTML = ''; return; }
    el.innerHTML = '<details class="glossary"><summary>📖 指标说明（' + entries.length +
      ' 项 · 点击展开 / 收起）</summary><dl>' +
      entries.map(function (e) {
        if (!e.meaning) return '';
        return '<div class="glossary__row"><dt>' + esc(e.term) + '</dt><dd>' + esc(e.meaning) + '</dd></div>';
      }).join('') + '</dl></details>';
  }

  // 模块缺失时的空状态：说明原因并提供「重新采集」按钮，避免只显示一个「暂无」
  function moduleEmptyHtml(title, moduleKey) {
    var notes = (state.data && state.data.notes) || [];
    var reason = notes.filter(function (n) {
      return n.indexOf(moduleKey) >= 0 || n.indexOf('行情') >= 0 || n.indexOf('K线') >= 0;
    })[0];
    return '<div class="empty"><strong>' + esc(title) + '</strong>' +
      (reason ? '<p class="hint">' + esc(reason) + '</p>' : '') +
      '<p class="hint">上游行情接口可能暂时不可用，可稍后重试。</p>' +
      '<button class="btn btn--outline btn--sm" data-refresh="1">重新采集</button></div>';
  }

  function renderQuote() {
    var q = state.data.bundle.quote;
    if (!q) { $('quoteMetrics').innerHTML = moduleEmptyHtml('暂无行情', 'quote'); return; }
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
    if (!points.length) {
      $('klineChart').innerHTML = moduleEmptyHtml('暂无行情数据', 'kline');
      return;
    }
    var slice = points.slice(-state.klineRange);
    Charts.candle($('klineChart'), { points: slice });
  }

  function renderSnapshot() {
    var a = state.data.analysis;
    var latest = a.latest || {};
    if (!latest || latest.revenue == null) {
      $('snapshotMetrics').innerHTML = moduleEmptyHtml('暂无关键财务快照', 'indicators');
      return;
    }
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

  function exportStatementsExcel() {
    if (!state.data || state.data.asset_type !== 'stock') {
      toast('请先分析一只股票，再导出三大报表', true);
      return;
    }
    var code = state.data.code || '';
    var name = state.data.canonical_name || state.data.name || '';
    var filename = (name ? name + '_' : '') + code + '_三大报表.xlsx';
    var url = '/api/statements/export?code=' + encodeURIComponent(code) +
      '&asset_type=stock&period=' + encodeURIComponent(state.periodMode);
    var button = $('btnExportStatements');
    var original = button.textContent;
    button.disabled = true;
    button.textContent = '正在生成...';
    downloadBlob(url, {}, filename).then(function () {
      toast('三大报表 Excel 已下载');
    }).catch(function (err) {
      toast('导出失败：' + err.message, true);
    }).then(function () {
      button.textContent = original;
      button.disabled = false;
    });
  }

  function renderStatements() {
    var bundle = state.data.bundle;
    var hasAny = ['balance', 'income', 'cashflow'].some(function (key) {
      return (bundle[key] || []).length > 0;
    });
    $('btnExportStatements').disabled = !hasAny;
    var allRows = bundle[state.statement] || [];
    var rows = allRows;
    if (state.periodMode === 'annual') {
      var annual = allRows.filter(function (r) { return r.is_annual; });
      // 新股 / 次新股可能尚无年报，回退展示全部期，并给出提示
      if (annual.length) rows = annual;
    }
    var limit = state.periodMode === 'all' ? 12 : 8;
    rows = rows.slice(0, limit);
    $('statementTitle').textContent = STATEMENT_TITLES[state.statement];
    var annualFallback = state.periodMode === 'annual' &&
      allRows.length > 0 && rows.length > 0 && !rows[0].is_annual;
    $('statementCount').textContent = rows.length + ' 期' + (annualFallback ? '（暂无年报，显示全部）' : '');

    if (!rows.length) {
      $('statementTable').innerHTML = '<div class="empty"><strong>暂无报表数据</strong>该模块在上游未返回内容。</div>';
      return;
    }

    var labels = (state.meta && state.meta.statement_labels) || {};
    // 用所有期的科目并集决定表格行，避免某期新增科目在旧期数据里被忽略；
    // 按 meta 里的科目顺序排列，保证切换「仅年报/全部报告期」时列顺序稳定一致。
    var present = {};
    rows.forEach(function (r) {
      Object.keys(r.items || {}).forEach(function (k) { present[k] = true; });
    });
    var ordered = Object.keys(labels).filter(function (k) { return present[k]; });
    Object.keys(present).forEach(function (k) {
      if (ordered.indexOf(k) === -1) ordered.push(k);
    });
    // 过滤掉所有期都为空的科目（如上游恒为 null 的字段），避免出现整行「—」
    var keys = ordered.filter(function (k) {
      return rows.some(function (r) { return num(r.items[k]) != null; });
    });

    var head = '<thead><tr><th>科目</th>' + rows.map(function (r) {
      return '<th>' + esc(r.period_label || r.report_date) + '</th>';
    }).join('') + '</tr></thead>';

    var body = keys.map(function (key) {
      var cells = rows.map(function (r) {
        var value = r.items[key];
        var isRatio = /RATIO$/.test(key) || /%/.test(labels[key] || '');
        var text = isRatio ? fmtNum(value) : fmtMoney(value);
        return '<td>' + (num(value) == null ? '<span class="cell-empty">—</span>' : esc(text)) + '</td>';
      }).join('');
      return '<tr><td class="is-key">' + esc(labels[key] || key) + '</td>' + cells + '</tr>';
    }).join('');

    $('statementTable').innerHTML = '<table class="table">' + head + '<tbody>' + body + '</tbody></table>';
  }

  // ---------------------------------------------------------------- 个股：财务分析

  function renderAnalysis() {
    var a = state.data.analysis;
    var dims = a.scores.dimensions || {};
    var scoreHints = {};
    GLOSSARY.score.forEach(function (e) { scoreHints[e.term] = e.meaning; });
    var items = Object.keys(dims).map(function (key) {
      return { label: dims[key].label, value: dims[key].score };
    });
    Charts.radar($('radarChart'), { items: items });

    var list = Object.keys(dims).map(function (key) {
      var d = dims[key];
      var score = d.score == null ? 0 : d.score;
      var hint = scoreHints[d.label] || '';
      return '<div class="score-row"><div class="score-row__head"><span' + (hint ? ' title="' + esc(hint) + '" class="is-hinted"' : '') + '>' + esc(d.label) + '</span>' +
        '<b>' + (d.score == null ? '—' : d.score.toFixed(1)) + '</b></div>' +
        '<div class="score-bar"><i style="width:' + score + '%"></i></div></div>';
    }).join('');
    var total = a.scores.total;
    var totalHint = scoreHints['综合评分'] || '';
    $('scoreList').innerHTML =
      '<div class="total-score"><span class="total-score__num"' + (totalHint ? ' title="' + esc(totalHint) + '"' : '') + '>' + (total == null ? '—' : total.toFixed(1)) + '</span>' +
      '<span class="total-score__rating"' + (totalHint ? ' title="' + esc(totalHint) + '"' : '') + '>' + esc(a.scores.rating + ' · ' + a.scores.rating_label) + '</span></div>' + list;

    var d = a.dupont;
    var dupontHints = {};
    GLOSSARY.dupont.forEach(function (e) { dupontHints[e.term] = e.meaning; });
    function dupontNode(value, label) {
      var hint = dupontHints[label] || '';
      return '<div class="dupont__node"' + (hint ? ' title="' + esc(hint) + '"' : '') + '><b>' + value + '</b><small>' + esc(label) + '</small></div>';
    }
    $('dupontBox').innerHTML =
      '<div class="dupont">' +
      dupontNode(fmtPct(d.net_margin), '销售净利率') +
      '<span class="dupont__op">×</span>' +
      dupontNode(fmtNum(d.asset_turnover), '总资产周转率') +
      '<span class="dupont__op">×</span>' +
      dupontNode(fmtNum(d.equity_multiplier), '权益乘数') +
      '<span class="dupont__op">=</span>' +
      dupontNode(fmtPct(d.implied_roe), '推算 ROE') +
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

  function exportRatiosExcel() {
    if (!state.data || state.data.asset_type !== 'stock') {
      toast('请先分析一只股票，再导出比率明细', true);
      return;
    }
    var code = state.data.code || '';
    var name = state.data.canonical_name || state.data.name || '';
    var filename = (name ? name + '_' : '') + code + '_财务比率明细.xlsx';
    var url = '/api/analysis/export?code=' + encodeURIComponent(code) + '&asset_type=stock';
    var button = $('btnExportRatios');
    var original = button.textContent;
    button.disabled = true;
    button.textContent = '正在生成...';
    downloadBlob(url, {}, filename).then(function () {
      toast('财务比率明细 Excel 已下载');
    }).catch(function (err) {
      toast('导出失败：' + err.message, true);
    }).then(function () {
      button.textContent = original;
      button.disabled = !(state.data && (state.data.analysis || {}).series || []).length;
    });
  }

  function renderRatioTable() {
    var series = (state.data.analysis.series || []).slice(0, 8);
    var hints = {};
    GLOSSARY.ratio.forEach(function (e) { hints[e.term] = e.meaning; });
    $('btnExportRatios').disabled = !series.length;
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
      var hint = hints[row.label] || '';
      return '<tr><td class="is-key"' + (hint ? ' title="' + esc(hint) + '"' : '') + '>' + esc(row.label) + '</td>' + cells + '</tr>';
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
      var canDownload = !!r.art_code;
      var checked = !!state.reportSelected[r.art_code] ? ' checked' : '';
      var box = canDownload
        ? '<input type="checkbox" class="report-check" data-art="' + esc(r.art_code) + '"' + checked + ' aria-label="选择下载" />'
        : '';
      var actions = '<div class="item__actions">';
      if (canDownload) {
        actions += '<a class="btn btn--outline btn--sm" href="/api/report/download?art_code=' +
          encodeURIComponent(r.art_code) + '&name=' + encodeURIComponent(r.title) +
          '" download title="下载 PDF">下载 PDF</a>';
      }
      if (link) {
        actions += '<a class="btn btn--outline btn--sm" href="' + esc(link) +
          '" target="_blank" rel="noopener">' + (r.pdf_url ? '打开' : '查看') + '</a>';
      }
      actions += '</div>';
      return '<div class="item item--selectable"><div class="item__body">' + box +
        '<div style="min-width:0"><div class="item__meta"><span class="tag-category' + (r.is_annual ? ' is-annual' : '') + '">' + esc(r.category) + '</span>' +
        '<span>' + esc(r.date) + '</span></div>' +
        '<h3 class="item__title">' + (link ? '<a href="' + esc(link) + '" target="_blank" rel="noopener">' + esc(r.title) + '</a>' : esc(r.title)) + '</h3>' +
        '</div></div>' + actions + '</div>';
    }).join('');
    updateDownloadButtons();
  }

  function currentReports() {
    if (!state.data) return [];
    var reports = state.data.bundle.reports || [];
    return state.reportCategory === '全部'
      ? reports
      : reports.filter(function (r) { return r.category === state.reportCategory; });
  }

  function updateDownloadButtons() {
    var selected = Object.keys(state.reportSelected).filter(function (k) { return state.reportSelected[k]; });
    var btnSelected = $('btnDownloadSelected');
    if (btnSelected) {
      btnSelected.disabled = selected.length === 0;
      btnSelected.textContent = '下载选中 (' + selected.length + ')';
    }
    var btnAll = $('btnDownloadAll');
    if (btnAll) {
      var count = currentReports().filter(function (r) { return !!r.art_code; }).length;
      btnAll.disabled = count === 0;
      btnAll.textContent = '下载当前列表 (' + count + ')';
    }
  }

  function batchDownload(codes) {
    var reports = currentReports().filter(function (r) { return codes.indexOf(r.art_code) !== -1; });
    if (!reports.length) { toast('没有可下载的公告', true); return; }
    if (reports.length > 60) { toast('一次最多下载 60 份，请缩小筛选范围', true); return; }
    var btn = $('btnDownloadSelected');
    var original = btn ? btn.textContent : '';
    if (btn) { btn.disabled = true; btn.textContent = '打包中…'; }
    toast('正在打包 ' + reports.length + ' 份 PDF…');
    downloadBlob(
      '/api/report/download/batch',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          items: reports.map(function (r) {
            return { art_code: r.art_code, name: r.title || r.date || r.art_code };
          })
        })
      },
      'finhub_reports_' + reports.length + '.zip'
    ).then(function () {
      toast('已下载 ' + reports.length + ' 份 PDF');
    }).catch(function (err) {
      toast(err.message, true);
    }).finally(function () {
      if (btn) { btn.textContent = original; }
      updateDownloadButtons();
    });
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

  // ---------------------------------------------------------------- 账户可购买性

  // ---------------------------------------------------------------- 全市场样本池

  function loadUniverse(force) {
    var qs = '?limit=20&page=' + state.universePage;
    if (state.universeQuery) qs += '&q=' + encodeURIComponent(state.universeQuery);
    if (state.universeMarket) qs += '&market=' + encodeURIComponent(state.universeMarket);
    if (force) qs += '&refresh=true';
    $('universeCount').textContent = '加载中…';
    api('/api/universe' + qs).then(function (data) {
      state.universe = data;
      renderUniverse();
    }).catch(function (err) {
      $('universeCount').textContent = '加载失败';
      $('universeTable').innerHTML = '<div class="empty">' + esc(err.message) + '</div>';
    });
  }

  function renderUniverse() {
    var d = state.universe;
    if (!d) return;
    var bm = d.by_market || {};
    $('universeCount').textContent = '样本 ' + (d.total || 0) + ' 只';
    $('universeMeta').innerHTML =
      '来源：' + esc(d.source || '—') +
      ' · 沪 ' + (bm.SH || 0) + ' / 深 ' + (bm.SZ || 0) + ' / 北 ' + (bm.BJ || 0) +
      (d.risk_count ? ' · 风险警示标的 ' + d.risk_count + ' 只（规则识别，非退市判断）' : '') +
      ' · 已剔除退市标的';

    var items = d.items || [];
    if (!items.length) {
      $('universeTable').innerHTML = '<div class="empty">没有匹配的标的，换个关键词试试。</div>';
      return;
    }
    var head = '<thead><tr><th>代码</th><th>名称</th><th>市场</th><th>板块</th><th>风险</th><th>操作</th></tr></thead>';
    var body = items.map(function (x) {
      var risk = x.risk === 'high';
      var riskCell = risk
        ? '<span class="risk-badge" title="' + esc(x.risk_note || '当前被实施风险警示，详见页面说明') + '">⚠ 风险警示</span>'
        : '<span class="risk-normal">正常</span>';
      var rowCls = risk ? ' class="row-risk"' : '';
      return '<tr' + rowCls + '>' +
        '<td>' + esc(x.code) + '</td>' +
        '<td><strong>' + esc(x.name) + '</strong></td>' +
        '<td>' + esc(x.market) + '</td>' +
        '<td>' + esc(x.security_type || '—') + '</td>' +
        '<td>' + riskCell + '</td>' +
        '<td><button class="btn btn--outline btn--sm" data-open="' + esc(x.code) + '">分析</button></td>' +
        '</tr>';
    }).join('');
    $('universeTable').innerHTML = '<table class="table">' + head + '<tbody>' + body + '</tbody></table>';

    // 分页控件
    var cur = d.page || 1;
    var pages = d.pages || 1;
    $('universePager').innerHTML =
      '<span class="pager__info">第 ' + cur + ' / ' + pages + ' 页，共 ' + (d.filtered || 0) + ' 条</span>' +
      '<button class="pager__btn" data-univ-page="1"' + (cur === 1 ? ' disabled' : '') + '>首页</button>' +
      '<button class="pager__btn" data-univ-page="' + Math.max(1, cur - 1) + '"' + (cur === 1 ? ' disabled' : '') + '>上一页</button>' +
      '<button class="pager__btn" data-univ-page="' + Math.min(pages, cur + 1) + '"' + (cur === pages ? ' disabled' : '') + '>下一页</button>' +
      '<button class="pager__btn" data-univ-page="' + pages + '"' + (cur === pages ? ' disabled' : '') + '>尾页</button>';
  }

  function runEligibility() {
    var input = ($('eligInput').value || '').trim();
    if (!input) { toast('请输入股票代码或名称', true); return; }
    var box = $('eligResult');
    box.innerHTML = '<div class="card"><div class="skeleton"></div><p class="hint">正在判断…</p></div>';
    // 代码或名称统一交给后端解析（后端对名称做检索、对代码直接判断）
    api('/api/eligibility?code=' + encodeURIComponent(input)).then(function (d) {
      renderEligibility(d);
    }).catch(function (err) {
      box.innerHTML = '<div class="card"><div class="empty"><strong>查询失败</strong>' + esc(err.message) + '</div></div>';
    });
  }

  function renderEligibility(d) {
    var ok = d.can_buy;
    var verdictClass = ok ? 'elig-ok' : 'elig-cond';
    var html = '<div class="card elig-card ' + verdictClass + '">' +
      '<div class="elig-head">' +
      '<div><div class="elig-verdict">' + (ok ? '✓ ' : '⚠ ') + esc(d.verdict) + '</div>' +
      '<h2 class="elig-title">' + esc(d.name || d.code) + ' <span class="subject__code">' + esc(d.code) + '</span></h2>' +
      '<div class="elig-tags"><span class="tag-category">' + esc(d.board) + '</span><span class="tag-source">' + esc(d.exchange) + '</span>' +
      (d.risk_flags || []).map(function (f) { return '<span class="tag-source is-demo">' + esc(f) + '</span>'; }).join('') +
      '</div></div></div>' +
      '<p class="elig-summary">' + esc(d.summary) + '</p>';

    if (d.conditions && d.conditions.length) {
      html += '<div class="elig-section"><h3>买入条件 / 权限要求</h3><ul>' +
        d.conditions.map(function (c) { return '<li>' + esc(c) + '</li>'; }).join('') + '</ul></div>';
    }
    if (d.cautions && d.cautions.length) {
      html += '<div class="elig-section elig-caution"><h3>风险提示</h3><ul>' +
        d.cautions.map(function (c) { return '<li>' + esc(c) + '</li>'; }).join('') + '</ul>' +
        '<p class="hint">风险警示为交易所对当前状态的标记，不等于近期退市。' +
        '<button type="button" class="link-btn" data-risk-detail>什么是风险警示？</button></p></div>';
    }
    html += '<p class="hint">' + esc(d.disclaimer) + '</p></div>';
    $('eligResult').innerHTML = html;
    var detailBtn = $('eligResult').querySelector('[data-risk-detail]');
    if (detailBtn) detailBtn.addEventListener('click', function () {
      var details = $('eligRiskExplain').querySelector('details');
      if (details) details.open = true;
      $('eligRiskExplain').scrollIntoView({ behavior: 'smooth', block: 'center' });
    });
  }


  // ================================================================ 智能问答

  function renderAskModeHint() {
    var meta = state.meta || {};
    var llm = meta.llm || {};
    $('askModeHint').innerHTML = llm.configured
      ? '回答引擎：<strong>大模型 ' + esc(llm.model || '') + '</strong> · 基于实时采集材料给出结论与因果推断说明，推断均标注依据、不编造数据。'
      : '回答引擎：<strong>规则摘要</strong>（未配置大模型）· 汇总实时采集材料，仅列线索、不做因果推断。'
        + ' 如需带因果推断的解读，可在本地 .env 配置 <code>LLM_API_KEY</code>（默认智谱 GLM 免费版，不入库）。';
  }

  function runAsk() {
    var question = ($('askInput').value || '').trim();
    if (question.length < 2) { toast('请输入至少 2 个字的问题'); return; }
    $('btnAsk').disabled = true;
    $('btnAsk').textContent = '搜集中…';
    $('askResult').innerHTML =
      '<div class="card"><div class="skeleton"></div>' +
      '<p class="hint">正在实时搜集财经资讯、研报与政策，请稍候…</p></div>';
    api('/api/ask', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question: question })
    }).then(function (d) {
      renderAskResult(d);
      $('btnAsk').disabled = false;
      $('btnAsk').textContent = '提问';
    }).catch(function (err) {
      $('askResult').innerHTML = '<div class="empty"><strong>问答失败</strong>' + esc(err.message) + '</div>';
      $('btnAsk').disabled = false;
      $('btnAsk').textContent = '提问';
    });
  }

  function renderAskResult(d) {
    var kindLabel = d.kind === 'topic' ? ('主题 · ' + (d.topic || ''))
      : (d.kind === 'fund' ? '基金' : '股票') + ' · ' + (d.name || d.code);
    var modeLabel = d.mode === 'llm' ? ('大模型 ' + (d.model || '')) : '规则评估';
    var adv = d.advice || {};
    var isTopic = adv.scope === 'topic';
    var reasoning = d.reasoning || [];

    var html =
      '<div class="card ask-card">' +
      '<div class="ask-head">' +
      '<h2 class="ask-question">' + esc(d.question) + '</h2>' +
      '<div class="ask-tags"><span class="tag-category">' + esc(kindLabel) + '</span>' +
      '<span class="tag-source">' + esc(modeLabel) + '</span>' +
      '<span class="tag-source">' + esc(d.collected_at || '') + '</span></div>' +
      '</div>';

    // ===== 投资建议（核心结论）=====
    if (adv.level) {
      html += '<div class="ask-advice">' +
        '<div class="ask-advice__head">' +
        '<div class="verdict-level ' + esc(adv.level_class || '') + '">' + esc(adv.level) +
          '<small>' + (adv.score != null ? '综合分 ' + fmtNum(adv.score, 1) : '板块级') + '</small></div>' +
        '<div class="ask-advice__main">' +
        '<div class="ask-section-label">投资建议' + (isTopic ? '（板块级）' : '') + '</div>' +
        '<p class="ask-advice__action">' + esc(adv.action || '') + '</p>' +
        '</div></div>' +
        '<p class="ask-advice__summary">' + esc(adv.summary || '') + '</p>';
      if (adv.weights && adv.weights.length) {
        html += '<div class="scorebars">' + adv.weights.map(function (w) {
          var sc = w.score == null ? 50 : w.score;
          return '<div class="scorebar"><span>' + esc(w.name) + '</span>' +
            '<i style="width:' + Math.max(2, Math.min(100, sc)) + '%"></i><b>' + fmtNum(sc, 1) + '</b></div>';
        }).join('') + '</div>';
      }
      html += reasonList('支撑理由', adv.supports, 'is-good') +
        reasonList('风险与注意事项', adv.cautions, 'is-risk');
      if (adv.entry) {
        html += '<div class="ask-advice__entry"><strong>操作参考</strong><p>' + esc(adv.entry) + '</p></div>';
      }
      if (d.conclusion && d.mode === 'llm') {
        var llmNote = (d.conclusion || '').split('\n').slice(1).join('\n').trim();
        if (llmNote) html += '<p class="ask-caveats">模型点评：' + esc(llmNote).replace(/\n/g, '<br>') + '</p>';
      }
      html += '</div>';
    } else {
      // 兜底：无 advice 时按旧结论展示
      html += '<div class="ask-section-label">结论</div>' +
        '<div class="ask-answer">' + esc(d.conclusion || d.answer || '').replace(/\n/g, '<br>') + '</div>';
    }

    // ===== 因果链 / 依据 =====
    if (reasoning.length) {
      var confLabel = d.confidence ? (' · 信息充分度 ' + esc(d.confidence)) : '';
      html += '<div class="ask-reasoning">' +
        '<h3 class="ask-reasoning__title">驱动 → 传导 → 结果（因果链）' + confLabel + '</h3>' +
        '<ol class="ask-reasoning__list">' +
        reasoning.map(function (r) { return '<li>' + esc(r).replace(/\n/g, '<br>') + '</li>'; }).join('') +
        '</ol></div>';
    }

    if (d.caveats) html += '<p class="ask-caveats">' + esc(d.caveats).replace(/\n/g, '<br>') + '</p>';
    if (d.error) html += '<p class="hint">' + esc(d.error) + '</p>';

    // ===== 依据材料（折叠、默认展开）=====
    html += '<details class="glossary ask-evidence" open><summary>采集到的依据材料（' +
      ((d.evidence && d.evidence.news || []).length) + ' 条资讯 / ' +
      ((d.evidence && d.evidence.reports || []).length) + ' 篇研报 / ' +
      ((d.evidence && d.evidence.policies || []).length) + ' 条政策）</summary>' +
      '<div class="ask-evidence-body">';
    var ev = d.evidence || {};
    if ((ev.news || []).length) {
      html += '<h4>财经资讯</h4><ul class="ask-evidence-list">' +
        ev.news.map(function (n) {
          return '<li>' + (n.url
            ? '<a href="' + esc(n.url) + '" target="_blank" rel="noopener">' + esc(n.title) + '</a>'
            : esc(n.title)) +
            '<span class="ask-evidence-meta">' + esc(n.date || '') + ' · ' + esc(n.media || '') + '</span></li>';
        }).join('') + '</ul>';
    }
    if ((ev.reports || []).length) {
      html += '<h4>机构研报</h4><ul class="ask-evidence-list">' +
        ev.reports.map(function (r) {
          return '<li>' + (r.url
            ? '<a href="' + esc(r.url) + '" target="_blank" rel="noopener">' + esc(r.title) + '</a>'
            : esc(r.title)) +
            '<span class="ask-evidence-meta">' + esc(r.date || '') + ' · ' + esc(r.org || '') +
            ' · ' + esc(r.rating || '') + '</span></li>';
        }).join('') + '</ul>';
    }
    if ((ev.policies || []).length) {
      html += '<h4>相关政策</h4><ul class="ask-evidence-list">' +
        ev.policies.map(function (p) {
          return '<li>' + esc(p.title) +
            '<span class="ask-evidence-meta">' + esc(p.date || '') + ' · 方向 ' +
            esc((p.impact || {}).direction || '未标注') + '</span></li>';
        }).join('') + '</ul>';
    }
    if ((ev.notes || []).length) {
      html += '<p class="hint">采集备注：' + esc(ev.notes.join('；')) + '</p>';
    }
    html += '</div></details>' +
      '<p class="hint">' + esc(d.disclaimer || '') + '</p>' +
      '</div>';
    $('askResult').innerHTML = html;
  }

  // ================================================================ 榜单 / 政策 / 买入评估

  var PICKS_VIEWS = { potential: 1, classic: 1, top: 1, policy: 1, verdict: 1 };

  function ensurePicks(force) {
    if (state.picks && !force) return Promise.resolve(state.picks);
    if (state.picksLoading) return state.picksLoading;
    ['potentialList', 'classicList', 'topStocks', 'topFunds'].forEach(function (id) {
      if ($(id)) $(id).innerHTML = '<div class="card"><div class="skeleton"></div><p class="hint">正在拉取全市场数据并计算榜单，首次约需 1 分钟…</p></div>';
    });
    state.picksLoading = api('/api/picks' + (force ? '?refresh=true' : '')).then(function (data) {
      state.picks = data;
      state.picksLoading = null;
      renderPicks();
      return data;
    }).catch(function (err) {
      state.picksLoading = null;
      ['potentialList', 'classicList', 'topStocks', 'topFunds'].forEach(function (id) {
        if ($(id)) $(id).innerHTML = '<div class="empty"><strong>榜单生成失败</strong>' + esc(err.message) + '</div>';
      });
      throw err;
    });
    return state.picksLoading;
  }

  function renderPicks() {
    var data = state.picks;
    if (!data) return;
    var meta = $('picksMeta');
    if (meta) {
      meta.hidden = false;
      meta.innerHTML = '样本池：股票 ' + data.universe.stocks + ' 只、基金 ' + data.universe.funds + ' 只；' +
        '财报期 ' + esc(data.report_date || '—') + '；生成时间 ' + esc(data.generated_at) +
        (data.from_cache ? '（缓存 ' + esc((data.cached_at || '').slice(11, 16)) + '）' : '') +
        ' <button class="btn btn--outline btn--sm" id="btnPicksRefresh">重新计算</button>';
      var btn = $('btnPicksRefresh');
      if (btn) btn.addEventListener('click', function () { ensurePicks(true); });
    }
    renderPickList('potential');
    renderPickList('classic');
    renderTop();
  }

  function scoreBar(detail) {
    var keys = Object.keys(detail || {});
    if (!keys.length) return '';
    return '<div class="scorebars">' + keys.map(function (k) {
      var v = detail[k];
      return '<div class="scorebar"><span>' + esc(k) + '</span>' +
        '<i style="width:' + Math.max(2, Math.min(100, v)) + '%"></i><b>' + fmtNum(v, 0) + '</b></div>';
    }).join('') + '</div>';
  }

  function reasonList(title, items, cls) {
    if (!items || !items.length) return '';
    return '<div class="reasons ' + (cls || '') + '"><h4>' + esc(title) + '</h4><ul>' +
      items.map(function (text) { return '<li>' + esc(text) + '</li>'; }).join('') + '</ul></div>';
  }

  function stockPickCard(item) {
    return '<div class="pick">' +
      '<div class="pick__head">' +
      '<span class="pick__rank">' + item.rank + '</span>' +
      '<div class="pick__title"><h3>' + esc(item.name) + '<small>' + esc(item.code) + '</small></h3>' +
      '<div class="pick__meta">' + esc(item.industry || '—') + ' · 现价 ' + fmtNum(item.price) +
      ' · 市值 ' + (item.total_mv_yi == null ? '—' : item.total_mv_yi + ' 亿') + '</div></div>' +
      '<div class="pick__score"><b>' + fmtNum(item.score, 1) + '</b><small>综合分</small></div>' +
      '</div>' +
      '<div class="pick__metrics">' +
      '<span>ROE <b>' + fmtPct(item.roe, 1) + '</b></span>' +
      '<span>营收同比 <b>' + colored(item.rev_yoy, fmtPct(item.rev_yoy, 1)) + '</b></span>' +
      '<span>净利同比 <b>' + colored(item.profit_yoy, fmtPct(item.profit_yoy, 1)) + '</b></span>' +
      '<span>PE <b>' + fmtNum(item.pe_ttm, 1) + '</b></span>' +
      '<span>PB <b>' + fmtNum(item.pb) + '</b></span>' +
      '<span>上市 <b>' + (item.list_years == null ? '—' : item.list_years + ' 年') + '</b></span>' +
      '</div>' +
      scoreBar(item.score_detail) +
      reasonList('推荐原因', item.reasons, 'is-good') +
      reasonList('风险提示', item.risks, 'is-risk') +
      '<div class="pick__actions"><button class="btn btn--outline btn--sm" data-analyze="' + esc(item.code) + '" data-asset="stock">查看完整研判</button>' +
      '<button class="btn btn--outline btn--sm" data-verdict="' + esc(item.code) + '" data-asset="stock">买入评估</button></div>' +
      '</div>';
  }

  function fundPickCard(item) {
    return '<div class="pick">' +
      '<div class="pick__head">' +
      '<span class="pick__rank">' + item.rank + '</span>' +
      '<div class="pick__title"><h3>' + esc(item.name) + '<small>' + esc(item.code) + '</small></h3>' +
      '<div class="pick__meta">净值 ' + fmtNum(item.nav, 4) + '（' + esc(item.nav_date || '—') + '）· 成立 ' +
      (item.years == null ? '—' : item.years + ' 年') + '</div></div>' +
      '<div class="pick__score"><b>' + fmtNum(item.score, 1) + '</b><small>综合分</small></div>' +
      '</div>' +
      '<div class="pick__metrics">' +
      '<span>近1月 <b>' + colored(item.r1m, fmtPct(item.r1m, 1)) + '</b></span>' +
      '<span>近3月 <b>' + colored(item.r3m, fmtPct(item.r3m, 1)) + '</b></span>' +
      '<span>近6月 <b>' + colored(item.r6m, fmtPct(item.r6m, 1)) + '</b></span>' +
      '<span>近1年 <b>' + colored(item.r1y, fmtPct(item.r1y, 1)) + '</b></span>' +
      '<span>近3年 <b>' + colored(item.r3y, fmtPct(item.r3y, 1)) + '</b></span>' +
      '<span>成立来 <b>' + colored(item.since, fmtPct(item.since, 1)) + '</b></span>' +
      '</div>' +
      scoreBar(item.score_detail) +
      reasonList('推荐原因', item.reasons, 'is-good') +
      reasonList('风险提示', item.risks, 'is-risk') +
      '<div class="pick__actions"><button class="btn btn--outline btn--sm" data-analyze="' + esc(item.code) + '" data-asset="fund">查看完整研判</button>' +
      '<button class="btn btn--outline btn--sm" data-verdict="' + esc(item.code) + '" data-asset="fund">买入评估</button></div>' +
      '</div>';
  }

  function renderPickList(group) {
    var data = state.picks;
    var container = $(group + 'List');
    if (!data || !container) return;
    var kind = state[group + 'Kind'] || 'stocks';
    var items = (data[group] || {})[kind] || [];
    if (!items.length) {
      container.innerHTML = '<div class="empty"><strong>暂无符合筛选条件的标的</strong>可放宽筛选条件或稍后重试。</div>';
      return;
    }
    container.innerHTML = items.map(kind === 'stocks' ? stockPickCard : fundPickCard).join('');
  }

  function entryHtml(entry) {
    if (!entry || !entry.available) {
      return '<div class="entry"><p>' + esc((entry && entry.summary) || '暂无入场参考') + '</p></div>';
    }
    var rows = [];
    if (entry.trend) rows.push(['趋势', entry.trend + '（MA20 ' + fmtNum(entry.ma20) + ' / MA60 ' + fmtNum(entry.ma60) + '）']);
    if (entry.entry_zone) rows.push(['参考入场区间', entry.entry_zone[0] + ' ~ ' + entry.entry_zone[1]]);
    if (entry.stop_loss) rows.push(['止损参考', entry.stop_loss]);
    if (entry.reference_target) rows.push(['参考目标', entry.reference_target]);
    if (entry.volatility) rows.push(['年化波动', entry.volatility + '%']);
    if (entry.position) rows.push(['仓位建议', entry.position]);
    if (entry.holding_period) rows.push(['持有周期', entry.holding_period]);
    if (entry.take_profit) rows.push(['止盈规则', entry.take_profit]);
    return '<div class="entry">' +
      '<h4>入场策略</h4>' +
      '<p class="entry__method">' + esc(entry.method || '') + '</p>' +
      (rows.length ? '<table class="table table--mini"><tbody>' + rows.map(function (r) {
        return '<tr><td class="is-key">' + esc(r[0]) + '</td><td>' + esc(r[1]) + '</td></tr>';
      }).join('') + '</tbody></table>' : '') +
      (entry.signals ? '<ul class="entry__signals">' + entry.signals.map(function (s) {
        return '<li>' + esc(s) + '</li>';
      }).join('') + '</ul>' : '') +
      '</div>';
  }

  function renderTop() {
    var data = state.picks;
    if (!data) return;
    var market = data.market || {};
    var index = market.index || {};
    var breadth = market.breadth || {};
    $('marketView').innerHTML = '<div class="card">' +
      '<div class="card__head"><h2>市场走向</h2><span class="tag-source">' + esc(index.stance || '—') + '</span></div>' +
      '<div class="metrics">' +
      metricCard('上证指数', fmtNum(index.price), 'MA20 ' + fmtNum(index.ma20) + ' · MA60 ' + fmtNum(index.ma60), (index.ret20 || 0) >= 0 ? 'is-up' : 'is-down') +
      metricCard('上涨家数占比', fmtNum(breadth.up_ratio, 1) + '%', '样本 ' + (breadth.sample || 0) + ' 只 · ' + esc(breadth.mood || '')) +
      metricCard('中位数涨跌', fmtNum(breadth.median_change) + '%', '上涨 ' + (breadth.up || 0) + ' / 下跌 ' + (breadth.down || 0)) +
      '</div>' +
      '<p class="hint">' + esc(market.advice || '') + '</p></div>';

    var stocks = (data.top || {}).stocks || [];
    $('topStocks').innerHTML = stocks.length ? stocks.map(function (item) {
      var card = stockPickCard(item);
      return card.replace('<div class="pick__actions">', entryHtml(item.entry) + '<div class="pick__actions">');
    }).join('') : '<div class="empty">暂无符合条件的股票</div>';

    var funds = (data.top || {}).funds || [];
    $('topFunds').innerHTML = funds.length ? funds.map(function (item) {
      var card = fundPickCard(item);
      return card.replace('<div class="pick__actions">', entryHtml(item.entry) + '<div class="pick__actions">');
    }).join('') : '<div class="empty">暂无符合条件的基金</div>';

    var disclaimer = $('picksDisclaimer');
    if (disclaimer) {
      disclaimer.hidden = false;
      disclaimer.innerHTML = '<strong>提示：</strong>' + esc(data.disclaimer || '');
    }
  }

  // ---------------------------------------------------------------- 政策雷达

  function ensurePolicies(force) {
    if (state.policies && !force) return Promise.resolve(state.policies);
    $('policyList').innerHTML = '<div class="card"><div class="skeleton"></div><p class="hint">正在采集中国政府网最新政策与财经新政…</p></div>';
    return api('/api/policies' + (force ? '?refresh=true' : '')).then(function (data) {
      state.policies = data;
      renderPolicies();
      return data;
    }).catch(function (err) {
      $('policyList').innerHTML = '<div class="empty"><strong>政策采集失败</strong>' + esc(err.message) + '</div>';
      throw err;
    });
  }

  function directionBadge(direction) {
    var cls = direction === '偏利好' ? 'is-good' : (direction === '偏审慎' ? 'is-risk' : 'is-wait');
    return '<span class="tag-source ' + cls + '">' + esc(direction || '中性') + '</span>';
  }

  function policyItemHtml(item) {
    var impact = item.impact || {};
    var themes = impact.themes || [];
    return '<div class="item policy">' +
      '<div class="item__body">' +
      '<div class="item__meta"><span class="tag-source">' + esc(item.source) + '</span>' +
      '<span>' + esc(item.date) + '</span>' + directionBadge(impact.direction) +
      (item.matched_keywords ? '<span class="tag-source is-mixed">命中：' + esc(item.matched_keywords.join('、')) + '</span>' : '') +
      '</div>' +
      '<h3 class="item__title">' + (item.url ? '<a href="' + esc(item.url) + '" target="_blank" rel="noopener">' + esc(item.title) + '</a>' : esc(item.title)) + '</h3>' +
      (item.summary ? '<p class="item__summary">' + esc(item.summary) + '</p>' : '') +
      '<p class="policy__headline">' + esc(impact.headline || '') + '</p>' +
      themes.map(function (theme) {
        return '<div class="policy__theme"><h4>' + esc(theme.name) + '</h4>' +
          '<p>' + esc(theme.rationale || '') + '</p>' +
          '<div class="chips">' +
          (theme.stocks || []).map(function (s) {
            return '<button class="chip" data-analyze="' + esc(s.code) + '" data-asset="stock">' + esc(s.name) + ' · ' + esc(s.code) + '</button>';
          }).join('') +
          (theme.funds || []).map(function (f) {
            return '<button class="chip" data-analyze="' + esc(f.code) + '" data-asset="fund">' + esc(f.name) + '</button>';
          }).join('') +
          '</div></div>';
      }).join('') +
      '</div></div>';
  }

  function renderPolicies() {
    var data = state.policies;
    if (!data) return;
    var meta = $('policyMeta');
    meta.hidden = false;
    meta.innerHTML = '采集时间 ' + esc(data.generated_at) + '；官方政策 ' + data.counts.official + ' 条、财经新政资讯 ' +
      data.counts.media + ' 条，其中财务 / 金融新政 ' + data.counts.finance_new + ' 条' +
      (data.from_cache ? '（缓存）' : '') +
      ' <button class="btn btn--outline btn--sm" id="btnPolicyRefresh">立即刷新</button>';
    $('btnPolicyRefresh').addEventListener('click', function () { ensurePolicies(true); });

    var filter = state.policyFilter || 'all';
    if (filter === 'themes') {
      var picks = state.picks;
      if (!picks) {
        $('policyList').innerHTML = '<div class="card"><div class="skeleton"></div><p class="hint">正在加载主题映射…</p></div>';
        ensurePicks().then(function () { renderPolicies(); }).catch(function () {});
        return;
      }
      $('policyList').innerHTML = '<div class="card"><h2 class="card__title">政策主题 → 行业与标的映射</h2>' +
        '<p class="hint">主题配置更新于 ' + esc((picks.policy || {}).updated || '—') + '，来源：' +
        esc(((picks.policy || {}).sources || []).join('；')) + '</p>' +
        (picks.theme_map || []).map(function (theme) {
          return '<div class="policy__theme"><h4>' + esc(theme.name) + '<small>权重 ' + theme.weight + '</small></h4>' +
            '<p>' + esc(theme.rationale) + '</p>' +
            '<div class="chips">' +
            (theme.stocks || []).map(function (s) {
              return '<button class="chip" data-analyze="' + esc(s.code) + '" data-asset="stock">' + esc(s.name) + ' · ' + esc(s.industry) + '</button>';
            }).join('') +
            (theme.funds || []).map(function (f) {
              return '<button class="chip" data-analyze="' + esc(f.code) + '" data-asset="fund">' + esc(f.name) + '</button>';
            }).join('') +
            '</div></div>';
        }).join('') + '</div>';
      return;
    }

    var items = filter === 'finance' ? (data.finance_new || []) : (data.items || []);
    $('policyList').innerHTML = items.length
      ? items.map(policyItemHtml).join('')
      : '<div class="empty">暂无相关政策</div>';
    var note = $('policyDisclaimer');
    if (!note) {
      note = document.createElement('div');
      note.id = 'policyDisclaimer';
      note.className = 'notice';
      $('policyList').insertAdjacentElement('afterend', note);
    }
    note.innerHTML = '<strong>提示：</strong>' + esc(data.disclaimer || '');
  }

  // ---------------------------------------------------------------- 买入评估

  function runVerdict(code, assetType) {
    if (!code) { toast('请输入代码'); return; }
    var btn = $('btnVerdict');
    btn.disabled = true;
    btn.textContent = '评估中…';
    $('verdictResult').innerHTML = '<div class="card"><div class="skeleton"></div>' +
      '<p class="hint">正在采集财经资讯、机构研报与国家政策，并结合财务与同类分位计算结论…</p></div>';
    api('/api/verdict?asset_type=' + encodeURIComponent(assetType) + '&code=' + encodeURIComponent(code), { method: 'POST' })
      .then(function (data) {
        state.verdict = data;
        renderVerdict();
      })
      .catch(function (err) {
        $('verdictResult').innerHTML = '<div class="empty"><strong>无法给出评估</strong>' + esc(err.message) +
          '<p class="hint">买入评估只使用真实数据；代码不存在或数据源异常时不会用演示数据代替。可稍后重试，或先在顶部搜索框确认标的是否存在。</p></div>';
      })
      .finally(function () {
        btn.disabled = false;
        btn.textContent = '开始评估';
      });
  }

  function renderVerdict() {
    var data = state.verdict;
    if (!data) return;
    var v = data.verdict || {};
    var info = data.research || {};
    var rating = info.rating || {};
    var sentiment = info.news_sentiment || {};
    var direction = info.policy_direction || {};

    var html = '<div class="card verdict-card">' +
      '<div class="verdict-head">' +
      '<div class="verdict-level ' + esc(v.level_class || '') + '">' + esc(v.level || '') + '<small>综合分 ' + fmtNum(v.score, 1) + '</small></div>' +
      '<div class="verdict-main"><h2>' + esc(data.name) + '<small>' + (data.asset_type === 'fund' ? '基金' : '股票') + ' · ' + esc(data.code) + '</small></h2>' +
      '<p>' + esc(v.summary || '') + '</p>' +
      '<div class="verdict-meta">数据源：' + esc(data.source_name || '—') +
      (data.report_date ? ' · 财报期 ' + esc(data.report_date) : '') +
      ' · 采集时间 ' + esc(info.collected_at || '—') + '</div></div>' +
      '</div>';

    if (v.weights && v.weights.length) {
      html += '<div class="scorebars">' + v.weights.map(function (w) {
        return '<div class="scorebar"><span>' + esc(w.name) + '（权重 ' + w.weight + '%）</span>' +
          '<i style="width:' + Math.max(2, Math.min(100, w.score)) + '%"></i><b>' + fmtNum(w.score, 1) + '</b></div>';
      }).join('') + '</div>';
    }

    html += reasonList('支撑理由', v.supports, 'is-good') + reasonList('风险与反对理由', v.cautions, 'is-risk');
    if (data.policy_themes && data.policy_themes.length) {
      html += reasonList('命中的政策主题', data.policy_themes.map(function (t) { return t.name + '：' + t.rationale; }), 'is-info');
    }
    html += entryHtml(data.entry);
    html += '<div class="verdict-actions"><button class="btn btn--outline btn--sm" data-analyze="' + esc(data.code) + '" data-asset="' + esc(data.asset_type) + '">查看完整研判</button></div>';
    html += '</div>';

    // 采集到的信息依据
    html += '<div class="card"><div class="card__head"><h2>信息采集依据</h2>' +
      '<span class="count">' + esc((info.sources || []).filter(Boolean).join(' · ')) + '</span></div>' +
      '<div class="metrics">' +
      metricCard('财经资讯', (sentiment.count || 0) + ' 条', '情绪' + (sentiment.label || '—') + ' · 正 ' + (sentiment.positive_hits || 0) + ' / 负 ' + (sentiment.negative_hits || 0)) +
      metricCard('机构研报', (rating.count || 0) + ' 篇', rating.count ? '评级分 ' + rating.score : '暂无研报覆盖') +
      metricCard('相关政策', (direction.count || 0) + ' 条', '方向' + (direction.label || '—')) +
      '</div>';

    if (rating.count) {
      html += '<h3 class="sub-title">机构研报与评级（近一年）</h3><div class="table-wrap"><table class="table"><thead><tr>' +
        '<th>日期</th><th>机构</th><th>评级</th><th>标题</th></tr></thead><tbody>' +
        (info.reports || []).map(function (r) {
          return '<tr><td>' + esc(r.date) + '</td><td>' + esc(r.org) + '</td><td>' + esc(r.rating) + '</td>' +
            '<td style="text-align:left">' + (r.url ? '<a href="' + esc(r.url) + '" target="_blank" rel="noopener">' + esc(r.title) + '</a>' : esc(r.title)) + '</td></tr>';
        }).join('') + '</tbody></table></div>';
    }

    if ((info.policies || []).length) {
      html += '<h3 class="sub-title">关联的国家政策 / 财经新政</h3>' +
        info.policies.map(policyItemHtml).join('');
    }

    if ((info.news || []).length) {
      html += '<h3 class="sub-title">财经频道资讯</h3><div class="items">' +
        info.news.map(function (n) {
          return '<div class="item"><div class="item__body"><div class="item__meta">' +
            '<span class="tag-source">' + esc(n.media || '资讯') + '</span><span>' + esc(n.date) + '</span></div>' +
            '<h3 class="item__title">' + (n.url ? '<a href="' + esc(n.url) + '" target="_blank" rel="noopener">' + esc(n.title) + '</a>' : esc(n.title)) + '</h3>' +
            '<p class="item__summary">' + esc(n.summary) + '</p></div></div>';
        }).join('') + '</div>';
    }

    if ((info.notes || []).length) {
      html += '<p class="hint">采集提示：' + esc(info.notes.join('；')) + '</p>';
    }
    html += '<div class="notice"><strong>提示：</strong>' + esc(data.disclaimer || '') + '</div></div>';

    $('verdictResult').innerHTML = html;
  }

  function renderVerdictChips() {
    var chips = [
      { asset: 'stock', code: '600519', name: '贵州茅台' },
      { asset: 'stock', code: '300750', name: '宁德时代' },
      { asset: 'stock', code: '600036', name: '招商银行' },
      { asset: 'fund', code: '000001', name: '华夏成长混合' },
      { asset: 'fund', code: '110011', name: '易方达优质精选' }
    ];
    $('verdictChips').innerHTML = chips.map(function (c) {
      return '<button class="chip" data-verdict="' + c.code + '" data-asset="' + c.asset + '">' + esc(c.name) + ' · ' + c.code + '</button>';
    }).join('');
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

    loadJobs(state.jobPage || 1);
  }

  function loadJobs(page) {
    var limit = 20;
    api('/api/jobs?limit=' + limit + '&offset=' + ((page - 1) * limit)).then(function (data) {
      var jobs = data.jobs || [];
      state.jobPage = data.page;
      state.jobPages = data.pages;
      $('jobCount').textContent = '共 ' + (data.total || 0) + ' 条';
      if (!jobs.length) {
        $('jobTable').innerHTML = '<div class="empty">暂无任务记录</div>';
        $('jobPager').innerHTML = '';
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

      var first = data.page === 1;
      var last = data.page === data.pages;
      $('jobPager').innerHTML =
        '<span class="pager__info">第 ' + data.page + ' / ' + data.pages + ' 页，共 ' + data.total + ' 条</span>' +
        '<button class="pager__btn" data-job-page="1"' + (first ? ' disabled' : '') + '>首页</button>' +
        '<button class="pager__btn" data-job-page="' + Math.max(1, data.page - 1) + '"' + (first ? ' disabled' : '') + '>上一页</button>' +
        '<button class="pager__btn" data-job-page="' + Math.min(data.pages, data.page + 1) + '"' + (last ? ' disabled' : '') + '>下一页</button>' +
        '<button class="pager__btn" data-job-page="' + data.pages + '"' + (last ? ' disabled' : '') + '>尾页</button>' +
        '<span class="pager__jump">跳至 <input id="jobPageInput" class="pager__input" type="number" min="1" max="' +
        data.pages + '" value="' + data.page + '" aria-label="页码" /> / ' + data.pages + ' 页' +
        '<button class="pager__btn" id="jobPageGo">跳转</button></span>';
    }).catch(function () {});
  }

  document.addEventListener('DOMContentLoaded', init);
})();
