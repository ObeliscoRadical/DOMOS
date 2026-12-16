import { createContext, useContext, useState, useEffect, useCallback, useMemo } from 'react';
import api from '../lib/api';
import { useAuth } from './AuthContext';

const EntitlementsContext = createContext(null);

export const PLAN_START = 'start';
export const PLAN_PRO = 'pro';
export const PLAN_COMPLETE = 'complete';

// Módulos de IA (cadeados). A decisão final é SEMPRE do servidor; aqui só se espelha o que ele devolve.
export const AI_MODULE_KEYS = [
  'contabilista_ia', 'despesas_ia', 'faturas_ia', 'orcamentos_ia',
  'cfo_ia', 'analise_bancaria_ia', 'importacao_propostas_ia', 'importacao_faturas_stock_ia',
];
export const PRO_PRICE = '14,90 €';
export const COMPLETE_PRICE = '29,90 €';

export function EntitlementsProvider({ children }) {
  const { user } = useAuth();
  const [entitlements, setEntitlements] = useState(null);
  const [subscription, setSubscription] = useState(null);
  const [loading, setLoading] = useState(false);
  const [upsellModal, setUpsellModal] = useState({ open: false, featureKey: null, targetPlan: null, title: null, description: null });

  const fetchEntitlements = useCallback(async () => {
    if (!user || user.__kind === 'tech') return;
    setLoading(true);
    try {
      const { data } = await api.get('/billing/subscription');
      setSubscription(data?.subscription || {});
      setEntitlements(data?.entitlements || {});
    } catch (err) {
      console.error('Failed to fetch entitlements:', err);
    } finally {
      setLoading(false);
    }
  }, [user]);

  useEffect(() => {
    fetchEntitlements();
  }, [fetchEntitlements]);

  const trackEvent = useCallback(async (eventName, targetPlan, sourceFeature, metadata) => {
    try {
      await api.post('/billing/track', {
        event_name: eventName,
        target_plan: targetPlan,
        source_feature: sourceFeature,
        metadata,
      });
    } catch {
      // analytics silencioso
    }
  }, []);

  // Módulos de IA ficam bloqueados enquanto os direitos não chegam do servidor (falha fechada);
  // tudo o que não é IA é manual e está sempre disponível.
  const canAccess = useCallback((featureKey) => {
    if (!AI_MODULE_KEYS.includes(featureKey)) return true;
    if (!entitlements?.features) return false;
    return Boolean(entitlements.features[featureKey]);
  }, [entitlements]);

  const requireFeature = useCallback((featureKey, customTitle, customDesc) => {
    if (canAccess(featureKey)) return true;

    const detail = entitlements?.features_details?.[featureKey];
    const targetPlan = detail?.min_plan || PLAN_PRO;
    const title = customTitle || detail?.upsell_title || detail?.name || 'Funcionalidade Exclusiva';
    const description = customDesc || detail?.upsell_desc || detail?.description || 'Este módulo de IA não está incluído no seu plano atual.';

    trackEvent('locked_feature_clicked', targetPlan, featureKey, { title });

    setUpsellModal({
      open: true,
      featureKey,
      targetPlan,
      title,
      description,
    });
    return false;
  }, [canAccess, entitlements, trackEvent]);

  const closeUpsell = useCallback(() => {
    setUpsellModal(prev => ({ ...prev, open: false }));
  }, []);

  const currentPlan = entitlements?.plan || subscription?.plan || PLAN_START;
  const isStart = currentPlan === PLAN_START;
  const isPro = currentPlan === PLAN_PRO;
  const isComplete = currentPlan === PLAN_COMPLETE;

  const value = useMemo(() => ({
    entitlements,
    subscription,
    loading,
    currentPlan,
    isStart,
    isPro,
    isComplete,
    planName: entitlements?.plan_name || 'Domus Start',
    planBadge: entitlements?.plan_badge || 'Start',
    periodEnd: entitlements?.period_end || null,
    daysLeft: entitlements?.days_left ?? null,
    planExpired: Boolean(entitlements?.expired),
    planActivated: Boolean(entitlements?.activated),
    aiModulesAllowed: entitlements?.ai_modules_allowed || [],
    maxActivities: 99,
    limits: {},
    canAccess,
    requireFeature,
    upsellModal,
    closeUpsell,
    trackEvent,
    refreshEntitlements: fetchEntitlements,
  }), [entitlements, subscription, loading, currentPlan, isStart, isPro, isComplete, canAccess, requireFeature, upsellModal, closeUpsell, trackEvent, fetchEntitlements]);

  return (
    <EntitlementsContext.Provider value={value}>
      {children}
    </EntitlementsContext.Provider>
  );
}

export function useEntitlements() {
  const ctx = useContext(EntitlementsContext);
  if (!ctx) {
    return {
      entitlements: null,
      subscription: null,
      loading: false,
      currentPlan: PLAN_START,
      isStart: true,
      isPro: false,
      isComplete: false,
      planName: 'Domus Start',
      planBadge: 'Start',
      periodEnd: null,
      daysLeft: null,
      planExpired: false,
      planActivated: false,
      aiModulesAllowed: [],
      maxActivities: 99,
      limits: {},
      canAccess: (k) => !AI_MODULE_KEYS.includes(k),
      requireFeature: (k) => !AI_MODULE_KEYS.includes(k),
      upsellModal: { open: false },
      closeUpsell: () => {},
      trackEvent: () => {},
      refreshEntitlements: () => {},
    };
  }
  return ctx;
}
