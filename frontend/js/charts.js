/* ============================================================
   轻量 SVG 图表库（无第三方依赖）
   提供：折线/面积图、K 线图、双序列对比图、雷达图
   ============================================================ */

(function (global) {
  'use strict';

  var UP = '#f53f3f';   // A 股：涨红
  var DOWN = '#00b42a'; // A 股：跌绿
  var PRIMARY = '#1890ff';
  var GRID = '#eef0f3';
  var TEXT = '#86909c';

  function esc(text) {
    return String(text == null ? '' : text)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');
  }

  function niceTicks(min, max, count) {
    if (min === max) { min -= 1; max += 1; }
    var span = max - min;
    var step = Math.pow(10, Math.floor(Math.log10(span / (count || 4))));
    var err = (span / (count || 4)) / step;
    if (err >= 7.5) step *= 10;
    else if (err >= 3) step *= 5;
    else if (err >= 1.5) step *= 2;
    var start = Math.floor(min / step) * step;
    var end = Math.ceil(max / step) * step;
    var ticks = [];
    for (var v = start; v <= end + step / 2; v += step) ticks.push(v);
    return ticks;
  }

  function fmtNumber(value) {
    if (value == null || isNaN(value)) return '—';
    var abs = Math.abs(value);
    if (abs >= 1e8) return (value / 1e8).toFixed(2) + '亿';
    if (abs >= 1e4) return (value / 1e4).toFixed(2) + '万';
    if (abs >= 100) return value.toFixed(0);
    return value.toFixed(2);
  }

  /* ------------------------------------------------------------ 折线 / 面积图 */
  function lineChart(el, opts) {
    var labels = opts.labels || [];
    var values = opts.values || [];
    var width = opts.width || 880;
    var height = opts.height || 260;
    var pad = { top: 16, right: 16, bottom: 28, left: 56 };
    var innerW = width - pad.left - pad.right;
    var innerH = height - pad.top - pad.bottom;

    var clean = values.filter(function (v) { return v != null && !isNaN(v); });
    if (!clean.length) {
      el.innerHTML = '<div class="empty">暂无数据</div>';
      return;
    }
    var min = Math.min.apply(null, clean);
    var max = Math.max.apply(null, clean);
    var ticks = niceTicks(min, max, 4);
    var lo = ticks[0];
    var hi = ticks[ticks.length - 1];

    function x(i) { return pad.left + (labels.length <= 1 ? innerW / 2 : (i / (labels.length - 1)) * innerW); }
    function y(v) { return pad.top + innerH - ((v - lo) / (hi - lo || 1)) * innerH; }

    var parts = [];
    parts.push('<svg viewBox="0 0 ' + width + ' ' + height + '" preserveAspectRatio="xMidYMid meet">');
    parts.push('<defs><linearGradient id="areaGrad" x1="0" y1="0" x2="0" y2="1">' +
      '<stop offset="0%" stop-color="' + (opts.color || PRIMARY) + '" stop-opacity="0.22"/>' +
      '<stop offset="100%" stop-color="' + (opts.color || PRIMARY) + '" stop-opacity="0"/></linearGradient></defs>');

    ticks.forEach(function (t) {
      var py = y(t);
      parts.push('<line x1="' + pad.left + '" y1="' + py + '" x2="' + (width - pad.right) + '" y2="' + py + '" stroke="' + GRID + '" stroke-width="1"/>');
      parts.push('<text x="' + (pad.left - 8) + '" y="' + (py + 4) + '" text-anchor="end" font-size="11" fill="' + TEXT + '">' + esc(opts.yFormat ? opts.yFormat(t) : fmtNumber(t)) + '</text>');
    });

    var path = '';
    var area = '';
    var started = false;
    values.forEach(function (v, i) {
      if (v == null || isNaN(v)) return;
      var px = x(i), py = y(v);
      path += (started ? 'L' : 'M') + px.toFixed(1) + ',' + py.toFixed(1) + ' ';
      area += (started ? 'L' : 'M') + px.toFixed(1) + ',' + py.toFixed(1) + ' ';
      started = true;
    });
    var lastIndex = values.length - 1;
    if (opts.area !== false) {
      area += 'L' + x(lastIndex).toFixed(1) + ',' + (pad.top + innerH) + ' L' + x(0).toFixed(1) + ',' + (pad.top + innerH) + ' Z';
      parts.push('<path d="' + area + '" fill="url(#areaGrad)"/>');
    }
    parts.push('<path d="' + path + '" fill="none" stroke="' + (opts.color || PRIMARY) + '" stroke-width="2" stroke-linejoin="round"/>');

    var labelStep = Math.max(1, Math.ceil(labels.length / 6));
    labels.forEach(function (label, i) {
      if (i % labelStep !== 0 && i !== labels.length - 1) return;
      var px = x(i);
      var anchor = px > width - pad.right - 26 ? 'end' : (px < pad.left + 26 ? 'start' : 'middle');
      parts.push('<text x="' + px + '" y="' + (height - 8) + '" text-anchor="' + anchor + '" font-size="11" fill="' + TEXT + '">' + esc(label) + '</text>');
    });

    parts.push('</svg>');
    el.innerHTML = parts.join('');
  }

  /* ------------------------------------------------------------ 双序列对比（柱 + 线） */
  function dualChart(el, opts) {
    var labels = opts.labels || [];
    var bars = opts.bars || [];
    var line = opts.line || [];
    var width = opts.width || 880;
    var height = opts.height || 280;
    var pad = { top: 16, right: 68, bottom: 30, left: 64 };
    var innerW = width - pad.left - pad.right;
    var innerH = height - pad.top - pad.bottom;

    var barClean = bars.filter(function (v) { return v != null && !isNaN(v); });
    var lineClean = line.filter(function (v) { return v != null && !isNaN(v); });
    if (!barClean.length && !lineClean.length) {
      el.innerHTML = '<div class="empty">暂无数据</div>';
      return;
    }

    var barTicks = niceTicks(Math.min.apply(null, barClean.concat([0])), Math.max.apply(null, barClean.concat([0])), 4);
    var barLo = barTicks[0], barHi = barTicks[barTicks.length - 1];
    var lineTicks = lineClean.length ? niceTicks(Math.min.apply(null, lineClean), Math.max.apply(null, lineClean), 4) : [0, 1];
    var lineLo = lineTicks[0], lineHi = lineTicks[lineTicks.length - 1];

    function step() { return labels.length ? innerW / labels.length : innerW; }
    function yBar(v) { return pad.top + innerH - ((v - barLo) / (barHi - barLo || 1)) * innerH; }
    function yLine(v) { return pad.top + innerH - ((v - lineLo) / (lineHi - lineLo || 1)) * innerH; }

    var parts = ['<svg viewBox="0 0 ' + width + ' ' + height + '" preserveAspectRatio="xMidYMid meet">'];
    barTicks.forEach(function (t) {
      var py = yBar(t);
      parts.push('<line x1="' + pad.left + '" y1="' + py + '" x2="' + (width - pad.right) + '" y2="' + py + '" stroke="' + GRID + '"/>');
      parts.push('<text x="' + (pad.left - 8) + '" y="' + (py + 4) + '" text-anchor="end" font-size="11" fill="' + TEXT + '">' + esc(fmtNumber(t)) + '</text>');
    });
    lineTicks.forEach(function (t) {
      var py = yLine(t);
      parts.push('<text x="' + (width - pad.right + 8) + '" y="' + (py + 4) + '" font-size="11" fill="' + (opts.lineColor || UP) + '">' + esc(opts.lineFormat ? opts.lineFormat(t) : fmtNumber(t)) + '</text>');
    });

    var barW = Math.max(4, step() * 0.5);
    bars.forEach(function (v, i) {
      if (v == null || isNaN(v)) return;
      var cx = pad.left + step() * (i + 0.5);
      var top = yBar(Math.max(v, 0));
      var bottom = yBar(Math.min(v, 0));
      parts.push('<rect x="' + (cx - barW / 2) + '" y="' + top + '" width="' + barW + '" height="' + Math.max(1, bottom - top) + '" rx="2" fill="' + (opts.barColor || PRIMARY) + '" opacity="0.85"/>');
    });

    var path = '';
    var started = false;
    line.forEach(function (v, i) {
      if (v == null || isNaN(v)) return;
      var cx = pad.left + step() * (i + 0.5);
      path += (started ? 'L' : 'M') + cx.toFixed(1) + ',' + yLine(v).toFixed(1) + ' ';
      started = true;
    });
    if (path) {
      parts.push('<path d="' + path + '" fill="none" stroke="' + (opts.lineColor || UP) + '" stroke-width="2"/>');
    }

    var labelStep = Math.max(1, Math.ceil(labels.length / 8));
    labels.forEach(function (label, i) {
      if (i % labelStep !== 0 && i !== labels.length - 1) return;
      var cx = pad.left + step() * (i + 0.5);
      var anchor = cx > width - pad.right - 26 ? 'end' : 'middle';
      parts.push('<text x="' + cx + '" y="' + (height - 8) + '" text-anchor="' + anchor + '" font-size="11" fill="' + TEXT + '">' + esc(label) + '</text>');
    });

    parts.push('</svg>');
    var legend = '<div class="chart-legend">' +
      '<span><i style="background:' + (opts.barColor || PRIMARY) + '"></i>' + esc(opts.barLabel || '') + '</span>' +
      (opts.lineLabel ? '<span><i style="background:' + (opts.lineColor || UP) + '"></i>' + esc(opts.lineLabel) + '</span>' : '') +
      '</div>';
    el.innerHTML = parts.join('') + legend;
  }

  /* ------------------------------------------------------------ K 线 */
  function candleChart(el, opts) {
    var points = opts.points || [];
    var width = opts.width || 880;
    var height = opts.height || 300;
    var pad = { top: 16, right: 16, bottom: 28, left: 56 };
    var innerW = width - pad.left - pad.right;
    var innerH = height - pad.top - pad.bottom;

    if (!points.length) {
      el.innerHTML = '<div class="empty">暂无行情数据</div>';
      return;
    }

    var highs = points.map(function (p) { return p.high; });
    var lows = points.map(function (p) { return p.low; });
    var ticks = niceTicks(Math.min.apply(null, lows), Math.max.apply(null, highs), 4);
    var lo = ticks[0], hi = ticks[ticks.length - 1];

    function step() { return innerW / points.length; }
    function y(v) { return pad.top + innerH - ((v - lo) / (hi - lo || 1)) * innerH; }

    var parts = ['<svg viewBox="0 0 ' + width + ' ' + height + '" preserveAspectRatio="xMidYMid meet">'];
    ticks.forEach(function (t) {
      var py = y(t);
      parts.push('<line x1="' + pad.left + '" y1="' + py + '" x2="' + (width - pad.right) + '" y2="' + py + '" stroke="' + GRID + '"/>');
      parts.push('<text x="' + (pad.left - 8) + '" y="' + (py + 4) + '" text-anchor="end" font-size="11" fill="' + TEXT + '">' + esc(t.toFixed(2)) + '</text>');
    });

    var bodyW = Math.max(2, step() * 0.6);
    points.forEach(function (p, i) {
      var cx = pad.left + step() * (i + 0.5);
      var color = p.close >= p.open ? UP : DOWN;
      parts.push('<line x1="' + cx + '" y1="' + y(p.high) + '" x2="' + cx + '" y2="' + y(p.low) + '" stroke="' + color + '" stroke-width="1"/>');
      var top = y(Math.max(p.open, p.close));
      var bottom = y(Math.min(p.open, p.close));
      parts.push('<rect x="' + (cx - bodyW / 2) + '" y="' + top + '" width="' + bodyW + '" height="' + Math.max(1, bottom - top) + '" fill="' + color + '"/>');
    });

    var labelStep = Math.max(1, Math.ceil(points.length / 6));
    points.forEach(function (p, i) {
      if (i % labelStep !== 0 && i !== points.length - 1) return;
      var cx = pad.left + step() * (i + 0.5);
      var anchor = cx > width - pad.right - 26 ? 'end' : 'middle';
      parts.push('<text x="' + cx + '" y="' + (height - 8) + '" text-anchor="' + anchor + '" font-size="11" fill="' + TEXT + '">' + esc(p.date) + '</text>');
    });

    parts.push('</svg>');
    el.innerHTML = parts.join('');
  }

  /* ------------------------------------------------------------ 雷达图 */
  function radarChart(el, opts) {
    var items = opts.items || []; // [{label, value}]
    var size = opts.size || 240;
    var center = size / 2;
    var radius = center - 34;
    var levels = 4;

    if (!items.length) {
      el.innerHTML = '<div class="empty">暂无评分</div>';
      return;
    }

    function point(index, ratio) {
      var angle = (Math.PI * 2 * index) / items.length - Math.PI / 2;
      return [
        center + radius * ratio * Math.cos(angle),
        center + radius * ratio * Math.sin(angle)
      ];
    }

    var parts = ['<svg viewBox="0 0 ' + size + ' ' + size + '" preserveAspectRatio="xMidYMid meet">'];
    for (var level = 1; level <= levels; level++) {
      var ratio = level / levels;
      var ring = items.map(function (_, i) {
        var p = point(i, ratio);
        return p[0].toFixed(1) + ',' + p[1].toFixed(1);
      }).join(' ');
      parts.push('<polygon points="' + ring + '" fill="none" stroke="' + GRID + '" stroke-width="1"/>');
    }
    items.forEach(function (item, i) {
      var p = point(i, 1);
      parts.push('<line x1="' + center + '" y1="' + center + '" x2="' + p[0] + '" y2="' + p[1] + '" stroke="' + GRID + '"/>');
      var labelPoint = point(i, 1.18);
      parts.push('<text x="' + labelPoint[0] + '" y="' + (labelPoint[1] + 4) + '" text-anchor="middle" font-size="11" fill="' + TEXT + '">' + esc(item.label) + '</text>');
    });

    var shape = items.map(function (item, i) {
      var value = Math.max(0, Math.min(100, item.value == null ? 0 : item.value));
      var p = point(i, value / 100);
      return p[0].toFixed(1) + ',' + p[1].toFixed(1);
    }).join(' ');
    parts.push('<polygon points="' + shape + '" fill="' + PRIMARY + '" fill-opacity="0.18" stroke="' + PRIMARY + '" stroke-width="2"/>');
    parts.push('</svg>');
    el.innerHTML = parts.join('');
  }

  global.Charts = {
    line: lineChart,
    dual: dualChart,
    candle: candleChart,
    radar: radarChart,
    fmtNumber: fmtNumber,
    UP: UP,
    DOWN: DOWN
  };
})(window);
