/* ── ORGANIC POLY Dashboard — Chelsea FC Theme — Live JS ── */

const WS_URL = `ws://${location.host}/ws`;
const API_URL = '/api/state';

// ── Chart setup ──────────────────────────────────────────────────────────────
// Chelsea FC palette
const CFC_BLUE  = '#034694';
const CFC_GOLD  = '#DBA111';
const CFC_BRIGHT= '#1a6fd4';
const C_GREEN   = '#00e676';
const C_RED     = '#ff3d57';
const C_GRID    = '#1a3a6e';
const C_TICK    = '#4a6a9a';

const chartDefaults = {
  responsive: true,
  animation: false,
  plugins: { legend: { display: false }, tooltip: { enabled: false } },
  scales: {
    x: { display: false },
    y: { display: true, grid: { color: C_GRID }, ticks: { color: C_TICK, font: { size: 9 } } }
  }
};

// BTC price chart — rolling 120 data points
const btcCtx = document.getElementById('btcChart').getContext('2d');
const btcChart = new Chart(btcCtx, {
  type: 'line',
  data: {
    labels: new Array(120).fill(''),
    datasets: [{
      data: new Array(120).fill(null),
      borderColor: CFC_GOLD,
      borderWidth: 2,
      pointRadius: 0,
      fill: true,
      backgroundColor: (ctx) => {
        const g = ctx.chart.ctx.createLinearGradient(0, 0, 0, 200);
        g.addColorStop(0, 'rgba(219,161,17,0.25)');
        g.addColorStop(1, 'transparent');
        return g;
      },
      tension: 0.3,
    }]
  },
  options: { ...chartDefaults, scales: { ...chartDefaults.scales, y: { ...chartDefaults.scales.y, position: 'right' } } }
});

// Oracle drift chart
const driftCtx = document.getElementById('driftChart').getContext('2d');
const driftChart = new Chart(driftCtx, {
  type: 'bar',
  data: {
    labels: new Array(60).fill(''),
    datasets: [{
      data: new Array(60).fill(0),
      backgroundColor: (ctx) => {
        const v = ctx.dataset.data[ctx.dataIndex];
        return v > 0.18 ? '#00e67688' : v < -0.18 ? '#ff3d5788' : '#1a3a6e55';
      },
      borderWidth: 0,
    }]
  },
  options: {
    ...chartDefaults,
    scales: {
      x: { display: false },
      y: { display: true, grid: { color: C_GRID }, ticks: { color: C_TICK, font: { size: 9 }, callback: v => v.toFixed(2) + '%' } }
    }
  }
});

// P&L chart
const pnlCtx = document.getElementById('pnlChart').getContext('2d');
const pnlChart = new Chart(pnlCtx, {
  type: 'line',
  data: {
    labels: new Array(60).fill(''),
    datasets: [{
      data: new Array(60).fill(null),
      borderColor: CFC_BRIGHT,
      borderWidth: 2,
      pointRadius: 0,
      fill: true,
      backgroundColor: 'rgba(3,70,148,0.25)',
      tension: 0.4,
    }]
  },
  options: { ...chartDefaults, scales: { ...chartDefaults.scales, y: { ...chartDefaults.scales.y, position: 'right', ticks: { callback: v => '$' + v.toFixed(1) } } } }
});

// ── State ─────────────────────────────────────────────────────────────────────
let prevBtc = 0;
let winCount = 0, lossCount = 0;
let pnlHistory = [];
let lastTradeCount = 0;

function pushToChart(chart, value, maxPoints = 120) {
  const ds = chart.data.datasets[0];
  ds.data.push(value);
  chart.data.labels.push('');
  if (ds.data.length > maxPoints) {
    ds.data.shift();
    chart.data.labels.shift();
  }
  chart.update('none');
}

// ── Clock ─────────────────────────────────────────────────────────────────────
function updateClock() {
  const now = new Date();
  document.getElementById('clock').textContent =
    now.toISOString().slice(11, 19) + ' UTC';
}
setInterval(updateClock, 1000);
updateClock();

// ── Render ────────────────────────────────────────────────────────────────────
function render(data) {
  // BTC price
  const btc = data.btc_price || 0;
  const btcEl = document.getElementById('btc-price');
  btcEl.textContent = '$' + btc.toLocaleString('en-US', { minimumFractionDigits: 2 });
  if (btc > prevBtc) { btcEl.style.color = '#00e676'; }
  else if (btc < prevBtc) { btcEl.style.color = '#ff3d57'; }
  else { btcEl.style.color = '#fff'; }
  prevBtc = btc;

  pushToChart(btcChart, btc);

  // Momentum
  const mom = data.momentum_pct || 0;
  const momEl = document.getElementById('momentum');
  momEl.textContent = (mom >= 0 ? '+' : '') + mom.toFixed(3) + '%';
  momEl.className = 'momentum' + (mom < 0 ? ' negative' : '');

  // Drift (best market drift)
  const markets = data.markets || [];
  const maxDrift = markets.reduce((m, x) => Math.abs(x.drift_pct) > Math.abs(m) ? x.drift_pct : m, 0);
  pushToChart(driftChart, maxDrift, 60);

  // Feed age
  const ageMs = Math.round((data.btc_age_s || 0) * 1000);
  document.getElementById('feed-age').textContent = ageMs + 'ms';
  document.getElementById('feed-age').className = ageMs > 3000 ? 'yellow' : 'green';

  // Edge signal
  const hasEdge = markets.some(m => Math.abs(m.drift_pct) >= 0.18 && m.oracle_staleness_s >= 4);
  const edgeEl = document.getElementById('edge-signal');
  edgeEl.textContent = hasEdge ? '⚡ EDGE DETECTED' : 'READY';
  edgeEl.className = hasEdge ? 'pink edge-active' : 'green';

  // Trade stats
  document.getElementById('trade-count').textContent = data.trade_count || 0;
  document.getElementById('total-risked').textContent = '$' + (data.total_risked_usdc || 0).toFixed(2);
  document.getElementById('stat-trades').textContent = data.trade_count || 0;
  document.getElementById('stat-open').textContent = (data.positions || []).length;

  // Positions
  renderPositions(data.positions || []);

  // Markets
  renderMarkets(markets);
  renderMarketTable(markets);

  // Exec log
  renderExecLog(data.trade_log || []);

  // P&L (rough estimate based on risked)
  const risked = data.total_risked_usdc || 0;
  pnlHistory.push(risked * 0.05); // placeholder until real P&L integrated
  if (pnlHistory.length > 60) pnlHistory.shift();
  pnlChart.data.datasets[0].data = pnlHistory;
  pnlChart.update('none');
}

function renderPositions(positions) {
  const el = document.getElementById('positions-list');
  if (!positions.length) {
    el.innerHTML = '<div class="empty-state">No open positions</div>';
    return;
  }
  el.innerHTML = positions.map(p => `
    <div class="position-row ${p.direction === 'NO' ? 'no-side' : ''}">
      <div class="pos-market">${p.market}</div>
      <div class="pos-details">
        <span class="pos-dir ${p.direction.toLowerCase()}">${p.direction}</span>
        <span>$${p.size_usdc.toFixed(2)}</span>
        <span style="color:#6666aa">${p.age_min}min ago</span>
        <span style="color:#00d4ff">BTC $${(p.entry_btc||0).toLocaleString()}</span>
      </div>
    </div>
  `).join('');
}

function renderMarkets(markets) {
  const el = document.getElementById('markets-list');
  if (!markets.length) {
    el.innerHTML = '<div class="empty-state">Scanning markets...</div>';
    return;
  }
  el.innerHTML = markets.slice(0, 8).map(m => {
    const d = m.drift_pct;
    const cls = d > 0.05 ? 'up' : d < -0.05 ? 'down' : 'flat';
    const lagCls = m.oracle_staleness_s > 4 ? 'stale' : '';
    const active = m.has_position ? '🎯' : '';
    return `
      <div class="market-row">
        <div class="market-q">${active} ${m.question}</div>
        <div class="market-stats">
          <span class="market-drift ${cls}">${d >= 0 ? '+' : ''}${d.toFixed(3)}%</span>
          <span class="market-ttr">${m.minutes_to_resolve.toFixed(0)}min</span>
          <span class="market-lag ${lagCls}">${m.oracle_staleness_s.toFixed(1)}s lag</span>
        </div>
      </div>
    `;
  }).join('');
}

function renderMarketTable(markets) {
  const tbody = document.getElementById('market-table-body');
  if (!markets.length) {
    tbody.innerHTML = '<tr><td colspan="4" class="empty-state">Scanning...</td></tr>';
    return;
  }
  tbody.innerHTML = markets.map(m => {
    const d = m.drift_pct;
    const cls = d > 0.18 ? 'green' : d < -0.18 ? 'pink' : '';
    return `
      <tr>
        <td style="max-width:100px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${m.question}</td>
        <td>${m.minutes_to_resolve.toFixed(0)}m</td>
        <td class="${cls}">${d >= 0 ? '+' : ''}${d.toFixed(3)}%</td>
        <td class="${m.oracle_staleness_s > 4 ? 'yellow' : ''}">${m.oracle_staleness_s.toFixed(1)}s</td>
      </tr>
    `;
  }).join('');
}

function renderExecLog(trades) {
  const el = document.getElementById('exec-log');
  if (!trades.length) {
    el.innerHTML = '<div class="empty-state">Waiting for trades...</div>';
    return;
  }
  el.innerHTML = trades.slice(0, 30).map(t => {
    const ts = new Date((t.ts || 0) * 1000).toISOString().slice(11, 19);
    const dir = t.direction || '?';
    return `
      <div class="log-row ${dir === 'YES' ? 'yes-side' : 'no-side'}">
        <span class="log-ts">${ts}</span>
        <span class="log-dir ${dir.toLowerCase()}">${dir}</span>
        <span class="log-mkt">${(t.market_question || t.market || '').slice(0, 55)}</span>
        <span class="log-size">$${(t.size_usdc || 0).toFixed(2)}</span>
      </div>
    `;
  }).join('');
}

// ── WebSocket ─────────────────────────────────────────────────────────────────
let ws;
let wsRetries = 0;

function connectWS() {
  ws = new WebSocket(WS_URL);

  ws.onopen = () => {
    wsRetries = 0;
    document.getElementById('live-dot').style.color = '#00e676';
    console.log('WS connected');
  };

  ws.onmessage = (e) => {
    try {
      const msg = JSON.parse(e.data);
      if (msg.type === 'state' && msg.data?.ok) {
        render(msg.data);
      }
    } catch (err) {
      console.error('WS parse error', err);
    }
  };

  ws.onclose = () => {
    document.getElementById('live-dot').style.color = '#ff3d57';
    wsRetries++;
    const delay = Math.min(wsRetries * 1000, 10000);
    console.log(`WS closed — reconnecting in ${delay}ms`);
    setTimeout(connectWS, delay);
  };

  ws.onerror = () => ws.close();
}

// ── Fallback REST poll ────────────────────────────────────────────────────────
async function pollState() {
  try {
    const r = await fetch(API_URL);
    const data = await r.json();
    if (data.ok) render(data);
  } catch (e) {
    console.warn('REST poll error', e);
  }
}

// Start
connectWS();
// Also poll REST as fallback every 3s (in case WS drops)
setInterval(pollState, 3000);
pollState();
