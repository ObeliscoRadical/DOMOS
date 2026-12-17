import { useCallback, useEffect, useState } from 'react';
import { toast } from 'sonner';
import api from '../../lib/api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';

const fmtLeft = (s) => {
  if (!s || s <= 0) return 'terminada';
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  return `${h} h ${String(m).padStart(2, '0')} min`;
};

// Criar demonstração de 24 horas (só Super Admin; a decisão é do servidor). A palavra-passe só aparece UMA vez.
export default function DemosPanel() {
  const [demos, setDemos] = useState([]);
  const [busy, setBusy] = useState(false);
  const [creds, setCreds] = useState(null);
  const [aiInfo, setAiInfo] = useState(null);
  const [aiReal, setAiReal] = useState(false);

  const load = useCallback(async () => {
    try { const { data } = await api.get('/superadmin/demos'); setDemos(data.demos || []); setAiInfo(data.ai || null); } catch { /* sem permissão ou offline */ }
  }, []);
  useEffect(() => { load(); const t = setInterval(load, 30000); return () => clearInterval(t); }, [load]);

  const create = async () => {
    if (busy) return;
    setBusy(true);
    try {
      const { data } = await api.post('/superadmin/demos', { ai_real: !!(aiReal && aiInfo && aiInfo.real_ai_available) });
      setCreds(data);
      await load();
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Não foi possível criar a demonstração.');
    } finally { setBusy(false); }
  };

  const revoke = async (id) => {
    if (!window.confirm('Terminar já esta demonstração? A conta e os dados dela serão eliminados.')) return;
    try { await api.post(`/superadmin/demos/${id}/revoke`); toast.success('Demonstração terminada.'); await load(); }
    catch { toast.error('Não foi possível terminar a demonstração.'); }
  };

  const copy = (text) => navigator.clipboard?.writeText(text).then(() => toast.success('Copiado.'), () => {});

  return (
    <div className="space-y-4" data-testid="demos-panel">
      <Card className="border-zinc-800 bg-zinc-900/60">
        <CardHeader>
          <CardTitle className="text-white text-lg">Demonstração de 24 horas</CardTitle>
          <CardDescription className="text-zinc-400">
            Cria uma empresa nova e isolada, vazia, com todos os módulos do plano Complete, sem compra nem cobrança. Termina sozinha 24 h
            depois (não é renovável) e é eliminada com todos os seus dados. As integrações externas (Telegram, e-mail, push) ficam desligadas
            e a IA real só funciona se estiver validada para demonstrações.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          {aiInfo && aiInfo.real_ai_available ? (
            <label className="flex items-center gap-2 text-sm text-zinc-300" data-testid="demo-ai-real-option">
              <input type="checkbox" checked={aiReal} onChange={(e) => setAiReal(e.target.checked)} />
              Ativar IA real nesta demonstração (máx. {aiInfo.limits.max_calls} chamadas e {aiInfo.limits.max_cost_eur} € estimados)
            </label>
          ) : (
            <p className="text-xs text-zinc-500" data-testid="demo-ai-off-note">IA real desligada nas demonstrações (modo seguro por omissão): os módulos de IA respondem «não ativa».</p>
          )}
          <Button data-testid="create-demo-button" onClick={create} disabled={busy} className="rounded-xl">
            {busy ? 'A criar…' : 'Criar demonstração de 24 horas'}
          </Button>
        </CardContent>
      </Card>

      <Card className="border-zinc-800 bg-zinc-900/60">
        <CardContent className="p-0 overflow-x-auto">
          <table className="w-full text-sm" data-testid="demos-table">
            <thead><tr className="text-left text-xs uppercase tracking-wider text-zinc-500">
              <th className="p-3">Criada</th><th className="p-3">Termina (UTC)</th><th className="p-3">Tempo restante</th><th className="p-3">Estado</th><th className="p-3" />
            </tr></thead>
            <tbody>
              {demos.length === 0 && <tr><td colSpan={5} className="p-6 text-center text-zinc-500">Ainda não há demonstrações.</td></tr>}
              {demos.map((d) => (
                <tr key={d.demo_id} data-testid={`demo-row-${d.demo_id}`} className="border-t border-zinc-800 text-zinc-200">
                  <td className="p-3">{new Date(d.created_at).toLocaleString('pt-PT')}</td>
                  <td className="p-3">{(d.expires_at || '').replace('T', ' ').slice(0, 16)}</td>
                  <td className="p-3">{fmtLeft(d.seconds_left)}</td>
                  <td className="p-3">{d.status === 'purged' ? 'eliminada' : d.status}</td>
                  <td className="p-3 text-right">
                    {d.seconds_left > 0 && <Button size="sm" variant="outline" onClick={() => revoke(d.demo_id)} data-testid={`revoke-demo-${d.demo_id}`}>Terminar já</Button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </CardContent>
      </Card>

      <Dialog open={!!creds} onOpenChange={(o) => { if (!o) setCreds(null); }}>
        <DialogContent className="bg-zinc-950 border-zinc-800 text-zinc-100" data-testid="demo-credentials-dialog">
          <DialogHeader>
            <DialogTitle>Acesso de demonstração criado</DialogTitle>
            <DialogDescription className="text-amber-300">
              Guarde agora estes dados: a palavra-passe só é mostrada uma vez e não pode ser recuperada.
            </DialogDescription>
          </DialogHeader>
          {creds && (
            <div className="space-y-3 text-sm">
              {[['Endereço', (creds.login_url || '').startsWith('http') ? creds.login_url : `${window.location.origin}/`], ['E-mail', creds.email], ['Palavra-passe', creds.password]].map(([k, v]) => (
                <div key={k} className="flex items-center justify-between gap-3 rounded-lg border border-zinc-800 p-3">
                  <div><div className="text-xs text-zinc-500">{k}</div><div className="font-mono break-all" data-testid={`demo-cred-${k}`}>{v}</div></div>
                  <Button size="sm" variant="outline" onClick={() => copy(v)}>Copiar</Button>
                </div>
              ))}
              <p className="text-xs text-zinc-400">Válida até {(creds.expires_at || '').replace('T', ' ').slice(0, 16)} UTC. Não renovável.</p>
              <Button onClick={() => setCreds(null)} className="w-full">Já guardei</Button>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
