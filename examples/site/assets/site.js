/* Static Tassall reports. Plain DOM and SVG. */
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
  function apportionDollars(targets, invest) {
    const dollars = targets.map(Math.floor);
    const remaining = invest - dollars.reduce((sum, value) => sum + value, 0);
    const order = targets.map((value, index) => ({ index, fraction: value - dollars[index] }));
    order.sort((a, b) => b.fraction - a.fraction || a.index - b.index);
    for (const row of order.slice(0, remaining)) dollars[row.index]++;
    return dollars;
  }

  function calculatorFigures(funds, balances, cashText, cashTargetText, rebalance) {
    const limit = 100000000;
    function read(text) {
      const cleaned = text.replace(/[$,\s]/g, '');
      const number = Number(cleaned);
      const bad = !Number.isFinite(number) || number < 0;
      const value = bad ? 0 : Math.round(number);
      return { value, blank: !cleaned, bad, oversized: value > limit };
    }
    const dollars = value => value.toLocaleString('en-US');
    const percent = value => (value * 100).toFixed(1) + '%';
    const signed = value => (value > 0 ? '+' : '') + dollars(value);
    const cash = read(cashText), requested = read(cashTargetText);
    const amounts = balances.map(read);
    const inputs = [cash, requested, ...amounts];
    const held = amounts.reduce((sum, a) => sum + a.value, 0);
    const total = cash.value + held;
    const cashTarget = requested.blank ? cash.value : requested.value;
    const invest = total - cashTarget;
    const typed = inputs.some(a => !a.blank);
    const bad = inputs.some(a => a.bad);
    const oversized = total > limit || inputs.some(a => a.oversized);
    const showBalances = typed && !bad && !oversized;
    let problem = '';
    if (bad) problem = 'Enter amounts as plain dollar figures.';
    else if (oversized) problem = 'Amounts above $100,000,000 are not supported.';
    else if (cashTarget > total) problem = 'The cash target is more than the total.';
    else if (typed && !rebalance && !held) problem = 'There are no fund balances to carry forward. Tick the box to split the total by the target weights.';
    const valid = typed && !problem;
    let targets = [];
    if (valid) {
      let raw;
      if (rebalance) {
        raw = funds.map(f => invest * f.target);
      } else {
        const moved = new Map(funds.map(f => [f.name, 0]));
        funds.forEach((f, i) => {
          for (const [dest, share] of f.moves) {
            moved.set(dest, moved.get(dest) + amounts[i].value * share);
          }
        });
        raw = funds.map(f => (invest / held) * moved.get(f.name));
      }
      targets = apportionDollars(raw, invest);
    }
    const sales = [], buys = [];
    const rows = funds.map((fund, i) => {
      const balance = amounts[i].value, target = targets[i];
      const change = valid ? target - balance : 0;
      if (change < 0) {
        const amount = '$' + dollars(-change);
        sales.push(target ? 'Sell ' + amount + ' of ' + fund.name : 'Sell all of ' + fund.name + ' (' + amount + ')');
      } else if (change > 0) {
        buys.push('Buy $' + dollars(change) + ' of ' + fund.name);
      }
      const goal = rebalance ? fund.target : (valid && invest ? target / invest : 0);
      return { name: fund.name, balance: dollars(balance),
        actual: showBalances && balance ? percent(balance / held) : '',
        expected: fund.expected == null ? '' : percent(fund.expected),
        target: valid ? dollars(target) : '', goal: goal ? percent(goal) : '',
        change: valid ? signed(change) : '' };
    });
    const steps = sales.slice();
    if (sales.length && buys.length) steps.push(sales.length === 1 ? 'Wait for the sale to clear' : 'Wait for the sales to clear');
    steps.push(...buys);
    return { valid, problem, rows, steps, invalidInputs: inputs.map(a => a.bad || a.oversized),
      closing: steps.length ? 'This leaves about $' + dollars(cashTarget) + ' in cash / money market.' : 'No trades.',
      cash: { name: 'Cash / money market', balance: dollars(cash.value), target: dollars(cashTarget),
        change: valid ? signed(cashTarget - cash.value) : '' },
      total: { name: 'Total', balance: showBalances ? dollars(total) : '',
        actual: rows.some(r => r.actual) ? '100.0%' : '', expected: '100.0%',
        target: valid ? dollars(total) : '', goal: rows.some(r => r.goal) ? '100.0%' : '', change: valid ? '0' : '' } };
  }

  function calculatorText(modelName, data, figures, rebalance) {
    function line(row) {
      return row.name.padEnd(22) + row.balance.padStart(13) + (row.actual || '').padStart(10)
        + (row.expected || '').padStart(12) + row.target.padStart(13) + (row.goal || '').padStart(10) + row.change.padStart(14);
    }
    const header = { name: 'Holding', balance: 'Balance', actual: 'Actual %', expected: 'Expected %', target: 'Target', goal: 'Target %', change: 'Change' };
    const lines = [modelName + ' - ' + data.copy_title,
      rebalance ? 'Rebalanced to the target weights.' : 'Not rebalanced: the account keeps its own percentages.', '',
      ...[header, figures.cash, ...figures.rows, figures.total].map(line), '', 'What to do:'];
    figures.steps.forEach((step, index) => lines.push((index + 1) + '. ' + step));
    lines.push(figures.closing, '', data.balance_heading + '. ' + data.target_heading + '.');
    return lines.join('\n');
  }

  async function copyCalculatorText(text) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch { /* Local files and clipboard permissions can require the fallback. */ }
    const area = h('textarea');
    area.value = text;
    document.body.appendChild(area);
    try {
      area.select();
      return document.execCommand('copy');
    } catch {
      return false;
    } finally {
      area.remove();
    }
  }

  function calculatorCard(modelName, data) {
    const card = h('div', { class: 'card calc' }, h('h2', { text: data.title }), h('p', { class: 'sub', text: data.intro }));
    if (data.message) {
      card.appendChild(h('p', { class: 'nodata', text: data.message }));
      return card;
    }
    const box = h('input', { type: 'checkbox' });
    box.checked = data.rebalance;
    const copy = h('button', { type: 'button', class: 'clear', text: 'Copy as text' });
    const clear = h('button', { type: 'button', class: 'clear', text: 'Clear' });
    card.appendChild(h('div', { class: 'controls' }, h('label', { class: 'check' }, box, 'Rebalance to the target weights'),
      h('span', { class: 'hint', text: data.rebalance_note }), h('span', { class: 'buttons' }, copy, clear)));
    function field(label, placeholder) {
      return h('input', { type: 'text', inputmode: 'decimal', 'aria-label': label, placeholder });
    }
    const headings = ['Holding', data.balance_heading, 'Actual %', 'Expected %', data.target_heading, 'Target %', 'Change'];
    const head = h('tr', null, headings.map((label, i) => h('th', { class: i ? null : 'l', text: label })));
    const cash = field('Cash / money market balance'), cashTarget = field('Cash / money market target', 'unchanged');
    const cashChange = h('td');
    const body = h('tbody', null, h('tr', null,
      h('td', { class: 'l fund' }, 'Cash / money market', h('div', { class: 'small', text: 'outside the model' })),
      h('td', null, cash), h('td'), h('td'), h('td', null, cashTarget), h('td'), cashChange));
    const keys = ['actual', 'expected', 'target', 'goal', 'change'];
    function cells(columns) {
      return Object.fromEntries(columns.map(key => [key, h('td', { class: ['actual','expected','goal'].includes(key) ? 'pct' : null })]));
    }
    const rows = data.funds.map(fund => {
      const input = field(fund.name + ' balance'), output = cells(keys);
      body.appendChild(h('tr', null, h('td', { class: 'fund l' }, fund.name, fund.tag ? h('div', { class: 'small', text: fund.tag }) : null),
        h('td', null, input), Object.values(output)));
      return { input, output };
    });
    const totals = cells(['balance', ...keys]);
    body.appendChild(h('tr', { class: 'total' }, h('td', { class: 'l', text: 'Total' }), Object.values(totals)));
    const problem = h('p', { class: 'foot', role: 'status' }), steps = h('div'), notes = h('ul', { class: 'foot' });
    card.append(h('div', { class: 'scroll' }, h('table', { class: 'calc-table' }, h('thead', null, head), body)),
      problem, steps, notes, h('p', { class: 'foot', text: 'Actual % is each balance as a share of the fund balances typed. ' + data.expected_note
        + ' Target % is the blend\'s target weight when the box is ticked; otherwise it is each target as a share of the amount invested.' }));
    data.basis_notes.forEach(note => card.appendChild(h('p', { class: 'foot', text: note })));
    const inputs = [cash, cashTarget, ...rows.map(r => r.input)];
    let copyText = '', timer;
    function fill(output, values) {
      Object.keys(output).forEach(key => { output[key].textContent = values[key]; });
    }
    function draw() {
      const f = calculatorFigures(data.funds, rows.map(r => r.input.value), cash.value, cashTarget.value, box.checked);
      inputs.forEach((input, i) => { input.classList.toggle('bad', f.invalidInputs[i]); });
      rows.forEach((row, i) => fill(row.output, f.rows[i]));
      cashChange.textContent = f.cash.change;
      fill(totals, f.total);
      problem.textContent = f.problem;
      problem.hidden = !f.problem;
      steps.replaceChildren();
      if (f.valid) {
        steps.appendChild(h('h3', { text: 'What to do' }));
        if (f.steps.length) steps.appendChild(h('ol', { class: 'steps' }, f.steps.map(text => h('li', { text }))));
        steps.appendChild(h('p', { class: 'leaves', text: f.closing }));
      }
      notes.replaceChildren(...(box.checked ? data.rebalance_notes : data.follow_notes).map(text => h('li', { text })));
      copyText = f.valid ? calculatorText(modelName, data, f, box.checked) : '';
    }
    copy.addEventListener('click', async () => {
      const label = !copyText ? 'Nothing to copy yet' : await copyCalculatorText(copyText) ? 'Copied' : 'Copy failed';
      clearTimeout(timer);
      copy.textContent = label;
      timer = setTimeout(() => { copy.textContent = 'Copy as text'; }, 1500);
    });
    clear.addEventListener('click', () => { inputs.forEach(input => { input.value = ''; }); draw(); });
    box.addEventListener('change', draw);
    inputs.forEach(input => input.addEventListener('input', draw));
    draw();
    return card;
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
      function plottable(v) { return isNum(v) && (!cfg.log || v > 0); }
      var n = cfg.dates.length, all = [];
      cfg.series.forEach(function (sr) { sr.values.forEach(function (v) { if (plottable(v)) all.push(v); }); });
      if (!all.length) return;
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
        // A constant, off-grid value can have no rounded tick inside its range.
        if (!ticks.length) ticks = [lo];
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
          if (!plottable(v)) { pen = false; return; }
          d += (pen ? 'L' : 'M') + X(i).toFixed(1) + ' ' + Y(v).toFixed(1); pen = true;
        });
        if (cfg.area && k === 0 && d) {
          var base = cfg.zeroTop ? Y(0) : H - m.b;
          var first = sr.values.findIndex(isNum), last = sr.values.length - 1;
          svg.appendChild(s('path', { d: d + 'L' + X(last).toFixed(1) + ' ' + base + 'L' + X(first).toFixed(1) + ' ' + base + 'Z', fill: cssVar('--wash'), stroke: 'none' }));
        }
        svg.appendChild(s('path', { d: d, fill: 'none', stroke: sr.color, 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' }));
        sr.values.forEach(function (value, i) {
          if (plottable(value) && !plottable(sr.values[i - 1]) && !plottable(sr.values[i + 1])) {
            svg.appendChild(s('circle', { cx: X(i), cy: Y(value), r: 3, fill: sr.color }));
          }
        });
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
          if (plottable(v)) { dots[k].setAttribute('cx', X(i)); dots[k].setAttribute('cy', Y(v)); dots[k].setAttribute('visibility', 'visible'); rows.push({ name: sr.name, color: sr.color, value: (cfg.tipFmt || cfg.fmt)(v) }); }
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
      var Y = function (v) { return m.t + (H - m.t - m.b) * (1 - (v - lo) / (hi - lo || 1)); };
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

  // ------------------------------------------------------------------ all models
  var COLS = [
    { key: 'category', label: 'Type', left: true, fmt: function (v) { return v; } },
    { key: 'score', label: 'Score', fmt: int, better: -1 },
    { key: 'cagr', label: 'CAGR', fmt: pct, better: 1 },
    { key: 'maxdd', label: 'Max DD', fullName: 'Max drawdown', fmt: pct, better: 1 },
    { key: 'sortino', label: 'Sortino', fmt: dec, better: 1 },
    { key: 'upi', label: 'UPI', fmt: dec, better: 1 },
    { key: 'stdev', label: 'Std dev', fmt: pct, better: -1 },
    { key: 'best', label: 'Best year', fmt: pct, better: 1 },
    { key: 'worst', label: 'Worst year', fmt: pct, better: 1 },
    { key: 'sharpe', label: 'Sharpe', fmt: dec, better: 1 },
    { key: 'corr', label: 'Mkt corr', fullName: 'Market correlation', fmt: dec },
    { key: 'final', label: 'Final balance', fmt: money, better: 1 }
  ];
  function renderModels() {
    var models = DATA.models, columns = COLS.slice();
    var hasFamily = models.some(function (model) { return !!model.family; });
    if (hasFamily) {
      columns.splice(1, 0, { key: 'family', label: 'Family', left: true, fmt: function (v) { return v; } });
    }

    // heat position per column: rank within the whole list, so a filter never repaints a model
    columns.forEach(function (c) {
      if (!c.better) return;
      var vals = models.map(function (m) { return m[c.key]; }).filter(isNum).sort(function (a, b) { return a - b; });
      models.forEach(function (m) {
        var v = m[c.key]; if (!isNum(v) || vals.length < 2) { m['_h' + c.key] = null; return; }
        var below = vals.filter(function (x) { return x < v; }).length, same = vals.filter(function (x) { return x === v; }).length;
        m['_h' + c.key] = ((below + (same - 1) / 2) / (vals.length - 1) * 2 - 1) * c.better;
      });
    });
    var state = { category: null, family: null, q: '', sort: 'score', dir: 1 };

    app.appendChild(h('h1', { text: 'All models' }));
    app.appendChild(h('p', {class: 'lede', text: DATA.lede}));
    function showErrors() {
      DATA.errors.forEach(function (e) {
        app.appendChild(h('p', null, h('a', {href: e.href, text: e.name}), ' - ', e.message));
      });
    }
    if (!models.length) { showErrors(); return; }
    var filters = h('div', { class: 'filters' });
    function picker(key, label, allLabel) {
      var counts = new Map();
      models.forEach(function (model) {
        var value = model[key];
        counts.set(value, (counts.get(value) || 0) + 1);
      });
      var values = Array.from(counts.keys()).filter(function (value) { return value !== ''; });
      values.sort(function (a, b) { return a.localeCompare(b); });
      if (counts.has('')) values.push('');
      values.unshift(null);
      var select = h('select', { class: 'pick', 'aria-label': label, on: { change: function () {
        state[key] = values[select.selectedIndex];
        paint();
      } } });
      values.forEach(function (value) {
        var name = value === null ? allLabel : value || 'No family';
        var count = value === null ? models.length : counts.get(value);
        select.appendChild(h('option', { text: name + ' (' + count + ')' }));
      });
      return select;
    }
    filters.appendChild(picker('category', 'Filter by type', 'All types'));
    if (hasFamily) filters.appendChild(picker('family', 'Filter by family', 'All families'));
    var search = h('input', { class: 'search', type: 'search', placeholder: 'Find a model', 'aria-label': 'Find a model', on: { input: function () { state.q = search.value.toLowerCase(); paint(); } } });
    filters.appendChild(search);
    app.appendChild(filters);
    var card = h('div', { class: 'card' }), wrap = h('div', { class: 'scroll' }), tbl = h('table', { class: 'master' }), thead = h('thead'), tbody = h('tbody');
    var hr = h('tr');
    function th(label, key, left, fullName) {
      var arrow = h('span', { class: 'arrow' });
      var e = h('th', { class: left ? 'l' : null, title: fullName, 'aria-label': fullName, tabindex: '0', on: { click: function () { sortBy(key); }, keydown: function (ev) { if (ev.key === 'Enter') sortBy(key); } } }, label, ' ', arrow);
      e._key = key; e._arrow = arrow; return e;
    }
    hr.appendChild(th('Model', 'name', true));
    columns.forEach(function (c) { hr.appendChild(th(c.label, c.key, c.left, c.fullName)); });
    thead.appendChild(hr); tbl.appendChild(thead); tbl.appendChild(tbody); wrap.appendChild(tbl); card.appendChild(wrap);
    card.appendChild(scaleLegend('Worse than most of the list', 'Better than most (by rank in each column)'));
    app.appendChild(card);
    showErrors();

    function sortBy(key) {
      if (state.sort === key) state.dir = -state.dir;
      else { state.sort = key; var c = columns.filter(function (x) { return x.key === key; })[0]; state.dir = c && c.better === 1 ? -1 : 1; }
      paint();
    }
    function paint() {
      Array.prototype.forEach.call(hr.children, function (e) { e._arrow.textContent = e._key === state.sort ? (state.dir > 0 ? '▲' : '▼') : ''; e.setAttribute('aria-sort', e._key === state.sort ? (state.dir > 0 ? 'ascending' : 'descending') : 'none'); });
      var rows = models.filter(function (m) {
        return (state.category === null || state.category === m.category) &&
          (state.family === null || state.family === m.family) &&
          (!state.q || [m.title, m.name, m.category, m.family].join('\n').toLowerCase().indexOf(state.q) >= 0);
      });
      rows.sort(function (a, b) {
        var x = state.sort === 'name' ? a.title : a[state.sort];
        var y = state.sort === 'name' ? b.title : b[state.sort];
        if (x === y) return 0;
        if (x === null || x === undefined || x === '') return 1;
        if (y === null || y === undefined || y === '') return -1;
        return (typeof x === 'string' ? x.localeCompare(y) : x - y) * state.dir;
      });
      tbody.textContent = '';
      if (!rows.length) {
        tbody.appendChild(h('tr', null, h('td', { colspan: hr.children.length, class: 'none', text: 'No model matches' })));
      }
      rows.forEach(function (m) {
        var tr = h('tr');
        tr.appendChild(h('td', { class: 'name' }, h('a', {href: m.href, text: m.title}), m.tag ? h('span', {class: 'tag', text: m.tag}) : null));
        columns.forEach(function (c) {
          var td = h('td', { class: (c.left ? 'l' : '') + (c.key === 'family' ? ' fam' : '') + (c.better ? ' heat' : ''), text: c.fmt(m[c.key]) });
          if (c.better && isNum(m['_h' + c.key])) td.style.background = heat(m['_h' + c.key]);
          tr.appendChild(td);
        });
        tbody.appendChild(tr);
      });
      fit();
    }
    // The header pins to the window only while the wrapper is not a scroll area (#352).
    function fit() { wrap.classList.toggle('fits', tbl.offsetWidth <= wrap.clientWidth); }
    window.addEventListener('resize', fit);
    paint();
  }

  // ------------------------------------------------------------------ model report (tabbed)
  function renderModel() {
    var M = DATA.meta, R = DATA.results, P = R.model.periods, B = R.bench ? R.bench.periods : [];
    var sum = R.model.summary[0] || {}, bsum = R.model.summary[1] || {};
    var bname = R.benchmark || 'Benchmark', self = !R.bench;
    var C1 = cssVar('--series-1'), C2 = cssVar('--series-2');
    var unit = {Weekly:'week', Monthly:'month', Daily:'day'}[R.model.period_label] || 'period';
    var dates = P.map(function (p) { return p.d; });
    var bmap = {}; B.forEach(function (p) { bmap[p.d] = p; });
    var init = sum['Initial Balance'];
    var bal = P.map(function (p) { return p.bal; }), bbal = dates.map(function (d) { return bmap[d] ? bmap[d].bal : null; });
    var A = R.model.annual, BA = {}; (R.bench ? R.bench.annual : []).forEach(function (a) { BA[a.Year] = a; });
    function pair(a, b) { return self ? [a] : [a, b]; }

    // header above the tabs
    app.appendChild(h('a', { class: 'crumb', href: DATA.models_href, text: '← All models' }));
    app.appendChild(h('h1', { text: M.name }));
    if (M.description) app.appendChild(h('p', {class:'lede', text:M.description}));

    app.appendChild(h('div', { class: 'meta' },
      h('span', { class: 'tag solid', text: M.category }), h('span', { class: 'tag', text: M.strategy }),
      h('span', {class:'tag', text:sum['Start Date'] + ' to ' + sum['End Date']}),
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
          h('p', { class: 'sub', text: 'Fixed portfolio weights' + (DATA.rebalance ? ', rebalanced ' + ({ QE: 'quarterly', ME: 'monthly', YE: 'yearly' }[DATA.rebalance] || DATA.rebalance) : '') + '.' }));
        var bar = h('div', { class: 'parts' }), lg = h('div', { class: 'legend' });
        DATA.parts.forEach(function (p, i) {
          var color = cssVar('--series-' + (i % 6 + 1)), seg = h('span', { title: p.name + ' ' + (p.weight || '') + '%', text: p.weight >= 8 ? p.weight + '%' : '' });
          seg.style.background = color; seg.style.flex = (p.weight || 1) + ' 0 0'; if (i === 3) seg.style.color = '#0b0b0b';
          bar.appendChild(seg);
          var sw = h('span', { class: 'sw box' }); sw.style.background = color;
          lg.appendChild(h('span', { class: 'k' }, sw, p.link ? h('a', { href: p.link, text: p.name }) : p.name, p.weight < 8 ? ' ' + p.weight + '%' : null));
        });
        card.appendChild(bar); card.appendChild(lg);
        if (DATA.blend_signals) card.appendChild(h('a', { href: '#signals', text: 'See the Signals tab' }));
        return card;
      }
      if (!R.signals) return null;
      var open = R.trades.filter(function (t) { return t.is_open; })[0];
      var sc = h('div', { class: 'card' }, h('h2', { text: 'Where it stands now' }));
      if (open) sc.appendChild(h('div', { class: 'signal', text: 'Holding ' + open.asset + ' (' + open.poss + ') since ' + monthLabel(open.start) }));
      sc.appendChild(h('p', { text: R.signals.summary }));
      sc.appendChild(h('a', { href: '#signals', text: 'See the Signals tab' }));
      return sc;
    }

    function sleeveCard(data) {
      var card = h('div', { class: 'card sigcard' }, h('h2', { text: data.title }),
        data.sub ? h('p', { class: 'sub', text: data.sub }) : null);
      if (data.message) {
        card.appendChild(h('p', { class: 'nodata', text: data.message }));
        return card;
      }
      var head = h('tr', null, h('th', { class: 'l', text: 'Sleeve' }), h('th', { text: 'Target weight' }),
        h('th', { class: 'l', text: 'Stance' }), h('th', { class: 'l', text: data.column }));
      var body = h('tbody');
      data.rows.forEach(function (row) {
        body.appendChild(h('tr', null,
          h('td', { class: 'l' }, row.link ? h('a', { href: row.link, text: row.title }) : row.title),
          h('td', { text: row.weight + '%' }),
          h('td', { class: 'l' }, row.stance ? h('span', { class: 'stance ' + row.stance, text: row.stance }) : null),
          h('td', { class: row.stance ? 'l held' : 'l', text: row.text })));
      });
      card.appendChild(h('div', { class: 'scroll' }, h('table', { class: 'sleeves' }, h('thead', null, head), body)));
      if (data.note) card.appendChild(h('p', { class: 'result', text: data.note }));
      return card;
    }

    function signalTable(t, dim) {
      var body = h('tbody'), extra = [];
      t.rows.forEach(function (r) {
        var row = h('tr', { class: r[3] ? 'win' : null },
          h('td', { class: 'l num', text: r[0] }),
          h('td', { class: 'l' }, r[1], r[3] ? h('span', { class: 'pick', text: t.tag }) : null),
          h('td', { text: t.weighting === 'PERF' ? pct(r[2], 2) : dec(r[2]) }));
        if (r[0] > 10 && !r[3]) { row.hidden = true; extra.push(row); }
        body.appendChild(row);
      });
      var head = h('tr', null, h('th', { class: 'l num', text: '#' }), h('th', { class: 'l', text: 'Asset' }), h('th', { text: t.score_label }));
      var block = h('div', { class: 'scroll' }, h('table', { class: dim ? 'sig dim' : 'sig' }, h('thead', null, head), body));
      if (extra.length) {
        var control = h('button', { type: 'button', class: 'more', text: 'Show all ' + t.rows.length });
        control.addEventListener('click', function () {
          extra.forEach(function (row) { row.hidden = false; });
          control.hidden = true;
        });
        block.appendChild(control);
      }
      return block;
    }

    function signalCard(data) {
      var card = h('div', { class: 'card sigcard' }, h('h2', { text: data.title }),
        data.sub ? h('p', { class: 'sub', text: data.sub }) : null);
      if (data.message) card.appendChild(h('p', { class: 'nodata', text: data.message }));
      else card.appendChild(h('div', { class: 'call ' + data.stance },
        h('span', { class: 'stance', text: data.stance }), h('span', { class: 'what', text: data.call })));
      data.steps.forEach(function (step, i) {
        card.appendChild(h('h3', null, data.message ? null : h('span', { class: 'step', text: i === 0 ? '1' : '2' }), step.heading));
        if (step.table) card.appendChild(signalTable(step.table, false));
        if (step.result) card.appendChild(h('p', { class: 'result', text: step.result }));
      });
      if (data.unused) {
        card.appendChild(h('h3', { class: 'unused' }, data.unused.heading, h('span', { text: '(not used)' })));
        card.appendChild(signalTable(data.unused.table, true));
      }
      return card;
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
    if (R.signals) TABS.push({ id: 'signals', label: 'Signals', build: function (el) {
      el.appendChild(h('div', { class: 'grid2' }, signalCard(R.signals.final), signalCard(R.signals.current)));
    } });
    if (DATA.blend_signals) TABS.push({ id: 'signals', label: 'Signals', build: function (el) {
      el.appendChild(h('div', { class: 'grid2' }, sleeveCard(DATA.blend_signals.final), sleeveCard(DATA.blend_signals.current)));
      if (DATA.blend_signals.calculator) el.appendChild(calculatorCard(M.name, DATA.blend_signals.calculator));
    } });
    if (!self && A.some(a => 'Active Return' in a)) TABS.push({ id: 'active', label: 'Active Returns', build: function (el) {
      var act = chartCard('Annual active return', M.name + ' minus ' + bname + ', year by year');
      barChart(act, { cats: A.map(function (a) { return a.Year; }), series: [{ name: 'Active return', color: C1, values: A.map(function (a) { return a['Active Return']; }) }], fmt: function (v) { return pct(v, 0); }, fmt2: pct, label: 'Annual active return' });
      el.appendChild(act);
      if (R.updown) {
        var units = unit + 's';
        el.appendChild(h('div', { class: 'card' }, h('h2', { text: 'Up and down markets' }),
          h('p', { class: 'sub', text: 'How the model did in ' + units + ' when ' + bname + ' rose and when it fell.' }),
          table([
            { label: 'Market', left: true, get: r => r.market === 'all' ? 'All' : bname + ' ' + r.market },
            { label: units[0].toUpperCase() + units.slice(1), get: r => int(r.periods) },
            { label: 'Model ahead', get: r => int(r.periods_ahead) },
            { label: 'Share ahead', get: r => pct(r.share_ahead, 0) },
            { label: 'Average active return', get: r => pct(r.average_active_return, 2) }
          ], R.updown)));
      }
      el.appendChild(table([
        {label:'Year', left:true, get:a=>a.Year},
        {label:M.name, get:a=>pct(a.Return)},
        {label:bname, get:a=>pct(BA[a.Year]?.Return)},
        {label:'Difference', get:a=>pct(a['Active Return'])}
      ], A.slice().reverse()));

    } });
    TABS.push({ id: 'metrics', label: 'Metrics', build: function (el) {
      function fmtMetric(row, value) {
        if (!isNum(value)) return value ?? '';
        return {money: money, integer: int, year: String, percent: pct, ratio: dec}[row.format](value);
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
        { label: M.name, get: function (x) { return fmtMetric(x, x.model); } }].concat(self ? [] : [
        { label: bname, get: function (x) { return fmtMetric(x, x.bench); } }]), mrows)));
    } });
    if (A.length) TABS.push({ id: 'annual', label: 'Annual Returns', build: function (el) {
      el.appendChild(annualCard());
      el.appendChild(h('div', { class: 'card' }, h('h2', { text: 'Annual returns table' }), annualTable()));
    } });
    if (P.length) TABS.push({ id: 'period', label: R.model.period_label + ' Returns', build: function (el) {
      if (R.model.period_label === 'Monthly') {
      var by = R.model.grid, peak = [];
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
        var yv = yrMap[y];
        var tot = h('td', {class:'heat tot', text:pct(yv,1)}); if (isNum(yv)) tot.style.background = heat(yv / (cap * 4)); tr.appendChild(tot);
        tb.appendChild(tr);
      });
      t.appendChild(tb); grid.appendChild(h('div', { class: 'scroll' }, t));
      grid.appendChild(scaleLegend('Loss of ' + pct(cap, 0) + ' or more', 'Gain of ' + pct(cap, 0) + ' or more'));
      el.appendChild(grid);
      }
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

    function quantity(count, noun) {
      return count + ' ' + noun + (count === 1 ? '' : 's');
    }
    function duration(count) {
      if (count == null) return '';
      if (unit !== 'month' || count < 12) return quantity(count, unit);
      var years = quantity(Math.floor(count / 12), 'year'), months = count % 12;
      return months ? years + ' ' + quantity(months, 'month') : years;
    }
    function drawdownTable(el, name, episodes) {
      if (!episodes || !episodes.length) return;
      var dateLabel = unit === 'month' ? monthLabel : String;
      el.appendChild(h('div', { class: 'card' }, h('h2', { text: 'Worst drawdowns for ' + name }),
        table([
          { label: 'Rank', get: e => e.rank },
          { label: 'Start', get: e => dateLabel(e.start) },
          { label: 'Low point', get: e => dateLabel(e.trough) },
          { label: 'Length', get: e => duration(e.length) },
          { label: 'Recovered by', get: e => e.recovery ? dateLabel(e.recovery) : 'not yet' },
          { label: 'Recovery time', get: e => duration(e.recovery_periods) },
          { label: 'Underwater', get: e => duration(e.underwater) },
          { label: 'Drawdown', get: e => pct(e.depth, 2) }
        ], episodes)));
    }
    if (P.length) TABS.push({ id: 'drawdowns', label: 'Drawdowns', build: function (el) {
      var dd = chartCard('Drawdown', 'Fall from the highest value reached so far');
      var ser = pair({ name: M.name, color: C1, values: P.map(function (p) { return p.dd; }) }, { name: bname, color: C2, values: dates.map(function (d) { return bmap[d] ? bmap[d].dd : null; }) });
      dd.appendChild(legend(ser));
      lineChart(dd, { dates: dates, fmt: function (v) { return pct(v, 0); }, tipFmt: pct, series: ser, zeroTop: true, area: true, height: 340, label: 'Drawdown' });
      el.appendChild(dd);
      drawdownTable(el, M.name, R.drawdowns?.model);
      drawdownTable(el, bname, R.drawdowns?.bench);

    } });

    if (R.rolling) TABS.push({ id: 'rolling', label: 'Rolling Returns', build: function (el) {
      var columns = [{ label: 'Roll period', left: true, get: r => quantity(r.years, 'year') }];
      function summaryColumns(name, key) {
        ['average', 'high', 'low'].forEach(function (stat) {
          columns.push({ label: name + ' ' + stat, get: r => pct(r[key]?.[stat], 2) });
        });
      }
      summaryColumns(M.name, 'model');
      if (!self) summaryColumns(bname, 'bench');
      el.appendChild(h('div', { class: 'card' }, h('h2', { text: 'Rolling returns summary' }),
        h('p', { class: 'sub', text: 'Annualized return over every stretch of the given length.' }),
        table(columns, R.rolling.windows)));

      function datedSeries(name, color, pairs) {
        var byDate = new Map(pairs);
        return { name: name, color: color, values: dates.map(d => byDate.get(d) ?? null) };
      }
      R.rolling.charts.forEach(function (window) {
        var title = 'Annualized rolling return - ' + quantity(window.years, 'year');
        var card = chartCard(title), series = [datedSeries(M.name, C1, window.model)];
        if (window.bench) series.push(datedSeries(bname, C2, window.bench));
        card.appendChild(legend(series));
        lineChart(card, { dates: dates, fmt: v => pct(v, 0), tipFmt: v => pct(v, 2), series: series, label: title });
        el.appendChild(card);
      });
    } });

    var assets = R.holdings.filter(function (x) { return x.asset; });
    if (R.has_trades || assets.length) TABS.push({ id: 'trades', label: 'Model Trades', build: function (el) {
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
        assets.sort(function (a, b) { return b.periods - a.periods || a.asset.localeCompare(b.asset); });
        hc.appendChild(table(hcols, assets.slice(0, 12)));
        if (assets.length > 12) hc.appendChild(details('Show all ' + assets.length + ' assets', function () { return table(hcols, assets.slice(12)); }));
        el.appendChild(hc);
      }
      if (R.trades.length) el.appendChild(h('div', { class: 'card' }, h('h2', { text: 'Model trades' }), h('p', { class: 'sub', text: 'Newest first.' }), table([
        { label: '#', left: true, get: function (t) { return t.n; } },
        { label: 'Start', left: true, get: function (t) { return t.start; } },
        { label: 'End', left: true, get: function (t) { return t.end === 'open' ? 'open (partial - includes returns through ' + t.as_of + ')' : t.end; } },
        { label: 'Periods', get: function (t) { return int(t.dur); } },
        { label: 'Stance', left: true, get: function (t) { return t.poss; } },
        { label: 'Asset', left: true, get: function (t) { return t.asset; } },
        { label: 'Return', get: function (t) { return pct(t.ret, 2); } }].concat(self ? [] : [
        { label: bname, get: function (t) { return pct(t.bench, 2); } },
        { label: 'Excess return', get: function (t) { return pct(t.excess, 2); } }]), R.trades.slice().reverse())));
    } });
    TABS.push({ id: 'settings', label: 'Settings', build: function (el) {
      var prow = [], pg = null;
      R.params.forEach(function (x) { if (x.group !== pg) { pg = x.group; prow.push({ __group: pg }); } prow.push(x); });
      el.appendChild(h('div', { class: 'card' }, h('h2', { text: 'Model settings' }), table([
        { label: 'Setting', left: true, get: function (x) { return x.key; } },
        { label:'Value', left:true, get:x=>x.value.length > 260 ? h('span',{title:x.value,text:x.value.slice(0,200)+'...'}) : x.value }], prow, 'kv')));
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
      if (push && location.hash !== '#' + t.id) location.hash = t.id;
    }
    strip.addEventListener('keydown', function (ev) {
      if (ev.key !== 'ArrowRight' && ev.key !== 'ArrowLeft') return;
      var i = TABS.map(function (x) { return x.button; }).indexOf(document.activeElement); if (i < 0) return;
      var n = TABS[(i + (ev.key === 'ArrowRight' ? 1 : TABS.length - 1)) % TABS.length]; n.button.focus(); show(n.id, true);
    });
    window.addEventListener('hashchange', function () { show(location.hash.slice(1)); });
    show(location.hash.slice(1) || 'summary');
  }

  if (DATA.kind === 'models') renderModels();
  if (DATA.kind === 'report') renderModel();
  if (DATA.kind === 'failed') {
    app.appendChild(h('h1',{text:DATA.title}));
    app.appendChild(h('p',{text:DATA.message}));
    app.appendChild(h('p',{text:DATA.error}));
  }
})();
