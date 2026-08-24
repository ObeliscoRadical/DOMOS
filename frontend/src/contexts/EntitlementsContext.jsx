import { createContext, useContext, useState, useEffect, useCallback, useMemo } from 'react';
import api from '../lib/api';
import { useAuth } from './AuthContext';

const EntitlementsContext = createContext(null);

export const PLAN_START = 'start';
export const PLAN_PRO = 'pro';
export const PLAN_COMPLETE = 'complete';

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

  const canAccess = useCallback((featureKey) => {
    if (!entitlements?.features) return true; // fallback permissivo enquanto carrega
    return Boolean(entitlements.features[featureKey]);
  }, [entitlements]);

  const requireFeature = useCallback((featureKey, customTitle, customDesc) => {
    if (canAccess(featureKey)) return true;

    const detail = entitlements?.features_details?.[featureKey];
    const targetPlan = detail?.min_plan || PLAN_PRO;
    const title = customTitle || detail?.upsell_title || detail?.name || 'Funcionalidade Exclusiva';
    const description = customDesc || detail?.upsell_desc || detail?.description || 'Faça upgrade do seu plano para desbloquear este recurso.';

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
    planName: entitlements?.plan_name || 'DOMOS Start',
    planBadge: entitlements?.plan_badge || 'Start',
    maxActivities: entitlements?.max_activities || 1,
    limits: entitlements?.limits || { max_users: 2, max_active_works: 5, max_activities: 1 },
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
      planName: 'DOMOS Start',
      planBadge: 'Start',
      maxActivities: 1,
      limits: { max_users: 2, max_active_works: 5, max_activities: 1 },
      canAccess: () => true,
      requireFeature: () => true,
      upsellModal: { open: false },
      closeUpsell: () => {},
      trackEvent: () => {},
      refreshEntitlements: () => {},
    };
  }
  return ctx;
}
