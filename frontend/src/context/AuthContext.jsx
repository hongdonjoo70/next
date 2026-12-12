import { createContext, useCallback, useContext, useEffect, useState } from 'react';
import apiClient from '../api/client';
import { clearAssistantChatSessions } from '../utils/assistantChatStorage';
import {
  clearStoredToken,
  getStoredToken,
  markPageExit,
  restoreOrClearSessionOnBoot,
  setStoredToken,
} from '../utils/authStorage';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [initialToken] = useState(() => restoreOrClearSessionOnBoot());
  const [user, setUser] = useState(null);
  const [token, setToken] = useState(initialToken);
  const [loading, setLoading] = useState(() => Boolean(initialToken));

  const logout = useCallback(() => {
    clearStoredToken();
    setToken(null);
    setUser(null);
  }, []);

  const refreshMe = useCallback(async () => {
    const savedToken = getStoredToken();
    if (!savedToken) {
      clearStoredToken();
      setUser(null);
      setToken(null);
      setLoading(false);
      return null;
    }
    try {
      const res = await apiClient.get('/api/auth/me');
      setUser(res.data);
      setToken(savedToken);
      return res.data;
    } catch {
      clearStoredToken();
      setUser(null);
      setToken(null);
      return null;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (token) {
      refreshMe();
    } else {
      setLoading(false);
    }
  }, [token, refreshMe]);

  // Automatically log out when leaving the page, closing the tab, or restoring from BFCache
  useEffect(() => {
    const onPageHide = () => {
      markPageExit();
    };
    const onPageShow = (event) => {
      if (event.persisted) {
        logout();
      }
    };
    window.addEventListener('pagehide', onPageHide);
    window.addEventListener('pageshow', onPageShow);
    return () => {
      window.removeEventListener('pagehide', onPageHide);
      window.removeEventListener('pageshow', onPageShow);
    };
  }, [logout]);

  const login = async (username, password) => {
    const res = await apiClient.post('/api/auth/login', { username, password });
    const { access_token, user: loggedInUser } = res.data;
    clearAssistantChatSessions();
    setStoredToken(access_token);
    setToken(access_token);
    setUser(loggedInUser);
    return loggedInUser;
  };

  const register = async ({ username, name, email, password }) => {
    const res = await apiClient.post('/api/auth/register', {
      username,
      name,
      email,
      password,
    });
    return res.data;
  };

  return (
    <AuthContext.Provider
      value={{ user, token, loading, login, register, logout, refreshMe }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used within AuthProvider');
  }
  return ctx;
}
