import { Lock, Sparkles, ArrowRight } from 'lucide-react';
import { useEntitlements, PRO_PRICE, COMPLETE_PRICE } from '../../contexts/EntitlementsContext';
import { Button } from '@/components/ui/button';

export function LockedFeatureCard({
  featureKey,
  title,
  description,
  benefits = [],
  className = '',
}) {
  const { requireFeature, entitlements } = useEntitlements();
  const detail = entitlements?.features_details?.[featureKey] || {};
  const isComplete = detail?.min_plan === 'complete';
  const planName = isComplete ? 'Domus Complete' : 'Domus Pro';
  const planPrice = isComplete ? COMPLETE_PRICE : PRO_PRICE;

  const handleClick = () => {
    requireFeature(featureKey, title, description);
  };

  return (
    <div
      data-testid={`locked-${featureKey}`}
      onClick={handleClick}
      className={`group relative overflow-hidden rounded-3xl border border-dashed border-yellow-400/30 bg-zinc-900/40 p-6 sm:p-8 transition-all hover:border-yellow-400/60 hover:bg-zinc-900/70 cursor-pointer shadow-[0_10px_30px_rgba(0,0,0,0.3)] ${className}`}
    >
      <div className="absolute right-0 top-0 translate-x-4 -translate-y-4 h-32 w-32 rounded-full bg-yellow-400/5 blur-2xl group-hover:bg-yellow-400/10 transition" />

      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 mb-4">
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-yellow-400/10 border border-yellow-400/20 text-yellow-400">
            <Lock size={20} />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h3 className="text-base font-bold text-white group-hover:text-yellow-400 transition">
                {title || detail?.name || 'Funcionalidade Exclusiva'}
              </h3>
              <span className="text-[10px] uppercase font-extrabold px-2 py-0.5 rounded-full bg-yellow-400/10 border border-yellow-400/30 text-yellow-400">
                🔒 {planName}
              </span>
            </div>
            <p className="text-xs text-zinc-400 mt-0.5">
              {description || detail?.description || 'Módulo de IA não incluído no seu plano atual.'}
            </p>
          </div>
        </div>

        <Button
          type="button"
          onClick={(e) => { e.stopPropagation(); handleClick(); }}
          className="shrink-0 h-10 px-4 rounded-xl bg-yellow-400/10 hover:bg-yellow-400 text-yellow-400 hover:text-zinc-950 border border-yellow-400/30 font-bold text-xs transition flex items-center gap-1.5"
        >
          <Sparkles size={14} />
          Ver {planName} ({planPrice} / 30 dias)
        </Button>
      </div>

      {benefits.length > 0 && (
        <div className="pt-4 border-t border-zinc-800/80 grid grid-cols-1 sm:grid-cols-3 gap-2.5">
          {benefits.map((b, i) => (
            <div key={i} className="flex items-center gap-2 text-xs text-zinc-300">
              <span className="text-yellow-400">✓</span>
              <span>{b}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
