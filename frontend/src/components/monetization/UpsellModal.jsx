import { useNavigate } from 'react-router-dom';
import { Sparkles, Lock, ArrowRight, CheckCircle2 } from 'lucide-react';
import { useEntitlements, PRO_PRICE, COMPLETE_PRICE } from '../../contexts/EntitlementsContext';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogTitle, DialogDescription } from '@/components/ui/dialog';

export function UpsellModal() {
  const navigate = useNavigate();
  const { upsellModal, closeUpsell, trackEvent, entitlements, planExpired } = useEntitlements();

  const isCompleteTarget = upsellModal.targetPlan === 'complete';
  const targetPlanName = isCompleteTarget ? 'Domus Complete' : 'Domus Pro';
  const targetPrice = isCompleteTarget ? COMPLETE_PRICE : PRO_PRICE;
  const modules = Object.values(entitlements?.ai_modules || {}).filter(
    (m) => isCompleteTarget || m.min_plan === 'pro',
  );

  const handleSeePlans = () => {
    trackEvent('locked_feature_cta', upsellModal.targetPlan, upsellModal.featureKey, { from: 'upsell_modal' });
    closeUpsell();
    navigate('/planos');
  };

  // Dialog Radix: empilha corretamente por cima de outros diálogos abertos (ex.: edição de orçamento)
  // sem os fechar nem perder o que o utilizador já preencheu.
  return (
    <Dialog open={upsellModal.open} onOpenChange={(o) => { if (!o) closeUpsell(); }}>
      <DialogContent data-testid="upsell-modal" className="z-[60] max-w-lg rounded-3xl border border-yellow-400/30 bg-zinc-950 p-6 sm:p-8 text-center">
        <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-yellow-400/10 border border-yellow-400/30 text-yellow-400">
          <Sparkles size={28} />
        </div>
        <div className="mx-auto inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-yellow-400/10 border border-yellow-400/20 text-[11px] font-extrabold uppercase tracking-wider text-yellow-400">
          <Lock size={12} /> Módulo de IA · {targetPlanName}
        </div>
        <DialogTitle className="text-xl sm:text-2xl font-black text-white tracking-tight text-center">{upsellModal.title}</DialogTitle>
        <DialogDescription className="text-sm text-zinc-400 leading-relaxed max-w-md mx-auto text-center">{upsellModal.description}</DialogDescription>
        {planExpired && (
          <p className="text-xs text-amber-300">O seu período anterior terminou. Mantém o acesso Start e todos os dados; para voltar à IA, peça a renovação.</p>
        )}

        <div className="rounded-2xl border border-zinc-800 bg-zinc-900/60 p-4 text-left space-y-2">
          <p className="text-xs font-bold text-zinc-300 uppercase tracking-wider">
            {targetPlanName} · {targetPrice} por 30 dias · {modules.length} módulos de IA
          </p>
          {modules.map((m) => (
            <div key={m.name} className="flex items-center gap-2 text-xs text-zinc-300">
              <CheckCircle2 size={14} className="text-yellow-400 shrink-0" />
              <span>{m.name}</span>
            </div>
          ))}
          <p className="text-[11px] text-zinc-500 pt-1">Renovação manual, sem renovação automática. O Start e os seus fluxos manuais mantêm-se sempre.</p>
        </div>

        <div className="space-y-2.5">
          <Button onClick={handleSeePlans} className="w-full h-12 rounded-2xl bg-yellow-400 hover:bg-yellow-500 text-zinc-950 font-black text-sm flex items-center justify-center gap-2">
            Ver planos <ArrowRight size={16} />
          </Button>
          <button onClick={closeUpsell} className="text-xs text-zinc-500 hover:text-zinc-400 font-medium py-1 transition">
            Agora não, continuar com o fluxo manual
          </button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
