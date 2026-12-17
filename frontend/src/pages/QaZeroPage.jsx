import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import api from '../lib/api';
import { Button } from '@/components/ui/button';

// Página de QA (sem ligação no menu): reivindicar o token de uso único e abrir o Checkout Stripe de 0 € do Start.
// Só funciona com o percurso ligado no servidor; desligado, o servidor responde 404 e a página diz-o.
export default function QaZeroPage() {
  const [status, setStatus] = useState(null);
  const [token, setToken] = useState('');
  const [busy, setBusy] = useState(false);

  const load = () => api.get('/billing/qa-zero/status').then((r) => setStatus(r.data)).catch(() => setStatus({ enabled: false }));
  useEffect(() => { load(); }, []);

  const msg = (e, fb) => { const d = e?.response?.data?.detail; return (d && typeof d === 'object' ? d.message : d) || fb; };

  const claim = async () => {
    setBusy(true);
    try { await api.post('/billing/qa-zero/claim', { token: token.trim() }); setToken(''); toast.success('Token reivindicado para esta conta.'); await load(); }
    catch (e) { toast.error(msg(e, 'Token inválido, usado ou expirado.')); }
    finally { setBusy(false); }
  };

  const open = async () => {
    setBusy(true);
    try {
      const { data } = await api.post('/billing/qa-zero/checkout');
      if (data?.url) { window.location.assign(data.url); return; }
      toast.error('Não foi possível abrir o checkout.');
    } catch (e) { toast.error(msg(e, 'Não foi possível abrir o checkout.')); }
    finally { setBusy(false); }
  };

  if (!status) return <div className="p-8 text-zinc-300"><Loader2 className="h-5 w-5 animate-spin" /></div>;
  return (
    <div data-testid="qa-zero-page" className="mx-auto max-w-lg space-y-4 p-6 text-zinc-100">
      <h1 className="text-xl font-black">Teste de checkout (QA)</h1>
      {!status.enabled ? (
        <p data-testid="qa-zero-off" className="text-sm text-zinc-400">Este percurso não está disponível.</p>
      ) : status.bound ? (
        <div className="space-y-3">
          <p className="text-sm text-zinc-300">Estado: {status.state}. Start 15,90 € com cupão de 100 %: total 0 €. O plano só é ativado depois de o Stripe confirmar.</p>
          {!['redeemed', 'redeeming'].includes(status.state) && <Button data-testid="qa-zero-open" disabled={busy} onClick={open}>{busy ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Abrir checkout de 0 €'}</Button>}
        </div>
      ) : (
        <div className="space-y-3">
          <p className="text-sm text-zinc-300">Cole o token privado de uso único. Fica ligado a esta conta nova.</p>
          <input data-testid="qa-zero-token" value={token} onChange={(e) => setToken(e.target.value)} autoComplete="off" spellCheck={false}
            className="w-full rounded-md border border-zinc-700 bg-zinc-900 p-2 text-sm" />
          <Button data-testid="qa-zero-claim" disabled={busy || !token.trim()} onClick={claim}>Reivindicar</Button>
        </div>
      )}
    </div>
  );
}
