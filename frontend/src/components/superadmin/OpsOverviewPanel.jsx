import { useCallback, useEffect, useState } from 'react';
import api from '../../lib/api';
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';

const eur = (v) => (v === null || v === undefined ? 'desconhecido' : `${Number(v).toFixed(4).replace('.', ',')} €`);
const costCell = (r) => (
  <span data-testid="cost-cell">
    {eur(r.cost_eur_known)}
    {r.calls_cost_unknown > 0 && <span className="text-amber-700"> (parcial: {r.calls_cost_unknown} sem custo conhecido)</span>}
  </span>
);

function Table({ testid, cols, rows }) {
  return (
    <table className="w-full text-sm" data-testid={testid}>
      <thead><tr className="text-left text-muted-foreground">{cols.map((c) => <th key={c[0]} className="py-1 pr-3">{c[0]}</th>)}</tr></thead>
      <tbody>
        {rows.length === 0 && <tr><td colSpan={cols.length} className="py-2 text-muted-foreground">Sem chamadas no período.</td></tr>}
        {rows.map((r, i) => <tr key={i} className="border-t">{cols.map((c) => <td key={c[0]} className="py-1 pr-3">{c[1](r)}</td>)}</tr>)}
      </tbody>
    </table>
  );
}

// Painel operacional (só Super Admin; a decisão é do servidor). Só metadados: sem conteúdo de prompts.
export default function OpsOverviewPanel() {
  const [data, setData] = useState(null);
  const [days, setDays] = useState(30);
  const [err, setErr] = useState('');

  const load = useCallback(async () => {
    try { const { data: d } = await api.get(`/superadmin/ops-overview?days=${days}`); setData(d); setErr(''); }
    catch { setErr('Não foi possível carregar o painel operacional.'); }
  }, [days]);
  useEffect(() => { load(); }, [load]);

  if (err) return <p data-testid="ops-error" className="text-sm text-red-600">{err}</p>;
  if (!data) return <p className="text-sm text-muted-foreground">A carregar…</p>;
  const a = data.accounts, ai = data.ai, real = ai.real;
  const callsCols = (label, key) => [
    [label, (r) => r[key] ?? r.model], ['Chamadas', (r) => r.calls], ['Custo (€)', costCell],
    ['Medido/Estimado/Desconhecido', (r) => `${r.calls_cost_measured}/${r.calls_cost_estimated}/${r.calls_cost_unknown}`],
  ];
  return (
    <div className="space-y-4" data-testid="ops-overview">
      <div className="flex items-center gap-2 text-sm">
        <label htmlFor="ops-days">Período</label>
        <select id="ops-days" data-testid="ops-days" value={days} onChange={(e) => setDays(Number(e.target.value))} className="border rounded px-2 py-1">
          {[7, 30, 90].map((d) => <option key={d} value={d}>{d} dias (UTC)</option>)}
        </select>
      </div>
      <Card>
        <CardHeader><CardTitle>Contas</CardTitle><CardDescription>{a.note}</CardDescription></CardHeader>
        <CardContent className="grid grid-cols-2 md:grid-cols-4 gap-3 text-sm" data-testid="ops-accounts">
          <div>Empresas: <b data-testid="ops-total">{a.total}</b></div>
          <div>Ativas: <b data-testid="ops-active">{a.active}</b></div>
          <div>Suspensas: <b>{a.suspended}</b></div>
          <div>Sem plano: <b>{a.pending_plan}</b></div>
          <div>Start: <b data-testid="ops-start">{a.by_plan.start}</b></div>
          <div>Pro: <b data-testid="ops-pro">{a.by_plan.pro}</b></div>
          <div>Complete: <b data-testid="ops-complete">{a.by_plan.complete}</b></div>
          <div>Período expirado: <b>{a.expired_period}</b></div>
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle>Demonstrações (separadas)</CardTitle></CardHeader>
        <CardContent className="text-sm" data-testid="ops-demos">
          Ativas: <b>{data.demos.active}</b> · Terminadas: <b>{data.demos.ended}</b> · Fora das contas e da receita.
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Consumo de IA (contas reais)</CardTitle>
          <CardDescription data-testid="ops-ai-note">
            Tarifa {ai.tariff_version} · perfil {ai.estimate_profile_version}. Custo «desconhecido» nunca é somado como zero.
            Chamadas contadas na autorização. Sem conteúdo de prompts. IA real das demos desligada.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="text-sm">Total: <b data-testid="ops-ai-total">{real.total.calls}</b> chamadas · custo {costCell(real.total)} · negadas/bloqueadas: {real.denied_or_blocked_calls}</div>
          <Table testid="ops-daily" cols={[['Dia (UTC)', (r) => r.day], ['Chamadas', (r) => r.calls], ['Custo (€)', costCell]]} rows={real.daily} />
          <h4 className="font-medium text-sm">Ranking por modelo</h4>
          <Table testid="ops-models" cols={[['Modelo', (r) => `${r.model}${r.priced ? '' : ' (sem tarifa)'}`], ...callsCols('', 'x').slice(1)]} rows={real.ranking_by_model} />
          <h4 className="font-medium text-sm">Ranking por funcionalidade</h4>
          <Table testid="ops-features" cols={callsCols('Funcionalidade', 'feature')} rows={real.ranking_by_feature} />
          <p className="text-xs text-muted-foreground">Demonstrações: {ai.demo.total.calls} chamadas reais · {ai.demo.denied_or_blocked_calls} bloqueadas.</p>
        </CardContent>
      </Card>
    </div>
  );
}
