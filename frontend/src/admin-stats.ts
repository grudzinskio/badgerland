// Admin-only "Usage stats" dialog: the gateway's per-endpoint statistics.
import { apiFetch, apiJson } from './session';

type EndpointStats = {
  method: string;
  endpoint: string;
  requests: number;
  status_2xx: number;
  status_3xx: number;
  status_4xx: number;
  status_5xx: number;
  unauthorized: number;
  avg_ms: number | null;
  max_ms: number;
  last_seen: string;
};
type Stats = { generated_at: string; since: string | null; total_requests: number; endpoints: EndpointStats[] };

export function setupAdminStats(button: HTMLButtonElement): void {
  const dialog = document.createElement('dialog');
  dialog.className = 'stats-dialog';
  dialog.innerHTML = `
    <div class="stats-head">
      <h2>Usage by endpoint</h2>
      <div>
        <button type="button" data-action="refresh">Refresh</button>
        <button type="button" data-action="reset" title="Clear all statistics">Reset</button>
        <button type="button" data-action="close" aria-label="Close">×</button>
      </div>
    </div>
    <p class="stats-summary"></p>
    <div class="stats-table-wrap"><table>
      <thead><tr>
        <th>Endpoint</th><th>Requests</th><th>2xx</th><th>4xx</th><th>5xx</th>
        <th title="401/403: stopped by access control">Denied</th><th>Avg ms</th><th>Max ms</th>
      </tr></thead>
      <tbody></tbody>
    </table></div>`;
  document.body.appendChild(dialog);
  const tbody = dialog.querySelector('tbody')!;
  const summary = dialog.querySelector<HTMLParagraphElement>('.stats-summary')!;

  const cell = (row: HTMLTableRowElement, text: string, className = '') => {
    const td = row.insertCell();
    td.textContent = text;
    if (className) td.className = className;
  };

  const load = async () => {
    summary.textContent = 'Loading…';
    try {
      const stats = await apiJson<Stats>('/admin/stats');
      tbody.replaceChildren();
      for (const e of stats.endpoints) {
        const row = tbody.insertRow();
        cell(row, `${e.method} ${e.endpoint}`, 'endpoint');
        cell(row, e.requests.toLocaleString());
        cell(row, e.status_2xx.toLocaleString());
        cell(row, e.status_4xx.toLocaleString());
        cell(row, e.status_5xx.toLocaleString(), e.status_5xx ? 'bad' : '');
        cell(row, e.unauthorized.toLocaleString());
        cell(row, e.avg_ms?.toFixed(1) ?? '–');
        cell(row, e.max_ms.toFixed(1));
      }
      const since = stats.since ? new Date(stats.since).toLocaleString() : 'no requests yet';
      summary.textContent = `${stats.total_requests.toLocaleString()} requests since ${since}, all gateway replicas.`;
    } catch (err) {
      summary.textContent = `Couldn’t load statistics: ${(err as Error).message}`;
    }
  };

  dialog.addEventListener('click', async (e) => {
    const action = (e.target as HTMLElement).closest<HTMLButtonElement>('button')?.dataset.action;
    if (action === 'close') dialog.close();
    if (action === 'refresh') await load();
    if (action === 'reset' && confirm('Clear all usage statistics?')) {
      await apiFetch('/admin/stats', { method: 'DELETE' });
      await load();
    }
  });

  button.hidden = false;
  button.addEventListener('click', () => {
    dialog.showModal();
    void load();
  });
}
