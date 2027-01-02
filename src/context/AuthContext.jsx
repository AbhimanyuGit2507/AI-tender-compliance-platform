import React, { createContext, useContext, useState, useEffect, useCallback } from 'react';
import api from '../services/api';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [unreachable, setUnreachable] = useState(false); // there is a session, but the server could not be asked who it is

  const fetchCurrentUser = useCallback(async () => {
    if (!api.isAuthenticated()) {
      setUser(null);
      setIsLoading(false);
      return null;
    }

    try {
      const userData = await api.getMe();
      setUnreachable(false);
      if (userData && userData.user_id) {
        setUser(userData);
        return userData;
      } else {
        setUser(null);
      }
    } catch (err) {
      // Only a rejected session signs the user out; network errors and 5xx keep the session.
      if (err?.status === 401) {
        api.clearAuth();
        setUser(null);
      }
      setUnreachable(!err?.status || err.status === 429 || err.status >= 500);
    } finally {
      setIsLoading(false);
    }
    return null;
  }, []);

  useEffect(() => {
    fetchCurrentUser();

    const handleUnauthorized = () => {
      setUser(null);
    };

    window.addEventListener('bidkaro:unauthorized', handleUnauthorized);
    return () => {
      window.removeEventListener('bidkaro:unauthorized', handleUnauthorized);
    };
  }, [fetchCurrentUser]);

  // Nobody has to press Retry: ask again every few seconds, and at once when the connection is back.
  const waiting = unreachable && !user && api.isAuthenticated();
  useEffect(() => {
    if (!waiting) return undefined;
    let timer;
    const askLater = () => { timer = setTimeout(async () => { await fetchCurrentUser(); if (timer) askLater(); }, 15_000); };
    askLater();
    window.addEventListener('online', fetchCurrentUser);
    return () => {
      clearTimeout(timer);
      timer = null;
      window.removeEventListener('online', fetchCurrentUser);
    };
  }, [waiting, fetchCurrentUser]);

  const login = async (email, password) => {
    const data = await api.login(email, password);
    const me = await api.getMe();
    setUser(me);
    return { tokenData: data, user: me };
  };

  const register = async ({ companyName, name, email, password, gstin, marketingOptIn = false, tenderAlertsOptIn = true }) => {
    const data = await api.register(companyName, name, email, password, gstin, marketingOptIn, tenderAlertsOptIn);
    const me = await api.getMe();
    setUser(me);
    return { tokenData: data, user: me };
  };

  const sendOtp = async (email) => {
    return await api.sendOtp(email);
  };

  const verifyOtp = async (email, otp, companyName, marketingOptIn = false, tenderAlertsOptIn = true) => {
    const data = await api.verifyOtp(email, otp, companyName, marketingOptIn, tenderAlertsOptIn);
    const me = await api.getMe();
    setUser(me);
    return { tokenData: data, user: me };
  };

  const loginWithGoogle = async (credential, companyName, marketingOptIn = false, tenderAlertsOptIn = true) => {
    const data = await api.loginWithGoogle(credential, companyName, marketingOptIn, tenderAlertsOptIn);
    const me = await api.getMe();
    setUser(me);
    return { tokenData: data, user: me };
  };

  const logout = () => {
    api.logout();
    setUser(null);
    try {
      Object.keys(localStorage)
        .filter((k) => k.startsWith('bidkaro_') && k !== 'bidkaro_theme')
        .forEach((k) => localStorage.removeItem(k));
      sessionStorage.clear();
    } catch (_) {}
  };

  const forgotPassword = async (email) => {
    return await api.forgotPassword(email);
  };

  const resetPassword = async (email, otp, newPassword) => {
    return await api.resetPassword(email, otp, newPassword);
  };

  const migrateGuestSession = async (guestTenderId = null, anonSessionId = null) => {
    return await api.migrateGuestSession(guestTenderId, anonSessionId);
  };

  const value = {
    user,
    isAuthenticated: Boolean(user && !user.is_anonymous),
    isLoading,
    unreachable: waiting,
    login,
    register,
    sendOtp,
    verifyOtp,
    loginWithGoogle,
    forgotPassword,
    resetPassword,
    migrateGuestSession,
    logout,
    refreshUser: fetchCurrentUser,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

// Safe fallback state for React Fast Refresh / HMR transitions
const DEFAULT_AUTH_STATE = {
  user: null,
  isAuthenticated: false,
  isLoading: true,
  unreachable: false,
  login: async () => {},
  register: async () => {},
  sendOtp: async () => {},
  verifyOtp: async () => {},
  loginWithGoogle: async () => {},
  forgotPassword: async () => {},
  resetPassword: async () => {},
  migrateGuestSession: async () => {},
  logout: () => {},
  refreshUser: async () => {},
};

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    // During Fast Refresh or unmount/remount ticks, context might be briefly unavailable
    return DEFAULT_AUTH_STATE;
  }
  return context;
}
