/* Tassall report prototype - page rendering and charts. Plain DOM and SVG, no outside libraries. */
(function () {
  'use strict';
  var DATA = JSON.parse(document.getElementById('data').textContent);
  var app = document.getElementById('app');
  var SVGNS = 'http://www.w3.org/2000/svg';

  // ------------------------------------------------------------------ small helpers
  function h(tag, props) {
    var e = document.createElement(tag), i, k;
    if (props) for (k in props) {
      if (k === 'text') e.textContent = props[k];
      else if (k === 'on') for (var ev in props.on) e.addEventListener(ev, props.on[ev]);
      else if (props[k] !== null && props[k] !== undefined) e.setAttribute(k, props[k]);
    }
    for (i = 2; i < arguments.length; i++) {
      var c = arguments[i];
      if (c === null || c === undefined) continue;
      if (Array.isArray(c)) c.forEach(function (x) { if (x) e.appendChild(typeof x === 'string' ? document.createTextNode(x) : x); });
      else e.appendChild(typeof c === 'string' ? document.createTextNode(c) : c);
    }
    return e;
  }
  function s(tag, attrs) {
    var e = document.createElementNS(SVGNS, tag);
    for (var k in attrs) e.setAttribute(k, attrs[k]);
    return e;
  }
  function cssVar(name) { return getComputedStyle(document.body).getPropertyValue(name).trim(); }
  function isNum(v) { return typeof v === 'number' && isFinite(v); }
  function pct(v, d) { return isNum(v) ? (v * 100).toFixed(d === undefined ? 1 : d) + '%' : ''; }
  function dec(v, d) { return isNum(v) ? v.toFixed(d === undefined ? 2 : d) : ''; }
  function int(v) { return isNum(v) ? Math.round(v).toLocaleString('en-US') : ''; }
  function money(v) {
    if (!isNum(v)) return '';
    var a = Math.abs(v);
    function big(x, unit) { return '$' + (x >= 100 ? x.toFixed(0) : x >= 10 ? x.toFixed(1) : x.toFixed(2)).replace(/\.0+$|(\.\d*[1-9])0+$/, '$1') + unit; }
    if (a >= 1e9) return big(v / 1e9, 'B');
    if (a >= 1e6) return big(v / 1e6, 'M');
    if (a >= 1e4) return '$' + Math.round(v / 1e3).toLocaleString('en-US') + 'K';
    return '$' + Math.round(v).toLocaleString('en-US');
  }
  var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  function monthLabel(d) { return d ? MONTHS[+d.slice(5, 7) - 1] + ' ' + d.slice(0, 4) : ''; }
  function hex(c) {
    c = c.replace('#', '');
    if (c.length === 3) c = c[0] + c[0] + c[1] + c[1] + c[2] + c[2];
    return [parseInt(c.slice(0, 2), 16), parseInt(c.slice(2, 4), 16), parseInt(c.slice(4, 6), 16)];
  }
  function mix(a, b, t) {
    var x = hex(a), y = hex(b);
    return 'rgb(' + [0, 1, 2].map(function (i) { return Math.round(x[i] + (y[i] - x[i]) * t); }).join(',') + ')';
  }
  // diverging fill: t in [-1, 1]; green = better / gain, red = worse / loss, gray = middle
  function heat(t) {
    if (!isNum(t)) return '';
    var k = Math.min(1, Math.abs(t)) * 0.62;
    return mix(cssVar('--neutral'), cssVar(t >= 0 ? '--pole-good' : '--pole-bad'), k);
  }
  function scaleLegend(left, right) {
    var ramp = h('span', { class: 'ramp' });
    [-1, -0.6, -0.25, 0, 0.25, 0.6, 1].forEach(function (t) { var i = h('i'); i.style.background = heat(t); ramp.appendChild(i); });
    return h('div', { class: 'scale' }, left, ramp, right);
  }
  function details(label, build) {
    var d = h('details', null, h('summary', { text: label })), done = false;
    d.addEventListener('toggle', function () { if (d.open && !done) { done = true; d.appendChild(build()); } });
    return d;
  }
  function table(cols, rows, cls) {
    var thead = h('tr', null, cols.map(function (c) { return h('th', { class: c.left ? 'l' : null, text: c.label }); }));
    var body = rows.map(function (r) {
      if (r.__group) return h('tr', { class: 'group' }, h('td', { colspan: cols.length, text: r.__group }));
      return h('tr', null, cols.map(function (c) {
        var v = c.get(r), td = h('td', { class: c.left ? 'l' : null });
        if (v instanceof Node) td.appendChild(v); else td.textContent = v === null || v === undefined ? '' : v;
        return td;
      }));
    });
    return h('div', { class: 'scroll' }, h('table', { class: cls || null }, h('thead', null, thead), h('tbody', null, body)));
  }

  // ------------------------------------------------------------------ charts
  function niceTicks(lo, hi, n) {
    var span = hi - lo || 1, step = Math.pow(10, Math.floor(Math.log10(span / n))), err = span / n / step;
    step *= err >= 7.5 ? 10 : err >= 3.5 ? 5 : err >= 1.5 ? 2 : 1;
    var out = [], v = Math.ceil(lo / step) * step;
    for (; v <= hi + step * 1e-9; v += step) out.push(Math.abs(v) < step * 1e-9 ? 0 : v);
    return out;
  }
  function tooltip(host) {
    var tip = h('div', { class: 'tip' }); tip.style.display = 'none'; host.appendChild(tip);
    return {
      show: function (title, rows, x, y) {
        tip.textContent = '';
        tip.appendChild(h('div', { class: 't', text: title }));
        rows.forEach(function (r) {
          var key = h('i'); key.style.background = r.color;
          tip.appendChild(h('div', { class: 'r' }, key, h('span', { text: r.name }), h('b', { text: r.value })));
        });
        tip.style.display = 'block';
        var w = tip.offsetWidth, W = host.clientWidth;
        tip.style.left = Math.max(0, Math.min(W - w, x + 14 + w > W ? x - w - 14 : x + 14)) + 'px';
        tip.style.top = Math.max(0, y) + 'px';
      },
      hide: function () { tip.style.display = 'none'; }
    };
  }
  function legend(series, box) {
    return h('div', { class: 'legend' }, series.map(function (sr) {
      var sw = h('span', { class: 'sw' + (box ? ' box' : '') }); sw.style.background = sr.color;
      return h('span', { class: 'k' }, sw, sr.name);
    }));
  }

  // redraw only when the plot's width really changes, one frame later (no observer feedback loop)
  function onResize(node, draw) {
    if (!window.ResizeObserver) return;
    var last = node.clientWidth, pending = false;
    new ResizeObserver(function () {
      if (pending || node.clientWidth === last) return;
      pending = true;
      requestAnimationFrame(function () { pending = false; last = node.clientWidth; draw(); });
    }).observe(node);
  }

  // Line chart on a shared date axis. cfg: {dates, series:[{name,color,values}], fmt, log, area, zeroTop}
  function lineChart(host, cfg) {
    var plot = h('div', { class: 'plot' }); host.appendChild(plot);
    var tip = tooltip(plot);
    function draw() {
      var old = plot.querySelector('svg'); if (old) plot.removeChild(old);
      var W = Math.max(320, plot.clientWidth), H = cfg.height || 300, m = { l: 58, r: 16, t: 10, b: 26 };
      var svg = s('svg', { viewBox: '0 0 ' + W + ' ' + H, role: 'img', 'aria-label': cfg.label || 'chart' });
      var n = cfg.dates.length, all = [];
      cfg.series.forEach(function (sr) { sr.values.forEach(function (v) { if (isNum(v) && (!cfg.log || v > 0)) all.push(v); }); });
      var lo = Math.min.apply(null, all), hi = Math.max.apply(null, all), ticks, Y;
      if (cfg.log) {
        var a = Math.floor(Math.log10(lo)), b = Math.ceil(Math.log10(hi));
        if (b - a < 1) b = a + 1;
        ticks = []; for (var p = a; p <= b; p++) ticks.push(Math.pow(10, p));
        Y = function (v) { return m.t + (H - m.t - m.b) * (1 - (Math.log10(v) - a) / (b - a)); };
      } else {
        if (cfg.zeroTop) hi = 0;
        if (cfg.fromZero) lo = Math.min(lo, 0);
        ticks = niceTicks(lo, hi, 5);
        var step = ticks.length > 1 ? ticks[1] - ticks[0] : 1;
        lo = Math.min(lo, ticks[0]); if (lo < ticks[0] - step * 0.02) { ticks.unshift(ticks[0] - step); lo = ticks[0]; }
        hi = Math.max(hi, ticks[ticks.length - 1]); if (hi > ticks[ticks.length - 1] + step * 0.02) { ticks.push(ticks[ticks.length - 1] + step); hi = ticks[ticks.length - 1]; }
        Y = function (v) { return m.t + (H - m.t - m.b) * (1 - (v - lo) / (hi - lo || 1)); };
      }
      var X = function (i) { return m.l + (W - m.l - m.r) * (n > 1 ? i / (n - 1) : 0.5); };
      ticks.forEach(function (v) {
        svg.appendChild(s('line', { x1: m.l, x2: W - m.r, y1: Y(v), y2: Y(v), stroke: cssVar('--grid'), 'stroke-width': 1 }));
        var t = s('text', { x: m.l - 8, y: Y(v) + 4, 'text-anchor': 'end' }); t.textContent = cfg.fmt(v); svg.appendChild(t);
      });
      // year ticks
      var years = [], seen = {};
      cfg.dates.forEach(function (d, i) { var y = d.slice(0, 4); if (!seen[y] && d.slice(5, 7) === '01') { seen[y] = 1; years.push([+y, i]); } });
      var every = Math.ceil(years.length / Math.max(2, Math.floor((W - m.l - m.r) / 64)));
      every = every <= 1 ? 1 : every <= 2 ? 2 : every <= 5 ? 5 : 10;
      years.forEach(function (yi) {
        if (yi[0] % every) return;
        var t = s('text', { x: X(yi[1]), y: H - 8, 'text-anchor': 'middle' }); t.textContent = yi[0]; svg.appendChild(t);
      });
      svg.appendChild(s('line', { x1: m.l, x2: W - m.r, y1: H - m.b, y2: H - m.b, stroke: cssVar('--axis'), 'stroke-width': 1 }));
      cfg.series.forEach(function (sr, k) {
        var d = '', pen = false;
        sr.values.forEach(function (v, i) {
          if (!isNum(v) || (cfg.log && v <= 0)) { pen = false; return; }
          d += (pen ? 'L' : 'M') + X(i).toFixed(1) + ' ' + Y(v).toFixed(1); pen = true;
        });
        if (cfg.area && k === 0) {
          var base = cfg.zeroTop ? Y(0) : H - m.b;
          var first = sr.values.findIndex(isNum), last = sr.values.length - 1;
          svg.appendChild(s('path', { d: d + 'L' + X(last).toFixed(1) + ' ' + base + 'L' + X(first).toFixed(1) + ' ' + base + 'Z', fill: cssVar('--wash'), stroke: 'none' }));
        }
        svg.appendChild(s('path', { d: d, fill: 'none', stroke: sr.color, 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' }));
      });
      var cross = s('line', { y1: m.t, y2: H - m.b, stroke: cssVar('--axis'), 'stroke-width': 1, visibility: 'hidden' }); svg.appendChild(cross);
      var dots = cfg.series.map(function (sr) {
        var c = s('circle', { r: 4.5, fill: sr.color, stroke: cssVar('--surface-1'), 'stroke-width': 2, visibility: 'hidden' }); svg.appendChild(c); return c;
      });
      var hit = s('rect', { x: m.l, y: m.t, width: W - m.l - m.r, height: H - m.t - m.b, fill: 'transparent' }); svg.appendChild(hit);
      function move(ev) {
        var r = svg.getBoundingClientRect(), px = (ev.clientX - r.left) * (W / r.width);
        var i = Math.max(0, Math.min(n - 1, Math.round((px - m.l) / (W - m.l - m.r) * (n - 1))));
        cross.setAttribute('x1', X(i)); cross.setAttribute('x2', X(i)); cross.setAttribute('visibility', 'visible');
        var rows = [];
        cfg.series.forEach(function (sr, k) {
          var v = sr.values[i];
          if (isNum(v) && (!cfg.log || v > 0)) { dots[k].setAttribute('cx', X(i)); dots[k].setAttribute('cy', Y(v)); dots[k].setAttribute('visibility', 'visible'); rows.push({ name: sr.name, color: sr.color, value: (cfg.tipFmt || cfg.fmt)(v) }); }
          else dots[k].setAttribute('visibility', 'hidden');
        });
        tip.show(monthLabel(cfg.dates[i]), rows, X(i) * (r.width / W), 8);
      }
      hit.addEventListener('pointermove', move);
      hit.addEventListener('pointerleave', function () { cross.setAttribute('visibility', 'hidden'); dots.forEach(function (c) { c.setAttribute('visibility', 'hidden'); }); tip.hide(); });
      plot.insertBefore(svg, plot.firstChild);
    }
    draw();
    onResize(plot, draw);
    return { redraw: draw, cfg: cfg };
  }

  // Grouped bars per category. cfg: {cats, series:[{name,color,values}], fmt}
  function barChart(host, cfg) {
    var plot = h('div', { class: 'plot' }); host.appendChild(plot);
    var tip = tooltip(plot);
    function draw() {
      var old = plot.querySelector('svg'); if (old) plot.removeChild(old);
      var W = Math.max(320, plot.clientWidth), H = cfg.height || 280, m = { l: 52, r: 10, t: 10, b: 26 };
      var svg = s('svg', { viewBox: '0 0 ' + W + ' ' + H, role: 'img', 'aria-label': cfg.label || 'chart' });
      var all = [0]; cfg.series.forEach(function (sr) { sr.values.forEach(function (v) { if (isNum(v)) all.push(v); }); });
      var vmin = Math.min.apply(null, all), vmax = Math.max.apply(null, all);
      var t0 = niceTicks(vmin, vmax, 5), step = t0.length > 1 ? t0[1] - t0[0] : 0.1;
      var lo = Math.floor(vmin / step + 1e-9) * step, hi = Math.ceil(vmax / step - 1e-9) * step, ticks = [];
      for (var q = Math.round(lo / step); q <= Math.round(hi / step); q++) ticks.push(q * step);
      var Y = function (v) { return m.t + (H - m.t - m.b) * (1 - (v - lo) / (hi - lo)); };
      var n = cfg.cats.length, band = (W - m.l - m.r) / n, k = cfg.series.length;
      var bw = Math.max(2, Math.min(24, (band - 6) / k - 2));
      ticks.forEach(function (v) {
        svg.appendChild(s('line', { x1: m.l, x2: W - m.r, y1: Y(v), y2: Y(v), stroke: cssVar(v === 0 ? '--axis' : '--grid'), 'stroke-width': 1 }));
        var t = s('text', { x: m.l - 8, y: Y(v) + 4, 'text-anchor': 'end' }); t.textContent = cfg.fmt(v); svg.appendChild(t);
      });
      var every = Math.ceil(n / Math.max(2, Math.floor((W - m.l - m.r) / 44)));
      var bands = [];
      cfg.cats.forEach(function (c, i) {
        var x0 = m.l + band * i, cx = x0 + band / 2;
        var bg = s('rect', { x: x0, y: m.t, width: band, height: H - m.t - m.b, fill: 'transparent' }); svg.appendChild(bg); bands.push(bg);
        if ((n - 1 - i) % every === 0) { var t = s('text', { x: cx, y: H - 8, 'text-anchor': 'middle' }); t.textContent = c; svg.appendChild(t); }
        cfg.series.forEach(function (sr, j) {
          var v = sr.values[i]; if (!isNum(v)) return;
          var x = cx - (k * bw + (k - 1) * 2) / 2 + j * (bw + 2), y0 = Y(0), y1 = Y(v), r = Math.min(4, bw / 2, Math.abs(y1 - y0));
          var d = v >= 0
            ? 'M' + x + ' ' + y0 + 'V' + (y1 + r) + 'Q' + x + ' ' + y1 + ' ' + (x + r) + ' ' + y1 + 'H' + (x + bw - r) + 'Q' + (x + bw) + ' ' + y1 + ' ' + (x + bw) + ' ' + (y1 + r) + 'V' + y0 + 'Z'
            : 'M' + x + ' ' + y0 + 'V' + (y1 - r) + 'Q' + x + ' ' + y1 + ' ' + (x + r) + ' ' + y1 + 'H' + (x + bw - r) + 'Q' + (x + bw) + ' ' + y1 + ' ' + (x + bw) + ' ' + (y1 - r) + 'V' + y0 + 'Z';
          var bar = s('path', { d: d, fill: sr.color }); bar.style.pointerEvents = 'none'; svg.appendChild(bar);
        });
      });
      bands.forEach(function (bg, i) {
        bg.addEventListener('pointermove', function (ev) {
          bands.forEach(function (b2) { b2.setAttribute('fill', 'transparent'); }); bg.setAttribute('fill', cssVar('--wash'));
          var r = svg.getBoundingClientRect();
          tip.show(String(cfg.cats[i]), cfg.series.map(function (sr) { return { name: sr.name, color: sr.color, value: cfg.fmt2 ? cfg.fmt2(sr.values[i]) : cfg.fmt(sr.values[i]) }; }),
            (m.l + band * (i + 0.5)) * (r.width / W), 8);
        });
        bg.addEventListener('pointerleave', function () { bg.setAttribute('fill', 'transparent'); tip.hide(); });
      });
      plot.insertBefore(svg, plot.firstChild);
    }
    draw();
    onResize(plot, draw);
  }
  function chartCard(title, sub, extra) {
    var head = h('div', { class: 'chart-head' }, h('div', null, h('h2', { text: title }), sub ? h('p', { class: 'sub', text: sub }) : null), extra || null);
    return h('figure', { class: 'chart card' }, head);
  }

  // ------------------------------------------------------------------ shared page pieces
  var byName = {};
  (DATA.models || []).forEach(function (m) { byName[m.name] = m; });
  function modelLink(name, root) {
    var m = byName[name];
    return m && m.has_report ? h('a', { href: (root || '') + 'models/' + m.slug + '.html', text: name }) : h('span', { text: name });
  }
  function staleNote(c) {
    return h('div', { class: 'notice', text: 'The wording on this page is carried over from the ' + c.source + ' and has not been brought up to date. Figures marked as live come from this run.' });
  }

  // ------------------------------------------------------------------ home
  function renderHome() {
    var C = DATA.content, D = byName[DATA.deployed];
    app.appendChild(h('h1', { text: 'Tassall Model Catalog' }));
    app.appendChild(h('p', { class: 'lede', text: C.lede }));
    app.appendChild(staleNote(C));
    var tiles = h('div', { class: 'tiles' });
    C.tiles.forEach(function (t) { tiles.appendChild(h('div', { class: 'tile' }, h('div', { class: 'label', text: t.label }), h('div', { class: 'value', text: t.value }), h('div', { class: 'vs', text: t.note }))); });
    app.appendChild(tiles);

    app.appendChild(h('h2', { class: 'section', text: 'What is trading' }));
    if (D) {
      var card = h('div', { class: 'card' });
      card.appendChild(h('div', { class: 'deploy-head' }, h('span', { class: 'name' }, modelLink(D.name)),
        h('span', { class: 'vec', text: (D.parts || []).map(function (p) { return p.weight; }).join(' / ') }), h('span', { class: 'pill live', text: 'Deployed' })));
      if (D.description) card.appendChild(h('p', { class: 'sub', text: D.description }));
      var rows = (D.parts || []).map(function (p) { var m = byName[p.name] || { name: p.name }; return { m: m, weight: p.weight }; });
      rows.push({ m: D, weight: 100, total: true });
      var cols = [
        { label: 'Component', left: true, get: function (r) { return h('span', null, h('strong', null, modelLink(r.m.name)), h('br'), h('span', { class: 'small', text: (C.trading.components[r.m.name] || '') })); } },
        { label: 'Weight', get: function (r) { return r.weight + '%'; } },
        { label: 'Lookbacks', left: true, get: function (r) { return r.total ? (D.parts || []).map(function (p) { return p.weight; }).join(' / ') : (r.m.lookbacks || ''); } },
        { label: 'CAGR', get: function (r) { return pct(r.m.cagr); } },
        { label: 'Max drawdown', get: function (r) { return pct(r.m.maxdd); } },
        { label: 'Sortino', get: function (r) { return dec(r.m.sortino); } },
        { label: 'UPI', get: function (r) { return dec(r.m.upi); } },
        { label: 'Worst year', get: function (r) { return pct(r.m.worst); } },
        { label: 'Window', left: true, get: function (r) { return (r.m.start || '').slice(0, 4) + '-' + (r.m.end || '').slice(0, 4); } }];
      var t = table(cols, rows);
      var trs = t.querySelectorAll('tbody tr'); trs[trs.length - 1].className = 'total';
      card.appendChild(t);
      card.appendChild(h('p', { class: 'sub', text: 'Live figures from this run. Click a name to open its report.' }));
      C.trading.text.forEach(function (x) { card.appendChild(h('p', { class: 'lede', text: x })); });
      app.appendChild(card);
    }
    app.appendChild(h('h2', { class: 'section', text: 'Explore' }));
    var n = DATA.models.length;
    app.appendChild(h('div', { class: 'linkcards' },
      h('a', { href: 'models.html' }, h('b', { text: 'All models' }), h('span', { text: n + ' models side by side on the main measures, sortable, each linked to its own report.' })),
      h('a', { href: 'families.html' }, h('b', { text: 'Families and arcs' }), h('span', { text: 'How each model family was explored, what was crowned and what was retired.' })),
      h('a', { href: 'faq.html' }, h('b', { text: 'Questions asked and closed' }), h('span', { text: 'Ideas that were tested and settled, with the reason for each.' }))));
  }

  // ------------------------------------------------------------------ families
  function renderFamilies() {
    var C = DATA.content;
    app.appendChild(h('h1', { text: 'Families and arcs' }));
    app.appendChild(h('p', { class: 'lede', text: C.families_intro }));
    app.appendChild(staleNote(C));
    var cols = ['Family', 'Universe', 'When', 'What was explored', 'Configs swept', 'Champion', 'Champion results', 'Outcome'];
    var thead = h('tr', null, cols.map(function (c, i) { return h('th', { class: i === 4 ? null : 'l', text: c }); }));
    var tb = h('tbody');
    C.families.forEach(function (f) {
      if (f.group) { tb.appendChild(h('tr', { class: 'group' }, h('td', { colspan: cols.length, text: f.group }))); return; }
      var m = byName[f.champion], metrics = h('td', { class: 'l' });
      if (m && isNum(m.cagr)) {
        [['CAGR', pct(m.cagr)], ['Max DD', pct(m.maxdd)], ['Sortino', dec(m.sortino)], ['UPI', dec(m.upi)], ['Worst year', pct(m.worst)]].forEach(function (x) { metrics.appendChild(h('span', { class: 'metricline', text: x[0] + ': ' + x[1] })); });
        metrics.appendChild(h('span', { class: 'small', text: 'live, from ' + (m.start || '').slice(0, 4) }));
      } else {
        f.metrics.forEach(function (x) { metrics.appendChild(h('span', { class: 'metricline', text: x })); });
        if (f.metrics.length) metrics.appendChild(h('span', { class: 'small', text: 'as of ' + C.asof }));
      }
      tb.appendChild(h('tr', { class: f.traded ? 'traded' : null },
        h('td', { class: 'wrapcell' }, h('strong', { text: f.family }), h('br'), h('span', { class: 'small', text: f.file })),
        h('td', { class: 'wrapcell', text: f.universe }), h('td', { class: 'wrapcell', text: f.when }), h('td', { class: 'wrapcell', text: f.explored }),
        h('td', { text: f.configs }), h('td', { class: 'wrapcell' }, modelLink(f.champion)), metrics,
        h('td', { class: 'wrapcell' }, f.status ? h('span', { class: 'tag', text: f.status }) : null, h('div', { text: f.outcome }))));
    });
    app.appendChild(h('div', { class: 'card' }, h('div', { class: 'scroll' }, h('table', { class: 'families' }, h('thead', null, thead), tb)),
      h('p', { class: 'sub', text: 'Tinted rows are the families whose champions make up the traded blend.' })));
  }

  // ------------------------------------------------------------------ questions
  function renderFaq() {
    var C = DATA.content;
    app.appendChild(h('h1', { text: 'Questions asked and closed' }));
    app.appendChild(h('p', { class: 'lede', text: 'Ideas that were tested and settled. Each one is closed unless new evidence reopens it.' }));
    app.appendChild(staleNote(C));
    C.questions.forEach(function (q) { app.appendChild(h('div', { class: 'card qa' }, h('h2', { text: q.q }), h('p', { text: q.a }))); });
  }

  // ------------------------------------------------------------------ all models
  var COLS = [
    { key: 'category', label: 'Type', left: true, fmt: function (v) { return v; } },
    { key: 'score', label: 'Score', fmt: int, better: -1 },
    { key: 'cagr', label: 'CAGR', fmt: pct, better: 1 },
    { key: 'maxdd', label: 'Max drawdown', fmt: pct, better: 1 },
    { key: 'sortino', label: 'Sortino', fmt: dec, better: 1 },
    { key: 'upi', label: 'UPI', fmt: dec, better: 1 },
    { key: 'stdev', label: 'Std dev', fmt: pct, better: -1 },
    { key: 'best', label: 'Best year', fmt: pct, better: 1 },
    { key: 'worst', label: 'Worst year', fmt: pct, better: 1 },
    { key: 'sharpe', label: 'Sharpe', fmt: dec, better: 1 },
    { key: 'corr', label: 'Market correlation', fmt: dec },
    { key: 'final', label: 'Growth of $1,000', fmt: money, better: 1 }
  ];
  function renderModels() {
    var models = DATA.models;
    // composite Score, as the Excel summary computes it: sum of the ranks of CAGR, Sortino and UPI across the whole list
    ['cagr', 'sortino', 'upi'].forEach(function (k) {
      models.forEach(function (m) { m['_r' + k] = isNum(m[k]) ? 1 + models.filter(function (o) { return isNum(o[k]) && o[k] > m[k]; }).length : null; });
    });
    models.forEach(function (m) { m.score = m._rcagr && m._rsortino && m._rupi ? m._rcagr + m._rsortino + m._rupi : null; });
    // heat position per column: rank within the whole list, so a filter never repaints a model
    COLS.forEach(function (c) {
      if (!c.better) return;
      var vals = models.map(function (m) { return m[c.key]; }).filter(isNum).sort(function (a, b) { return a - b; });
      models.forEach(function (m) {
        var v = m[c.key]; if (!isNum(v) || vals.length < 2) { m['_h' + c.key] = null; return; }
        var below = vals.filter(function (x) { return x < v; }).length, same = vals.filter(function (x) { return x === v; }).length;
        m['_h' + c.key] = ((below + (same - 1) / 2) / (vals.length - 1) * 2 - 1) * c.better;
      });
    });
    var cats = []; models.forEach(function (m) { if (cats.indexOf(m.category) < 0) cats.push(m.category); });
    var state = { cat: 'All', q: '', sort: 'score', dir: 1 };
    var starts = {}; models.forEach(function (m) { starts[(m.start || '').slice(0, 4)] = 1; });
    var basis = Object.keys(starts).length > 1
      ? 'Start dates differ by model in this run (' + Object.keys(starts).sort().join(', ') + '), so compare rows with care.'
      : 'Every model runs from ' + Object.keys(starts)[0] + ', so the rows compare directly.';
    app.appendChild(h('h1', { text: 'All models' }));
    app.appendChild(h('p', { class: 'lede', text: models.length + ' models, each starting with $1,000. ' + basis + ' Score is the sum of each model\'s ranks on CAGR, Sortino and UPI; lower is better. Click a column to sort and a name to open its report.' }));
    var chips = h('div', { class: 'filters' });
    function chip(name) {
      var n = name === 'All' ? models.length : models.filter(function (m) { return m.category === name; }).length;
      var b = h('button', { class: 'chip', type: 'button', 'aria-pressed': String(state.cat === name), on: { click: function () { state.cat = name; paint(); } } }, name, h('span', { class: 'n', text: String(n) }));
      b._name = name; return b;
    }
    chips.appendChild(chip('All')); cats.forEach(function (c) { chips.appendChild(chip(c)); });
    var search = h('input', { class: 'search', type: 'search', placeholder: 'Find a model', 'aria-label': 'Find a model', on: { input: function () { state.q = search.value.toLowerCase(); paint(); } } });
    chips.appendChild(search);
    app.appendChild(chips);
    var card = h('div', { class: 'card' }), wrap = h('div', { class: 'scroll' }), tbl = h('table', { class: 'master' }), thead = h('thead'), tbody = h('tbody');
    var hr = h('tr');
    function th(label, key, left) {
      var arrow = h('span', { class: 'arrow' });
      var e = h('th', { class: left ? 'l' : null, tabindex: '0', on: { click: function () { sortBy(key); }, keydown: function (ev) { if (ev.key === 'Enter') sortBy(key); } } }, label, ' ', arrow);
      e._key = key; e._arrow = arrow; return e;
    }
    hr.appendChild(th('Model', 'name', true));
    COLS.forEach(function (c) { hr.appendChild(th(c.label, c.key, c.left)); });
    thead.appendChild(hr); tbl.appendChild(thead); tbl.appendChild(tbody); wrap.appendChild(tbl); card.appendChild(wrap);
    card.appendChild(scaleLegend('Worse than most of the list', 'Better than most (by rank in each column)'));
    app.appendChild(card);
    if (DATA.errors && DATA.errors.length) {
      app.appendChild(h('p', { class: 'sub', text: 'Not shown, because the run failed for them: ' + DATA.errors.map(function (e) { return e.model; }).join(', ') + '.' }));
    }
    function sortBy(key) {
      if (state.sort === key) state.dir = -state.dir;
      else { state.sort = key; var c = COLS.filter(function (x) { return x.key === key; })[0]; state.dir = c && c.better === 1 ? -1 : 1; }
      paint();
    }
    function paint() {
      Array.prototype.forEach.call(chips.querySelectorAll('.chip'), function (b) { b.setAttribute('aria-pressed', String(b._name === state.cat)); });
      Array.prototype.forEach.call(hr.children, function (e) { e._arrow.textContent = e._key === state.sort ? (state.dir > 0 ? '▲' : '▼') : ''; e.setAttribute('aria-sort', e._key === state.sort ? (state.dir > 0 ? 'ascending' : 'descending') : 'none'); });
      var rows = models.filter(function (m) { return (state.cat === 'All' || m.category === state.cat) && (!state.q || (m.name + ' ' + m.notes).toLowerCase().indexOf(state.q) >= 0); });
      rows.sort(function (a, b) {
        var x = a[state.sort], y = b[state.sort];
        if (x === null || x === undefined || x === '') return 1;
        if (y === null || y === undefined || y === '') return -1;
        return (typeof x === 'string' ? x.localeCompare(y) : x - y) * state.dir;
      });
      tbody.textContent = '';
      rows.forEach(function (m) {
        var tr = h('tr');
        tr.appendChild(h('td', { class: 'name' }, modelLink(m.name), m.notes ? h('span', { class: 'n2', title: m.notes, text: m.notes }) : null));
        COLS.forEach(function (c) {
          var td = h('td', { class: (c.left ? 'l' : '') + (c.better ? ' heat' : ''), text: c.fmt(m[c.key]) });
          if (c.better && isNum(m['_h' + c.key])) td.style.background = heat(m['_h' + c.key]);
          tr.appendChild(td);
        });
        tbody.appendChild(tr);
      });
    }
    paint();
  }

  // ------------------------------------------------------------------ model report (tabbed)
  function renderModel() {
    var M = DATA.meta, R = DATA.results, P = R.model.periods, B = R.bench ? R.bench.periods : [];
    var sum = R.model.summary[0] || {}, bsum = R.model.summary[1] || {};
    var bname = R.benchmark || 'Benchmark', self = M.name === bname;
    var C1 = cssVar('--series-1'), C2 = cssVar('--series-2');
    var ppy = R.model.period_label === 'Weekly' ? 52 : 12, unit = ppy === 52 ? 'week' : 'month';
    var param = function (k) { var p = R.params.filter(function (x) { return x.key === k; })[0]; return p ? p.value : null; };
    var dates = P.map(function (p) { return p.d; });
    var bmap = {}; B.forEach(function (p) { bmap[p.d] = p; });
    var init = sum['Initial Balance'] || 1000;
    var bal = P.map(function (p) { return p.bal; }), bbal = dates.map(function (d) { return bmap[d] ? bmap[d].bal : null; });
    var A = R.model.annual, BA = {}; (R.bench ? R.bench.annual : []).forEach(function (a) { BA[a.Year] = a; });
    function pair(a, b) { return self ? [a] : [a, b]; }

    // header above the tabs
    app.appendChild(h('a', { class: 'crumb', href: '../models.html', text: '← All models' }));
    app.appendChild(h('h1', { text: M.name }));
    if (param('Description')) app.appendChild(h('p', { class: 'lede', text: param('Description') }));
    var years = P.length / ppy;
    app.appendChild(h('div', { class: 'meta' },
      h('span', { class: 'tag solid', text: M.category }), h('span', { class: 'tag', text: M.strategy }),
      h('span', { class: 'tag', text: monthLabel(sum['Start Date']) + ' to ' + monthLabel(sum['End Date']) + (years ? ' (' + years.toFixed(1) + ' years)' : '') }),
      self ? null : h('span', { class: 'tag', text: 'Compared with ' + bname }),
      M.source ? h('span', { class: 'tag', text: 'Data: ' + M.source }) : null));
    if (M.notes) app.appendChild(h('p', { class: 'sub', text: M.notes }));

    // ---- panel builders
    function growthCard(height) {
      var grow = chartCard('Portfolio growth', 'Value of ' + money(init) + ' over time');
      var toggle = h('div', { class: 'seg' });
      var cfg = { dates: dates, fmt: money, log: true, height: height, series: pair({ name: M.name, color: C1, values: bal }, { name: bname, color: C2, values: bbal }), label: 'Portfolio growth' };
      grow.firstChild.appendChild(toggle); grow.appendChild(legend(cfg.series));
      var chart = lineChart(grow, cfg);
      ['Log scale', 'Linear'].forEach(function (name, i) {
        toggle.appendChild(h('button', { type: 'button', 'aria-pressed': String(i === 0), text: name, on: { click: function () {
          cfg.log = i === 0; Array.prototype.forEach.call(toggle.children, function (b, j) { b.setAttribute('aria-pressed', String(i === j)); }); chart.redraw();
        } } }));
      });
      return grow;
    }
    function annualCard() {
      var ann = chartCard('Annual returns', self ? null : 'Each year against ' + bname);
      var ser = pair({ name: M.name, color: C1, values: A.map(function (a) { return a.Return; }) }, { name: bname, color: C2, values: A.map(function (a) { return BA[a.Year] ? BA[a.Year].Return : null; }) });
      ann.appendChild(legend(ser, true));
      barChart(ann, { cats: A.map(function (a) { return a.Year; }), series: ser, fmt: function (v) { return pct(v, 0); }, fmt2: pct, label: 'Annual returns' });
      return ann;
    }
    function annualTable() {
      return table([
        { label: 'Year', left: true, get: function (a) { return a.Year; } },
        { label: 'Inflation', get: function (a) { return pct(a.Inflation); } },
        { label: M.name, get: function (a) { return pct(a.Return); } },
        { label: 'Year-end value', get: function (a) { return money(a.Balance); } }].concat(self ? [] : [
        { label: bname, get: function (a) { return BA[a.Year] ? pct(BA[a.Year].Return) : ''; } },
        { label: bname + ' value', get: function (a) { return BA[a.Year] ? money(BA[a.Year].Balance) : ''; } },
        { label: 'Difference', get: function (a) { return pct(a['Active Return']); } }]), A.slice().reverse());
    }
    function standsCard() {
      if (DATA.parts && DATA.parts.length) {
        var card = h('div', { class: 'card' }, h('h2', { text: 'What it holds' }),
          h('p', { class: 'sub', text: 'A fixed blend of other models' + (DATA.rebalance ? ', rebalanced ' + ({ QE: 'quarterly', ME: 'monthly', YE: 'yearly' }[DATA.rebalance] || DATA.rebalance) : '') + '.' }));
        var bar = h('div', { class: 'parts' }), lg = h('div', { class: 'legend' });
        DATA.parts.forEach(function (p, i) {
          var color = cssVar('--series-' + (i % 6 + 1)), seg = h('span', { title: p.name + ' ' + (p.weight || '') + '%', text: p.weight >= 8 ? p.weight + '%' : '' });
          seg.style.background = color; seg.style.flex = (p.weight || 1) + ' 0 0'; if (i === 3) seg.style.color = '#0b0b0b';
          bar.appendChild(seg);
          var sw = h('span', { class: 'sw box' }); sw.style.background = color;
          lg.appendChild(h('span', { class: 'k' }, sw, p.link ? h('a', { href: p.link, text: p.name }) : p.name, p.weight < 8 ? ' ' + p.weight + '%' : null));
        });
        card.appendChild(bar); card.appendChild(lg); return card;
      }
      if (!R.signal) return null;
      var open = R.trades.filter(function (t) { return t.end === 'open'; })[0];
      var sc = h('div', { class: 'card' }, h('h2', { text: 'Where it stands now' }),
        h('p', { class: 'sub', text: R.signal.title.replace('Current Model Signal - ', '') + '. ' + (R.trade_note ? R.trade_note.charAt(0).toUpperCase() + R.trade_note.slice(1) + '.' : '') }));
      if (open) sc.appendChild(h('div', { class: 'signal', text: 'Holding ' + open.asset + ' (' + open.poss + ') since ' + monthLabel(open.start) }));
      if (R.signal.next) sc.appendChild(h('div', { class: 'sub', text: 'Signal for next ' + unit + ': ' + R.signal.next }));
      sc.appendChild(details('Show the scores behind the signal', function () {
        var cols = h('div', { class: 'cols' });
        R.signal.tables.forEach(function (t) {
          var rows = t.rows.length > 10 ? t.rows.slice(0, 10) : t.rows;
          cols.appendChild(h('div', null, h('h3', { text: t.name + (t.rows.length > 10 ? ' (top 10 of ' + t.rows.length + ')' : '') }),
            table([{ label: 'Asset', left: true, get: function (r) { return r[0]; } }, { label: 'Score', get: function (r) { return dec(r[1], 2); } }], rows)));
        });
        var wt = param('LBP Weighting');
        return h('div', null, cols, wt ? h('p', { class: 'sub', text: 'Scores are listed best first. This model ranks by ' + (wt === 'RANK' ? 'rank, so lower is better.' : 'return, so higher is better.') }) : null);
      }));
      return sc;
    }

    var TABS = [];
    TABS.push({ id: 'summary', label: 'Summary', build: function (el) {
      var tiles = h('div', { class: 'tiles' });
      [['CAGR', 'CAGR', pct], ['Max drawdown', 'Max Drawdown', pct], ['Sortino', 'Sortino', dec], ['UPI', 'UPI', dec], ['Worst year', 'Worst Year', pct], ['Final balance', 'Final Balance', money]].forEach(function (t) {
        tiles.appendChild(h('div', { class: 'tile' }, h('div', { class: 'label', text: t[0] }), h('div', { class: 'value', text: t[2](sum[t[1]]) }), self ? null : h('div', { class: 'vs', text: bname + ' ' + t[2](bsum[t[1]]) })));
      });
      el.appendChild(tiles);
      var st = standsCard(); if (st) el.appendChild(st);
      var rows = pair(sum, bsum);
      el.appendChild(h('div', { class: 'card' }, h('h2', { text: 'Performance summary' }), table([
        { label: 'Portfolio', left: true, get: function (r) { return r.Name; } },
        { label: 'Initial balance', get: function (r) { return money(r['Initial Balance']); } },
        { label: 'Final balance', get: function (r) { return money(r['Final Balance']); } },
        { label: 'CAGR', get: function (r) { return pct(r.CAGR, 2); } },
        { label: 'Std dev', get: function (r) { return pct(r['Std Dev'], 2); } },
        { label: 'Best year', get: function (r) { return pct(r['Best Year'], 2); } },
        { label: 'Worst year', get: function (r) { return pct(r['Worst Year'], 2); } },
        { label: 'Max drawdown', get: function (r) { return pct(r['Max Drawdown'], 2); } },
        { label: 'Sharpe', get: function (r) { return dec(r.Sharpe); } },
        { label: 'Sortino', get: function (r) { return dec(r.Sortino); } },
        { label: 'UPI', get: function (r) { return dec(r.UPI); } },
        { label: 'Market correlation', get: function (r) { return dec(r['Market Correlation']); } }], rows)));
      el.appendChild(growthCard(340));
      if (A.length) el.appendChild(annualCard());
    } });
    if (!self && A.length) TABS.push({ id: 'active', label: 'Active Returns', build: function (el) {
      var act = chartCard('Annual active return', M.name + ' minus ' + bname + ', year by year');
      barChart(act, { cats: A.map(function (a) { return a.Year; }), series: [{ name: 'Active return', color: C1, values: A.map(function (a) { return a['Active Return']; }) }], fmt: function (v) { return pct(v, 0); }, fmt2: pct, label: 'Annual active return' });
      el.appendChild(act);
      var cum = 0, run = P.map(function (p) { cum += isNum(p.act) ? p.act : 0; return cum; });
      var c = chartCard('Running total of active return', 'Sum of each ' + unit + '\'s return minus ' + bname + '\'s. Rising means ahead of the benchmark.');
      lineChart(c, { dates: dates, fmt: function (v) { return pct(v, 0); }, tipFmt: pct, series: [{ name: 'Active return, summed', color: C1, values: run }], fromZero: true, label: 'Active return' });
      el.appendChild(c);
      var up = { n: 0, above: 0, sum: 0 }, dn = { n: 0, above: 0, sum: 0 };
      P.forEach(function (p) { var b = bmap[p.d]; if (!b || !isNum(b.r) || !isNum(p.act)) return; var g = b.r >= 0 ? up : dn; g.n++; g.sum += p.act; if (p.act > 0) g.above++; });
      el.appendChild(h('div', { class: 'card' }, h('h2', { text: 'Up and down markets' }), h('p', { class: 'sub', text: 'How the model did in ' + unit + 's when ' + bname + ' rose and when it fell. Worked out in this page from the ' + unit + 'ly returns.' }),
        table([
          { label: 'Market', left: true, get: function (r) { return r[0]; } },
          { label: unit.charAt(0).toUpperCase() + unit.slice(1) + 's', get: function (r) { return int(r[1].n); } },
          { label: 'Model ahead', get: function (r) { return int(r[1].above); } },
          { label: 'Share ahead', get: function (r) { return r[1].n ? pct(r[1].above / r[1].n, 0) : ''; } },
          { label: 'Average active return', get: function (r) { return r[1].n ? pct(r[1].sum / r[1].n, 2) : ''; } }],
          [[bname + ' up', up], [bname + ' down', dn], ['All', { n: up.n + dn.n, above: up.above + dn.above, sum: up.sum + dn.sum }]])));
    } });
    TABS.push({ id: 'metrics', label: 'Metrics', build: function (el) {
      function fmtMetric(name, v) {
        if (!isNum(v)) return v === null || v === undefined ? '' : String(v);
        if (/Balance/.test(name)) return money(v);
        if (/^(Best|Worst) Year$/.test(name)) return String(Math.round(v));
        if (/Count|Number|Periods|Duration/.test(name)) return int(v);
        if (/Ratio|Beta|R Squared|Correlation|Performance Index|Turnover/.test(name)) return dec(v, 2);
        return pct(v, Math.abs(v) < 0.1 ? 2 : 1);
      }
      var mrows = [], g = null;
      R.metrics.forEach(function (x) { if (x.group !== g) { g = x.group; mrows.push({ __group: g }); } mrows.push(x); });
      var unis = R.holdings.filter(function (x) { return !x.asset; });
      if (unis.length) {
        var perf = { Offensive: (R.offensive || [])[0], Defensive: (R.defensive || [])[0] };
        el.appendChild(h('div', { class: 'card' }, h('h2', { text: 'Offense and defense' }), h('p', { class: 'sub', text: 'How often the model was in each stance, and what each stance earned while held.' }),
          table([
            { label: 'Stance', left: true, get: function (x) { return x.universe; } },
            { label: 'Share of time', get: function (x) { return pct(x.share); } },
            { label: 'Periods held', get: function (x) { return int(x.periods); } },
            { label: 'Average return', get: function (x) { return pct(x.avg, 2); } },
            { label: 'Average gain', get: function (x) { return pct(x.gain, 2); } },
            { label: 'Average loss', get: function (x) { return pct(x.loss, 2); } },
            { label: 'If always held: CAGR', get: function (x) { return perf[x.universe] ? pct(perf[x.universe].CAGR) : ''; } },
            { label: 'If always held: max drawdown', get: function (x) { return perf[x.universe] ? pct(perf[x.universe]['Max Drawdown']) : ''; } }], unis)));
      }
      el.appendChild(h('div', { class: 'card' }, h('h2', { text: 'Risk and return metrics' }), table([
        { label: 'Metric', left: true, get: function (x) { return x.name; } },
        { label: M.name, get: function (x) { return fmtMetric(x.name, x.model); } }].concat(self ? [] : [
        { label: bname, get: function (x) { return fmtMetric(x.name, x.bench); } }]), mrows)));
    } });
    if (A.length) TABS.push({ id: 'annual', label: 'Annual Returns', build: function (el) {
      el.appendChild(annualCard());
      el.appendChild(h('div', { class: 'card' }, h('h2', { text: 'Annual returns table' }), annualTable()));
    } });
    TABS.push({ id: 'monthly', label: 'Monthly Returns', build: function (el) {
      var by = {}, peak = [];
      P.forEach(function (p) { var y = p.d.slice(0, 4), m = +p.d.slice(5, 7) - 1; by[y] = by[y] || []; by[y][m] = ((by[y][m] === undefined ? 1 : by[y][m] + 1) * (1 + p.r)) - 1; });
      Object.keys(by).forEach(function (y) { by[y].forEach(function (v) { if (isNum(v)) peak.push(Math.abs(v)); }); });
      peak.sort(function (a, b) { return a - b; });
      var cap = Math.max(0.02, peak[Math.floor(peak.length * 0.95)] || 0.1);
      var grid = h('div', { class: 'card' }, h('h2', { text: 'Monthly returns' }), h('p', { class: 'sub', text: 'Each cell is one month, in percent. The last column is the full year.' }));
      var t = h('table', { class: 'heatgrid' }), yrMap = {}; A.forEach(function (a) { yrMap[a.Year] = a.Return; });
      t.appendChild(h('thead', null, h('tr', null, [h('th', { class: 'yr', text: 'Year' })].concat(MONTHS.map(function (m) { return h('th', { text: m }); })).concat([h('th', { text: 'Year' })]))));
      var tb = h('tbody');
      Object.keys(by).sort().reverse().forEach(function (y) {
        var tr = h('tr', null, h('td', { class: 'yr', text: y }));
        for (var m = 0; m < 12; m++) {
          var v = by[y][m], td = h('td', { class: 'heat', text: isNum(v) ? (v * 100).toFixed(1) : '' });
          if (isNum(v)) { td.style.background = heat(v / cap); td.title = MONTHS[m] + ' ' + y + ': ' + pct(v, 2); }
          tr.appendChild(td);
        }
        var yv = isNum(yrMap[y]) ? yrMap[y] : by[y].reduce(function (acc, v) { return isNum(v) ? acc * (1 + v) : acc; }, 1) - 1;
        var tot = h('td', { class: 'heat tot', text: (yv * 100).toFixed(1) }); tot.style.background = heat(yv / (cap * 4)); tr.appendChild(tot);
        tb.appendChild(tr);
      });
      t.appendChild(tb); grid.appendChild(h('div', { class: 'scroll' }, t));
      grid.appendChild(scaleLegend('Loss of ' + pct(cap, 0) + ' or more', 'Gain of ' + pct(cap, 0) + ' or more'));
      el.appendChild(grid);
      el.appendChild(h('div', { class: 'card' }, h('h2', { text: R.model.period_label + ' returns table' }), details('Show all ' + P.length + ' rows, newest first', function () {
        return table([
          { label: 'Period end', left: true, get: function (p) { return p.d; } },
          { label: 'Stance', left: true, get: function (p) { return p.poss || ''; } },
          { label: 'Held', left: true, get: function (p) { return p.tk || ''; } },
          { label: 'Return', get: function (p) { return pct(p.r, 2); } },
          { label: 'Value', get: function (p) { return money(p.bal); } },
          { label: 'Drawdown', get: function (p) { return pct(p.dd, 2); } }].concat(self ? [] : [
          { label: bname, get: function (p) { return bmap[p.d] ? pct(bmap[p.d].r, 2) : ''; } },
          { label: 'Difference', get: function (p) { return pct(p.act, 2); } }]), P.slice().reverse());
      })));
    } });
    // worst drawdown episodes, worked out from the value series
    function episodes(values) {
      var out = [], peak = init, peakI = -1, cur = null;
      values.forEach(function (v, i) {
        if (!isNum(v)) return;
        if (v >= peak) { if (cur) { cur.rec = i; out.push(cur); cur = null; } peak = v; peakI = i; return; }
        if (!cur) cur = { start: peakI + 1, trough: i, depth: v / peak - 1, rec: null };
        if (v / peak - 1 < cur.depth) { cur.depth = v / peak - 1; cur.trough = i; }
      });
      if (cur) out.push(cur);
      return out.sort(function (a, b) { return a.depth - b.depth; }).slice(0, 10);
    }
    function span(n) { if (!isNum(n)) return ''; if (ppy === 52) return n + ' weeks'; var y = Math.floor(n / 12), m = n % 12; return (y ? y + (y > 1 ? ' years ' : ' year ') : '') + (m || !y ? m + (m === 1 ? ' month' : ' months') : ''); }
    function ddTable(name, values) {
      var eps = episodes(values).map(function (e, i) { e.rank = i + 1; return e; });
      return h('div', { class: 'card' }, h('h2', { text: 'Worst drawdowns for ' + name }), table([
        { label: 'Rank', left: true, get: function (e) { return e.rank; } },
        { label: 'Start', left: true, get: function (e) { return monthLabel(dates[e.start]); } },
        { label: 'Low point', left: true, get: function (e) { return monthLabel(dates[e.trough]); } },
        { label: 'Length', left: true, get: function (e) { return span(e.trough - e.start + 1); } },
        { label: 'Recovered by', left: true, get: function (e) { return e.rec === null ? 'not yet' : monthLabel(dates[e.rec]); } },
        { label: 'Recovery time', left: true, get: function (e) { return e.rec === null ? '' : span(e.rec - e.trough); } },
        { label: 'Underwater', left: true, get: function (e) { return span((e.rec === null ? dates.length - 1 : e.rec) - e.start + 1); } },
        { label: 'Drawdown', get: function (e) { return pct(e.depth, 2); } }], eps));
    }
    TABS.push({ id: 'drawdowns', label: 'Drawdowns', build: function (el) {
      var dd = chartCard('Drawdown', 'Fall from the highest value reached so far');
      var ser = pair({ name: M.name, color: C1, values: P.map(function (p) { return p.dd; }) }, { name: bname, color: C2, values: dates.map(function (d) { return bmap[d] ? bmap[d].dd : null; }) });
      dd.appendChild(legend(ser));
      lineChart(dd, { dates: dates, fmt: function (v) { return pct(v, 0); }, tipFmt: pct, series: ser, zeroTop: true, area: true, height: 340, label: 'Drawdown' });
      el.appendChild(dd);
      el.appendChild(ddTable(M.name, bal));
      if (!self) el.appendChild(ddTable(bname, bbal));
      el.appendChild(h('p', { class: 'sub', text: 'The drawdown tables are worked out in this page from the ' + unit + '-end values; the Excel report does not carry them yet.' }));
    } });
    TABS.push({ id: 'rolling', label: 'Rolling Returns', build: function (el) {
      function roll(values, n) { return values.map(function (v, i) { var from = i - n < 0 ? (i - n === -1 ? init : null) : values[i - n]; return isNum(v) && isNum(from) && from > 0 ? Math.pow(v / from, ppy / n) - 1 : null; }); }
      function stat(arr) { var x = arr.filter(isNum); if (!x.length) return null; return { avg: x.reduce(function (a, b) { return a + b; }, 0) / x.length, hi: Math.max.apply(null, x), lo: Math.min.apply(null, x) }; }
      var rows = [1, 3, 5, 7, 10].filter(function (y) { return y * ppy < P.length; }).map(function (y) { return { y: y, m: stat(roll(bal, y * ppy)), b: self ? null : stat(roll(bbal, y * ppy)) }; });
      var f = function (s2, k) { return s2 ? pct(s2[k], 2) : ''; };
      el.appendChild(h('div', { class: 'card' }, h('h2', { text: 'Rolling returns summary' }), h('p', { class: 'sub', text: 'Annualized return over every stretch of the given length.' }), table([
        { label: 'Roll period', left: true, get: function (r) { return r.y + (r.y > 1 ? ' years' : ' year'); } },
        { label: M.name + ' average', get: function (r) { return f(r.m, 'avg'); } },
        { label: 'High', get: function (r) { return f(r.m, 'hi'); } },
        { label: 'Low', get: function (r) { return f(r.m, 'lo'); } }].concat(self ? [] : [
        { label: bname + ' average', get: function (r) { return f(r.b, 'avg'); } },
        { label: 'High', get: function (r) { return f(r.b, 'hi'); } },
        { label: 'Low', get: function (r) { return f(r.b, 'lo'); } }]), rows)));
      [3, 5].forEach(function (y) {
        if (y * ppy >= P.length) return;
        var c = chartCard('Annualized rolling return - ' + y + ' years', 'Each point is the return per year over the ' + y + ' years ending there');
        var ser = pair({ name: M.name, color: C1, values: roll(bal, y * ppy) }, { name: bname, color: C2, values: roll(bbal, y * ppy) });
        c.appendChild(legend(ser));
        lineChart(c, { dates: dates, fmt: function (v) { return pct(v, 0); }, tipFmt: pct, series: ser, fromZero: true, label: 'Rolling return' });
        el.appendChild(c);
      });
      el.appendChild(h('p', { class: 'sub', text: 'Rolling returns are worked out in this page from the ' + unit + '-end values; the Excel report does not carry them yet.' }));
    } });
    var assets = R.holdings.filter(function (x) { return x.asset; });
    if (R.trades.length || assets.length) TABS.push({ id: 'trades', label: 'Model Trades', build: function (el) {
      if (assets.length) {
        var hc = h('div', { class: 'card' }, h('h2', { text: 'What it held' }), h('p', { class: 'sub', text: assets.length + ' assets held at some point, most-held first.' }));
        var hcols = [
          { label: 'Asset', left: true, get: function (x) { return x.asset; } },
          { label: 'Role', left: true, get: function (x) { return x.universe; } },
          { label: 'Share of time', left: true, get: function (x) { var m = h('span', { class: 'meter' }), b = h('b'); b.style.width = Math.max(2, x.share / assets[0].share * 100) + '%'; m.appendChild(b); return h('span', null, m, pct(x.share)); } },
          { label: 'Periods held', get: function (x) { return int(x.periods); } },
          { label: 'Average return', get: function (x) { return pct(x.avg, 2); } },
          { label: 'Average gain', get: function (x) { return pct(x.gain, 2); } },
          { label: 'Average loss', get: function (x) { return pct(x.loss, 2); } }];
        assets.sort(function (a, b) { return b.share - a.share; });
        hc.appendChild(table(hcols, assets.slice(0, 12)));
        if (assets.length > 12) hc.appendChild(details('Show all ' + assets.length + ' assets', function () { return table(hcols, assets.slice(12)); }));
        el.appendChild(hc);
      }
      if (R.trades.length) el.appendChild(h('div', { class: 'card' }, h('h2', { text: 'Model trades' }), h('p', { class: 'sub', text: R.trades.length + ' holdings, newest first.' + (R.trade_note ? ' The open one is ' + R.trade_note + '.' : '') }), table([
        { label: '#', left: true, get: function (t) { return t.n; } },
        { label: 'Start', left: true, get: function (t) { return t.start; } },
        { label: 'End', left: true, get: function (t) { return t.end; } },
        { label: 'Periods', get: function (t) { return int(t.dur); } },
        { label: 'Stance', left: true, get: function (t) { return t.poss; } },
        { label: 'Asset', left: true, get: function (t) { return t.asset; } },
        { label: 'Return', get: function (t) { return pct(t.ret, 2); } },
        { label: bname, get: function (t) { return pct(t.bench, 2); } },
        { label: 'Excess return', get: function (t) { return pct(t.excess, 2); } }], R.trades.slice().reverse())));
    } });
    TABS.push({ id: 'settings', label: 'Settings', build: function (el) {
      var prow = [], pg = null;
      R.params.forEach(function (x) { if (x.group !== pg) { pg = x.group; prow.push({ __group: pg }); } prow.push(x); });
      el.appendChild(h('div', { class: 'card' }, h('h2', { text: 'Model settings' }), table([
        { label: 'Setting', left: true, get: function (x) { return x.key; } },
        { label: 'Value', left: true, get: function (x) { var n = x.value.split(', ').length; return x.value.length > 260 ? x.value.slice(0, 200) + ' ... (' + n + ' in all)' : x.value; } }], prow, 'kv')));
    } });

    // ---- tab strip; each panel is built the first time it is shown, so charts get a real width
    var strip = h('div', { class: 'tabs', role: 'tablist' }), panels = {};
    TABS.forEach(function (t) {
      t.button = h('button', { type: 'button', role: 'tab', id: 'tab-' + t.id, 'aria-controls': 'panel-' + t.id, text: t.label, on: { click: function () { show(t.id, true); } } });
      strip.appendChild(t.button);
      panels[t.id] = h('div', { class: 'panel', role: 'tabpanel', id: 'panel-' + t.id, 'aria-labelledby': 'tab-' + t.id, hidden: '' });
    });
    app.appendChild(strip);
    TABS.forEach(function (t) { app.appendChild(panels[t.id]); });
    function show(id, push) {
      var t = TABS.filter(function (x) { return x.id === id; })[0] || TABS[0];
      TABS.forEach(function (x) { var on = x === t; x.button.setAttribute('aria-selected', String(on)); x.button.tabIndex = on ? 0 : -1; if (on) panels[x.id].removeAttribute('hidden'); else panels[x.id].setAttribute('hidden', ''); });
      if (!t.built) { t.built = true; t.build(panels[t.id]); }
      if (push && location.hash !== '#' + t.id) history.replaceState(null, '', '#' + t.id);
    }
    strip.addEventListener('keydown', function (ev) {
      if (ev.key !== 'ArrowRight' && ev.key !== 'ArrowLeft') return;
      var i = TABS.map(function (x) { return x.button; }).indexOf(document.activeElement); if (i < 0) return;
      var n = TABS[(i + (ev.key === 'ArrowRight' ? 1 : TABS.length - 1)) % TABS.length]; n.button.focus(); show(n.id, true);
    });
    window.addEventListener('hashchange', function () { show(location.hash.slice(1)); });
    show(location.hash.slice(1) || 'summary');
  }

  ({ home: renderHome, models: renderModels, families: renderFamilies, faq: renderFaq, model: renderModel }[DATA.kind] || renderModels)();
})();
