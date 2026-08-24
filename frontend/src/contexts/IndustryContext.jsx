import { createContext, useContext, useState, useEffect, useCallback } from 'react';
import api from '../lib/api';
import { useAuth } from './AuthContext';
import { AVAILABLE_INDUSTRIES } from '../lib/industryProfiles';

const IndustryContext = createContext(null);

export function IndustryProvider({ children }) {
  const { user } = useAuth();
  const [profile, setProfile] = useState(null);
  const [loading, setLoading] = useState(false);

  const fetchProfile = useCallback(async () => {
    if (!user || user.__kind === 'tech') return;
    setLoading(true);
    try {
      const { data } = await api.get('/industry-profiles/current');
      setProfile(data);
    } catch (err) {
      console.error('Failed to fetch industry profile:', err);
    } finally {
      setLoading(false);
    }
  }, [user]);

  useEffect(() => {
    fetchProfile();
  }, [fetchProfile]);

  const updateActivities = useCallback(async (activities) => {
    try {
      const { data } = await api.put('/industry-profiles/current', { activities });
      setProfile(data);
      return data;
    } catch (err) {
      console.error('Failed to update activities:', err);
      throw err;
    }
  }, []);

  const hasActivity = useCallback((activityId) => {
    if (!profile?.activities) return activityId === 'eletricidade';
    return profile.activities.includes(activityId);
  }, [profile]);

  const t = useCallback((termKey, fallback) => {
    return profile?.terms?.[termKey] || fallback;
  }, [profile]);

  const value = {
    profile,
    loading,
    activities: profile?.activities || (user?.activities || ['eletricidade']),
    isMultiService: profile?.is_multi_service || (profile?.activities?.length > 1),
    displayName: profile?.display_name || 'Eletricidade',
    terms: profile?.terms || {},
    categories: profile?.categories || [],
    serviceTypes: profile?.service_types || [],
    preventiveChecklists: profile?.preventive_checklists || [],
    availableIndustries: AVAILABLE_INDUSTRIES,
    hasActivity,
    t,
    updateActivities,
    refreshProfile: fetchProfile,
  };

  return (
    <IndustryContext.Provider value={value}>
      {children}
    </IndustryContext.Provider>
  );
}

export function useIndustry() {
  const ctx = useContext(IndustryContext);
  if (!ctx) {
    return {
      profile: null,
      loading: false,
      activities: ['eletricidade'],
      isMultiService: false,
      displayName: 'Eletricidade',
      terms: {},
      categories: [],
      serviceTypes: [],
      preventiveChecklists: [],
      availableIndustries: AVAILABLE_INDUSTRIES,
      hasActivity: (id) => id === 'eletricidade',
      t: (_, fallback) => fallback,
      updateActivities: async () => {},
      refreshProfile: () => {},
    };
  }
  return ctx;
}
