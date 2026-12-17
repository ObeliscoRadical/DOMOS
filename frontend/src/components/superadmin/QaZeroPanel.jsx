import { useCallback, useEffect, useState } from 'react';
import { toast } from 'sonner';
import api from '../../lib/api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';

// Emissão/revogação de tokens do checkout QA de 0 € (só Super Admin; a decisão é do servidor). O token só aparece UMA vez.
export default function QaZeroPanel() {
  const [enabled, setEnabled] = useState(null);
  const [tokens, setTokens] = useState([]);
  const [fresh, setFresh] = useState(null);
  const [ttl, setTtl] = useState(2);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const { data: st } = await api.get('/superadmin/qa-zero/state');
      setEnabled(!!st.enabled);
      if (st.enabled) { const { data } = await api.get('/superadmin/qa-zero/tokens'); setTokens(data.tokens || []); }
    } catch { setEnabled(false); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const issue = async () => {
    if (busy) return;
    setBusy(true);
    try {
      const { data } = await api.post('/superadmin/qa-zero/tokens', { ttl_hours: Number(ttl) || 2 });
      setFresh(data); await load();
    } catch (e) { toast.error(e?.response?.data?.detail || 'Não foi possível emitir o token.'); }
    finally { setBusy(false); }
  };
  const revoke = async (id) => {
    if (!window.confirm('Revogar este token? A sessão de checkout aberta (se existir) será expirada no Stripe.')) return;
    try {
      const { data } = await api.post(`/superadmin/qa-zero/tokens/${id}/revoke`);
      toast.success(`Revogados: ${data.revoked} · sessões Stripe expiradas: ${data.stripe_sessions_expired}`);
      await load();
    } catch (e) { toast.error(e?.response?.data?.detail || 'Não foi possível revogar.'); }
  };
  const copy = async () => { try { await navigator.clipboard.writeText(fresh.token); toast.success('Copiado.'); } catch { toast.error('Copie manualmente.'); } };

  return (
    <Card data-testid="qa-zero-panel" className="bg-zinc-900 border-zinc-800">
      <CardHeader>
        <CardTitle className="text-white text-base">Checkout QA de 0 € (só Start, conta nova)</CardTitle>
        <CardDescription>Token privado de uso único. Depois de emitido, o Diego regista uma conta nova, entra e abre /qa-start.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {enabled === false && <p data-testid="qa-zero-admin-off" className="text-sm text-zinc-400">Percurso desligado no servidor (QA_ZERO_CHECKOUT_ENABLED).</p>}
        {enabled && (
          <>
            <div className="flex items-center gap-3">
              <label className="text-xs text-zinc-400">Validade (horas, máx. 72)
                <input data-testid="qa-zero-ttl" type="number" min="1" max="72" value={ttl} onChange={(e) => setTtl(e.target.value)}
                  className="ml-2 w-20 rounded-md border border-zinc-700 bg-zinc-950 p-1 text-sm text-white" />
              </label>
              <Button data-testid="qa-zero-issue" disabled={busy} onClick={issue}>Emitir token</Button>
            </div>
            {fresh && (
              <div data-testid="qa-zero-fresh" className="rounded-xl border border-yellow-400/40 bg-yellow-400/10 p-3 text-sm text-yellow-100 space-y-2">
                <p>Guarde agora: não volta a ser mostrado. Válido até {new Date(fresh.expires_at).toLocaleString('pt-PT')}.</p>
                <code data-testid="qa-zero-token-value" className="block break-all rounded bg-zinc-950 p-2 text-xs">{fresh.token}</code>
                <div className="flex gap-2"><Button size="sm" onClick={copy}>Copiar</Button><Button size="sm" variant="outline" onClick={() => setFresh(null)}>Esconder</Button></div>
              </div>
            )}
            <table className="w-full text-xs text-zinc-300" data-testid="qa-zero-tokens">
              <thead><tr className="text-left text-zinc-500"><th>Token</th><th>Estado</th><th>Expira</th><th /></tr></thead>
              <tbody>
                {tokens.map((t) => (
                  <tr key={t.token_id} data-testid={`qa-zero-row-${t.token_id}`}>
                    <td>{t.token_id}…</td><td>{t.state}</td><td>{new Date(t.expires_at).toLocaleString('pt-PT')}</td>
                    <td>{['issued', 'claimed', 'session_created'].includes(t.state) && <Button size="sm" variant="outline" data-testid={`qa-zero-revoke-${t.token_id}`} onClick={() => revoke(t.token_id)}>Revogar</Button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </CardContent>
    </Card>
  );
}
