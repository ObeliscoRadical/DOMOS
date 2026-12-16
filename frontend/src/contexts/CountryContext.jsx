import React, { createContext, useContext, useState, useEffect, useCallback } from 'react';
import api from '../lib/api';
import { useAuth } from './AuthContext';
import ptDict from '../i18n/pt.json';
import esDict from '../i18n/es.json';
import brDict from '../i18n/br.json';

const CountryContext = createContext(null);

const DICTIONARIES = {
  PT: ptDict,
  ES: esDict,
  BR: brDict,
};

export const COUNTRIES = [
  { code: 'PT', name: 'Portugal', flag: '🇵🇹', currency: 'EUR', symbol: '€' },
  { code: 'ES', name: 'España', flag: '🇪🇸', currency: 'EUR', symbol: '€' },
  { code: 'BR', name: 'Brasil', flag: '🇧🇷', currency: 'BRL', symbol: 'R$' },
];

export function CountryProvider({ children }) {
  const { user } = useAuth();
  const [country, setCountry] = useState('PT');
  const [countryConfig, setCountryConfig] = useState(null);
  const [loading, setLoading] = useState(true);

  const fetchCountryConfig = useCallback(async () => {
    try {
      const { data } = await api.get('/country-engine/config');
      if (data?.current_country) {
        setCountry(data.current_country);
        setCountryConfig(data.config);
      }
    } catch (err) {
      console.warn('Country config fallback to PT:', err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    // O portal técnico usa token próprio: /country-engine/config é só de gestão (dava 401 e expulsava o técnico).
    if (user && user.__kind !== 'tech') {
      fetchCountryConfig();
    } else {
      setLoading(false);
    }
  }, [user, fetchCountryConfig]);

  const changeCountry = async (newCountryCode) => {
    try {
      const { data } = await api.put('/country-engine/country', { country: newCountryCode });
      if (data?.country) {
        setCountry(data.country);
        setCountryConfig(data.config);
      }
      return data;
    } catch (err) {
      console.error('Erro ao alterar país:', err);
      throw err;
    }
  };

  const t = (path, fallback = '') => {
    const dict = DICTIONARIES[country] || DICTIONARIES.PT;
    const parts = path.split('.');
    let current = dict;
    for (const p of parts) {
      if (current && current[p] !== undefined) {
        current = current[p];
      } else {
        return fallback || path;
      }
    }
    return current;
  };

  const formatCurrency = (amount, options = {}) => {
    const val = Number(amount) || 0;
    // Intl lança RangeError se minimumFractionDigits > maximumFractionDigits (ex.: max 0 com min 2 por omissão),
    // o que deixava o Dashboard em branco. Garantimos sempre min <= max.
    const max = options.maximumFractionDigits ?? 2;
    const min = Math.min(options.minimumFractionDigits ?? 2, max);
    const fmt = { ...options, minimumFractionDigits: min, maximumFractionDigits: max };
    if (country === 'BR') {
      return `R$ ${val.toLocaleString('pt-BR', fmt)}`;
    }
    return `${val.toLocaleString('pt-PT', fmt)} €`;
  };

  const currencySymbol = country === 'BR' ? 'R$' : '€';
  const currencyCode = country === 'BR' ? 'BRL' : 'EUR';
  const documentLabel = country === 'BR' ? 'CNPJ / CPF' : country === 'ES' ? 'NIF / CIF' : 'NIF';
  const taxLabel = country === 'BR' ? 'ISS / Tributos' : 'IVA';

  return (
    <CountryContext.Provider
      value={{
        country,
        countryConfig,
        loading,
        changeCountry,
        fetchCountryConfig,
        t,
        formatCurrency,
        currencySymbol,
        currencyCode,
        documentLabel,
        taxLabel,
        countriesList: COUNTRIES,
      }}
    >
      {children}
    </CountryContext.Provider>
  );
}

export function useCountry() {
  const context = useContext(CountryContext);
  if (!context) {
    return {
      country: 'PT',
      countryConfig: null,
      currencySymbol: '€',
      currencyCode: 'EUR',
      documentLabel: 'NIF',
      taxLabel: 'IVA',
      formatCurrency: (v) => `${Number(v || 0).toFixed(2)} €`,
      t: (p, f) => f || p,
      changeCountry: async () => {},
      countriesList: COUNTRIES,
    };
  }
  return context;
}
