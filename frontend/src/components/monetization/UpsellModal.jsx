import { useNavigate } from 'react-router-dom';
import { Sparkles, Lock, ArrowRight, X, CheckCircle2 } from 'lucide-react';
import { useEntitlements } from '../../contexts/EntitlementsContext';
import { Button } from '@/components/ui/button';

export function UpsellModal() {
  const navigate = useNavigate();
  const { upsellModal, closeUpsell, trackEvent } = useEntitlements();

  if (!upsellModal.open) return null;

  const isCompleteTarget = upsellModal.targetPlan === 'complete';
  const targetPlanName = isCompleteTarget ? 'DOMOS Complete' : 'DOMOS Pro';
  const targetPrice = isCompleteTarget ? '€59,90' : '€29,90';

  const handleUpgradeClick = () => {
    trackEvent('upgrade_started', upsellModal.targetPlan, upsellModal.featureKey, { from: 'upsell_modal' });
    closeUpsell();
    navigate('/planos');
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/80 backdrop-blur-sm animate-in fade-in duration-200">
      <div className="relative w-full max-w-lg overflow-hidden rounded-3xl border border-yellow-400/30 bg-zinc-950 p-6 sm:p-8 shadow-[0_0_50px_rgba(250,204,21,0.15)] text-center">
        
        {/* Close Button */}
        <button
          onClick={closeUpsell}
          className="absolute right-4 top-4 rounded-full p-2 text-zinc-400 hover:bg-zinc-900 hover:text-white transition"
        >
          <X size={18} />
        </button>

        {/* Icon Header */}
        <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-yellow-400/10 border border-yellow-400/30 text-yellow-400">
          <Sparkles size={28} />
        </div>

        {/* Badge */}
        <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-yellow-400/10 border border-yellow-400/20 text-[11px] font-extrabold uppercase tracking-wider text-yellow-400 mb-3">
          <Lock size={12} /> Disponível no {targetPlanName}
        </div>

        {/* Title & Description */}
        <h3 className="text-xl sm:text-2xl font-black text-white tracking-tight">
          {upsellModal.title}
        </h3>
        <p className="mt-2 text-sm text-zinc-400 leading-relaxed max-w-md mx-auto">
          {upsellModal.description}
        </p>

        {/* Value Box */}
        <div className="my-6 rounded-2xl border border-zinc-800 bg-zinc-900/60 p-4 text-left space-y-2.5">
          <p className="text-xs font-bold text-zinc-300 uppercase tracking-wider">O que desbloqueia ao evoluir de plano:</p>
          {isCompleteTarget ? (
            <>
              <div className="flex items-center gap-2 text-xs text-zinc-300">
                <CheckCircle2 size={14} className="text-yellow-400 shrink-0" />
                <span>Multisserviços ilimitados (todas as atividades sem restrições)</span>
              </div>
              <div className="flex items-center gap-2 text-xs text-zinc-300">
                <CheckCircle2 size={14} className="text-yellow-400 shrink-0" />
                <span>CFO Virtual com IA, Contabilista e Reconciliação Bancária</span>
              </div>
              <div className="flex items-center gap-2 text-xs text-zinc-300">
                <CheckCircle2 size={14} className="text-yellow-400 shrink-0" />
                <span>Processamento de Salários, Créditos e Ponto de Equilíbrio</span>
              </div>
            </>
          ) : (
            <>
              <div className="flex items-center gap-2 text-xs text-zinc-300">
                <CheckCircle2 size={14} className="text-yellow-400 shrink-0" />
                <span>Até 3 atividades profissionais simultâneas</span>
              </div>
              <div className="flex items-center gap-2 text-xs text-zinc-300">
                <CheckCircle2 size={14} className="text-yellow-400 shrink-0" />
                <span>Gestão completa de Obras, Caixa da Obra e Materiais</span>
              </div>
              <div className="flex items-center gap-2 text-xs text-zinc-300">
                <CheckCircle2 size={14} className="text-yellow-400 shrink-0" />
                <span>Portal do Técnico, Ponto com GPS e Manutenção Preventiva</span>
              </div>
            </>
          )}
        </div>

        {/* CTA Buttons */}
        <div className="space-y-2.5">
          <Button
            onClick={handleUpgradeClick}
            className="w-full h-12 rounded-2xl bg-yellow-400 hover:bg-yellow-500 text-zinc-950 font-black text-sm transition shadow-[0_0_20px_rgba(250,204,21,0.25)] flex items-center justify-center gap-2"
          >
            Desbloquear com {targetPlanName} por {targetPrice}/mês
            <ArrowRight size={16} />
          </Button>
          <button
            onClick={closeUpsell}
            className="text-xs text-zinc-500 hover:text-zinc-400 font-medium py-1 transition"
          >
            Agora não, continuar no plano atual
          </button>
        </div>

      </div>
    </div>
  );
}
