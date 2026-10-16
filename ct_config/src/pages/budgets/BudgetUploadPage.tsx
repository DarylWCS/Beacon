import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowLeft, Download, Upload } from 'lucide-react';
import { PageHeader } from '../../components/common/PageHeader';
import { Button } from '../../components/common/Button';
import { useBulkBudgets } from '../../hooks/useBudgets';
import { useNotificationStore } from '../../store/notifications';
import { budgetsApi, messageOf, problemsOf } from '../../api/budgets';
import { periodLabel, rowsFromCsv } from '../../lib/budgetPeriods';
import type { BudgetBulkResult, BudgetCreate } from '../../types/budget';

interface Problem { row: number | null; message: string }

/** FileReader rather than File.text(): the same in every browser and in jsdom. */
function readText(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result ?? ''));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(file);
  });
}

const card: React.CSSProperties = {
  background: 'var(--c-bg-card)', border: '1px solid var(--c-border)', borderRadius: 12, padding: 20, marginBottom: 16,
};
const th: React.CSSProperties = { textAlign: 'left', padding: '6px 10px', fontSize: 11, color: 'var(--c-text-muted)', textTransform: 'uppercase' };
const td: React.CSSProperties = { padding: '6px 10px', fontSize: 13, color: 'var(--c-text)', borderTop: '1px solid var(--c-border-light)' };

/**
 * Upload a CSV of budgets: parse and check it here, then ask the server for a dry run,
 * which applies every rule (unknown activity, overlaps with existing budgets). Apply
 * stays disabled until both are clean; the server then applies the file whole or not at all.
 */
export function BudgetUploadPage() {
  const navigate = useNavigate();
  const addNotification = useNotificationStore((s) => s.addNotification);
  const bulk = useBulkBudgets();
  const [fileName, setFileName] = useState('');
  const [rows, setRows] = useState<BudgetCreate[]>([]);
  const [problems, setProblems] = useState<Problem[]>([]);
  const [check, setCheck] = useState<BudgetBulkResult | null>(null);

  async function load(file: File) {
    setFileName(file.name);
    setCheck(null);
    const parsed = rowsFromCsv(await readText(file));
    setRows(parsed.rows);
    setProblems(parsed.problems);
    if (parsed.problems.length || parsed.rows.length === 0) return;
    try {
      const result = await bulk.mutateAsync({ rows: parsed.rows, dryRun: true });
      setCheck(result);
      setProblems(result.problems.map((p) => ({ row: p.row_index, message: p.message })));
    } catch (err) {
      setProblems(problemsOf(err).map((p) => ({ row: p.row_index, message: p.message }))
        .concat(problemsOf(err).length ? [] : [{ row: null, message: messageOf(err) }]));
    }
  }

  async function apply() {
    try {
      const r = await bulk.mutateAsync({ rows, dryRun: false });
      const counts = `${r.created} created, ${r.updated} updated, ${r.unchanged} unchanged`;
      addNotification(r.sync?.status === 'pending'
        ? { type: 'warning', duration: 12000, message: `Uploaded (${counts}), but ClickHouse did not take it yet. Use Resync on the Budgets page.` }
        : { type: 'success', message: `Uploaded: ${counts}.` });
      navigate('/budgets');
    } catch (err) {
      const p = problemsOf(err);
      setProblems(p.length ? p.map((x) => ({ row: x.row_index, message: x.message })) : [{ row: null, message: messageOf(err) }]);
      setCheck(null);
    }
  }

  const ready = rows.length > 0 && problems.length === 0 && check !== null && !bulk.isPending;
  const byRow = new Map<number, string[]>();
  for (const p of problems) if (p.row !== null) byRow.set(p.row, [...(byRow.get(p.row) ?? []), p.message]);
  const fileProblems = problems.filter((p) => p.row === null);

  return (
    <div>
      <PageHeader
        title="Upload budgets"
        description="One row per budget. A row whose warehouse, section, activity and period already exist replaces that budget's value."
        actions={
          <Button variant="ghost" onClick={() => navigate('/budgets')}>
            <ArrowLeft style={{ width: 15, height: 15 }} />
            Back
          </Button>
        }
      />

      <div style={card}>
        <div className="flex items-center" style={{ gap: 12, flexWrap: 'wrap' }}>
          <a href={budgetsApi.templateUrl()} download style={{ textDecoration: 'none' }}>
            <Button type="button" variant="secondary">
              <Download style={{ width: 15, height: 15 }} />
              Download template
            </Button>
          </a>
          <label className="flex items-center" style={{ gap: 8, fontSize: 13, color: 'var(--c-text-secondary)', cursor: 'pointer' }}>
            <Upload style={{ width: 15, height: 15 }} />
            <span>{fileName || 'Choose a CSV file'}</span>
            <input
              type="file"
              accept=".csv,text/csv"
              aria-label="CSV file"
              style={{ display: 'none' }}
              onChange={(e) => { const f = e.target.files?.[0]; if (f) void load(f); e.target.value = ''; }}
            />
          </label>
        </div>
        <p style={{ fontSize: 12, color: 'var(--c-text-muted)', margin: '12px 0 0' }}>
          Columns: company_code, facility_code, warehouse_code, section_code (blank = whole warehouse),
          activity_code, period_type (day, week or month), period_start (the day, the Monday, or the 1st),
          budget_value, notes.
        </p>
      </div>

      {(fileProblems.length > 0 || problems.length > 0) && (
        <div role="alert" style={{ ...card, borderColor: '#fecaca', background: '#fef2f2' }}>
          <p style={{ margin: '0 0 6px', fontSize: 13, fontWeight: 600, color: '#b91c1c' }}>
            {problems.length} problem(s). Fix the file and choose it again; nothing has been saved.
          </p>
          {fileProblems.map((p, i) => <p key={i} style={{ margin: 0, fontSize: 13, color: '#b91c1c' }}>{p.message}</p>)}
        </div>
      )}

      {check && problems.length === 0 && (
        <div role="status" style={{ ...card, borderColor: '#bbf7d0', background: '#f0fdf4' }}>
          <p style={{ margin: 0, fontSize: 13, color: '#166534' }}>
            Checked: {check.created} new, {check.updated} changed, {check.unchanged} unchanged. Nothing is saved until you apply.
          </p>
        </div>
      )}

      {rows.length > 0 && (
        <div style={{ ...card, padding: 0, overflow: 'auto' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead>
              <tr>
                <th style={th}>Row</th><th style={th}>Warehouse</th><th style={th}>Section</th><th style={th}>Activity</th>
                <th style={th}>Period</th><th style={th}>Budget</th><th style={th}>Problems</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => {
                const errs = byRow.get(i + 1);
                return (
                  <tr key={i} style={errs ? { background: '#fef2f2' } : undefined}>
                    <td style={td}>{i + 1}</td>
                    <td style={td}>{r.company_code} / {r.facility_code} / {r.warehouse_code}</td>
                    <td style={td}>{r.section_code || <span style={{ color: 'var(--c-text-muted)' }}>whole</span>}</td>
                    <td style={td}>{r.activity_code}</td>
                    <td style={td}>{periodLabel(r.period_type, r.period_start)}</td>
                    <td style={{ ...td, fontVariantNumeric: 'tabular-nums' }}>{r.budget_value}</td>
                    <td style={{ ...td, color: '#b91c1c' }}>{errs?.join('; ')}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <div className="flex justify-end">
        <Button onClick={apply} disabled={!ready} loading={bulk.isPending && check !== null}>
          Apply {rows.length > 0 ? `${rows.length} row(s)` : ''}
        </Button>
      </div>
    </div>
  );
}
