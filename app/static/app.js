const fmtINR = (val) =>
  new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(val || 0);

let allAnomalies = [];
let charts = {};

function showBanner(msg, isError = false) {
  const el = document.getElementById('statusBanner');
  el.textContent = msg;
  el.className = isError
    ? 'rounded-lg px-4 py-2.5 text-sm border bg-rose-950/60 border-rose-800 text-rose-200'
    : 'rounded-lg px-4 py-2.5 text-sm border bg-emerald-950/60 border-emerald-800 text-emerald-200';
  el.classList.remove('hidden');
  setTimeout(() => el.classList.add('hidden'), 5000);
}

function destroyChart(key) {
  if (charts[key]) {
    charts[key].destroy();
  }
}

function renderMonthlyChart(trends) {
  destroyChart('monthly');
  const ctx = document.getElementById('monthlyChart');
  charts.monthly = new Chart(ctx, {
    type: 'bar',
    data: {
      labels: trends.map((t) => t.month),
      datasets: [
        {
          label: 'Total Spend (INR)',
          data: trends.map((t) => t.total_spend),
          backgroundColor: 'rgba(6, 182, 212, 0.45)',
          borderColor: 'rgb(6, 182, 212)',
          borderWidth: 1,
          yAxisID: 'y',
        },
        {
          label: 'Flagged Count',
          data: trends.map((t) => t.flagged_count),
          type: 'line',
          borderColor: 'rgb(244, 63, 94)',
          backgroundColor: 'rgba(244, 63, 94, 0.2)',
          tension: 0.3,
          yAxisID: 'y1',
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { labels: { color: '#cbd5e1', font: { size: 10 } } } },
      scales: {
        x: { ticks: { color: '#94a3b8', font: { size: 10 } }, grid: { color: '#1e293b' } },
        y: { ticks: { color: '#94a3b8', font: { size: 10 } }, grid: { color: '#1e293b' } },
        y1: { position: 'right', ticks: { color: '#fda4af', font: { size: 10 } }, grid: { display: false } },
      },
    },
  });
}

function renderDeptChart(depts) {
  destroyChart('dept');
  const ctx = document.getElementById('deptChart');
  charts.dept = new Chart(ctx, {
    type: 'bar',
    data: {
      labels: depts.map((d) => d.department),
      datasets: [
        {
          label: 'Flagged Exposure (INR)',
          data: depts.map((d) => d.flagged_spend),
          backgroundColor: 'rgba(245, 158, 11, 0.65)',
          borderColor: 'rgb(245, 158, 11)',
          borderWidth: 1,
        },
      ],
    },
    options: {
      indexAxis: 'y',
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { labels: { color: '#cbd5e1', font: { size: 10 } } } },
      scales: {
        x: { ticks: { color: '#94a3b8', font: { size: 10 } }, grid: { color: '#1e293b' } },
        y: { ticks: { color: '#cbd5e1', font: { size: 10 } }, grid: { color: '#1e293b' } },
      },
    },
  });
}

function renderBenfordChart(benford) {
  destroyChart('benford');
  const ctx = document.getElementById('benfordChart');
  charts.benford = new Chart(ctx, {
    type: 'bar',
    data: {
      labels: benford.digits.map((d) => `Digit ${d.digit}`),
      datasets: [
        {
          label: 'Actual %',
          data: benford.digits.map((d) => d.actual_pct),
          backgroundColor: 'rgba(16, 185, 129, 0.55)',
          borderColor: 'rgb(16, 185, 129)',
          borderWidth: 1,
        },
        {
          label: 'Benford Expected %',
          data: benford.digits.map((d) => d.expected_pct),
          type: 'line',
          borderColor: 'rgb(56, 189, 248)',
          tension: 0.25,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { labels: { color: '#cbd5e1', font: { size: 10 } } } },
      scales: {
        x: { ticks: { color: '#94a3b8', font: { size: 10 } }, grid: { color: '#1e293b' } },
        y: { ticks: { color: '#94a3b8', font: { size: 10 } }, grid: { color: '#1e293b' } },
      },
    },
  });
}

function renderAnomalyTable() {
  const sev = document.getElementById('severityFilter').value;
  const q = document.getElementById('searchInput').value.trim().toLowerCase();
  const tbody = document.getElementById('anomalyTableBody');

  const filtered = allAnomalies.filter((a) => {
    if (sev && a.severity !== sev) return false;
    if (q && !`${a.tx_id} ${a.vendor_name} ${a.department} ${a.triggered_rules.join(' ')}`.toLowerCase().includes(q)) {
      return false;
    }
    return true;
  });

  if (!filtered.length) {
    tbody.innerHTML = '<tr><td colspan="5" class="px-3 py-6 text-center text-slate-400">No anomalies match current filters.</td></tr>';
    return;
  }

  tbody.innerHTML = filtered
    .map((a) => {
      const sevStyle =
        a.severity === 'HIGH'
          ? 'bg-rose-950/80 text-rose-300 border-rose-800'
          : a.severity === 'MEDIUM'
          ? 'bg-amber-950/80 text-amber-300 border-amber-800'
          : 'bg-slate-800 text-slate-300 border-slate-700';
      return `
        <tr class="hover:bg-slate-900/60 transition">
          <td class="px-3 py-2.5 align-top">
            <div class="font-semibold text-white">${a.tx_id}</div>
            <div class="text-[11px] text-slate-400">${a.tx_date} · ${String(a.posting_hour).padStart(2, '0')}:00</div>
          </td>
          <td class="px-3 py-2.5 align-top">
            <div class="font-medium text-slate-200">${a.vendor_name}</div>
            <div class="text-[11px] text-slate-400">${a.department}</div>
          </td>
          <td class="px-3 py-2.5 text-right align-top font-mono text-slate-100">${fmtINR(a.amount)}</td>
          <td class="px-3 py-2.5 align-top">
            <span class="inline-block px-1.5 py-0.5 text-[10px] font-semibold rounded border ${sevStyle}">
              ${a.severity} (${a.risk_score})
            </span>
            <div class="text-[10px] text-cyan-300 mt-1">${a.triggered_rules.join(', ')}</div>
          </td>
          <td class="px-3 py-2.5 text-right align-top">
            <button onclick="investigateTx('${a.tx_id}')" class="px-2.5 py-1 rounded bg-cyan-950 hover:bg-cyan-900 border border-cyan-800 text-[11px] text-cyan-200 transition">
              Investigate
            </button>
          </td>
        </tr>
      `;
    })
    .join('');
}

async function runAgent(payload) {
  const out = document.getElementById('agentOutput');
  const badge = document.getElementById('agentModeBadge');
  badge.textContent = 'Running...';
  out.innerHTML = '<p class="text-cyan-300 animate-pulse">Running multi-step Audit Agent tools...</p>';

  const res = await fetch('/api/agent/investigate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) {
    badge.textContent = 'Error';
    out.innerHTML = `<p class="text-rose-400">${data.detail || 'Investigation failed.'}</p>`;
    return;
  }

  const { memo, trace } = data;
  badge.textContent = memo.engine_mode === 'llm_tool_calling' ? 'LLM Agent' : 'Playbook Agent';

  const traceHtml = trace
    .map(
      (t) => `
      <div class="border-l-2 border-cyan-600 pl-2.5 py-1">
        <div class="text-[11px] font-semibold text-cyan-300">Step ${t.step}: ${t.tool_name}</div>
        <div class="text-[11px] text-slate-400">${t.observation_summary}</div>
      </div>`
    )
    .join('');

  const policyHtml = memo.violated_policies
    .map(
      (p) => `
      <div class="bg-slate-900/90 border border-slate-800 rounded p-2">
        <div class="font-semibold text-amber-300">${p.clause_id}: ${p.title}</div>
        <div class="text-[11px] text-slate-400 mt-0.5">${p.excerpt}</div>
      </div>`
    )
    .join('');

  out.innerHTML = `
    <div class="space-y-3">
      <div>
        <div class="text-sm font-semibold text-white">${memo.finding_title}</div>
        <div class="text-[11px] text-amber-300 mt-0.5">Exposure: ${fmtINR(memo.financial_exposure)} | Severity: ${memo.severity}</div>
        <p class="text-slate-300 mt-1.5 leading-relaxed">${memo.executive_summary}</p>
      </div>
      <div>
        <div class="text-[11px] uppercase tracking-wider text-slate-400 mb-1">Evidence Trail</div>
        <ul class="list-disc pl-4 space-y-1 text-slate-300">
          ${memo.evidence_points.map((e) => `<li>${e}</li>`).join('')}
        </ul>
      </div>
      <div>
        <div class="text-[11px] uppercase tracking-wider text-slate-400 mb-1">Cited Audit Policies (RAG)</div>
        <div class="space-y-1.5">${policyHtml || '<p class="text-slate-400">No direct violation matched.</p>'}</div>
      </div>
      <div>
        <div class="text-[11px] uppercase tracking-wider text-slate-400 mb-1">Recommended Actions</div>
        <ul class="list-disc pl-4 space-y-1 text-emerald-300">
          ${memo.recommended_actions.map((a) => `<li>${a}</li>`).join('')}
        </ul>
      </div>
      <div>
        <div class="text-[11px] uppercase tracking-wider text-slate-400 mb-1">Agent Tool-Call Trace</div>
        <div class="space-y-1.5">${traceHtml}</div>
      </div>
    </div>
  `;
}

window.investigateTx = (txId) => runAgent({ tx_id: txId });

async function executeSql() {
  const sql = document.getElementById('sqlInput').value;
  const box = document.getElementById('sqlResultBox');
  const res = await fetch('/api/sql/query', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ sql }),
  });
  const data = await res.json();
  if (!res.ok) {
    box.innerHTML = `<div class="text-rose-400 bg-rose-950/40 border border-rose-800 rounded p-2">${data.detail}</div>`;
    return;
  }
  if (!data.rows.length) {
    box.innerHTML = '<div class="text-slate-400">Query returned 0 rows.</div>';
    return;
  }
  const headers = data.columns.map((c) => `<th class="px-2.5 py-1.5 text-left text-slate-300">${c}</th>`).join('');
  const body = data.rows
    .map(
      (r) =>
        `<tr class="border-t border-slate-800">${data.columns
          .map((c) => `<td class="px-2.5 py-1.5 text-slate-200 font-mono">${r[c]}</td>`)
          .join('')}</tr>`
    )
    .join('');
  box.innerHTML = `<table class="w-full border border-slate-800 rounded-lg bg-slate-950/60"><thead class="bg-slate-900"><tr>${headers}</tr></thead><tbody>${body}</tbody></table>`;
}

async function loadDashboard() {
  const [ovRes, benRes, anomRes] = await Promise.all([
    fetch('/api/analytics/overview'),
    fetch('/api/analytics/benford'),
    fetch('/api/analytics/anomalies'),
  ]);
  const overview = await ovRes.json();
  const benford = await benRes.json();
  allAnomalies = await anomRes.json();

  document.getElementById('kpiTotalSpend').textContent = fmtINR(overview.total_spend);
  document.getElementById('kpiTotalTx').textContent = `${overview.total_transactions} ledger entries`;
  document.getElementById('kpiFlaggedSpend').textContent = fmtINR(overview.flagged_spend);
  document.getElementById('kpiAnomalyRate').textContent = `${overview.flagged_transactions} flagged (${overview.anomaly_rate_pct}%)`;
  document.getElementById('kpiHighSev').textContent = overview.high_severity_count;
  document.getElementById('kpiTopDept').textContent = `Top risk dept: ${overview.top_risk_department}`;
  document.getElementById('kpiBenford').textContent = benford.conformity_level;
  document.getElementById('kpiBenfordMad').textContent = `MAD: ${benford.mean_absolute_deviation} | Chi²: ${benford.chi_square}`;

  renderMonthlyChart(overview.monthly_trends);
  renderDeptChart(overview.department_kpis);
  renderBenfordChart(benford);
  renderAnomalyTable();
  executeSql();
}

document.getElementById('severityFilter').addEventListener('change', renderAnomalyTable);
document.getElementById('searchInput').addEventListener('input', renderAnomalyTable);
document.getElementById('runSqlBtn').addEventListener('click', executeSql);

document.getElementById('agentForm').addEventListener('submit', (e) => {
  e.preventDefault();
  const q = document.getElementById('agentQuestionInput').value.trim();
  if (q) runAgent({ question: q });
});

document.querySelectorAll('.quick-ask').forEach((btn) => {
  btn.addEventListener('click', () => {
    const q = btn.getAttribute('data-q');
    document.getElementById('agentQuestionInput').value = q;
    runAgent({ question: q });
  });
});

document.getElementById('csvUploadInput').addEventListener('change', async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  const form = new FormData();
  form.append('file', file);
  const res = await fetch('/api/ingest', { method: 'POST', body: form });
  const data = await res.json();
  if (!res.ok) {
    showBanner(data.detail || 'Upload failed', true);
    return;
  }
  showBanner(data.message);
  await loadDashboard();
});

document.getElementById('resetSampleBtn').addEventListener('click', async () => {
  const res = await fetch('/api/reset-sample', { method: 'POST' });
  const data = await res.json();
  showBanner(data.message);
  await loadDashboard();
});

loadDashboard();
