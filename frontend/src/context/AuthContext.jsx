import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import { setUnauthorizedHandler } from "../api/client";
import { authApi } from "../api/endpoints";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [sessionExpired, setSessionExpired] = useState(false);

  const refreshUser = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await authApi.me();
      setUser(data);
      setSessionExpired(false);
    } catch {
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setUser(null);
      setSessionExpired(true);
    });
    refreshUser();
    return () => setUnauthorizedHandler(null);
  }, [refreshUser]);

  const login = useCallback(async ({ email, password }) => {
    const { data } = await authApi.login({ email, password });
    setUser(data.user);
    setSessionExpired(false);
    return data.user;
  }, []);

  const register = useCallback(async ({ fullName, email, password }) => {
    const { data } = await authApi.register({
      full_name: fullName,
      email,
      password,
    });
    return data;
  }, []);

  const logout = useCallback(async () => {
    try {
      await authApi.logout();
    } catch {
      // Clear client auth state even if session was already expired
    } finally {
      setUser(null);
      setSessionExpired(false);
    }
  }, []);

  const updateProfile = useCallback(async ({ fullName }) => {
    const { data } = await authApi.updateProfile({ full_name: fullName });
    setUser(data);
    return data;
  }, []);

  const clearSessionExpired = useCallback(() => {
    setSessionExpired(false);
  }, []);

  const value = useMemo(
    () => ({
      user,
      loading,
      isAuthenticated: Boolean(user),
      sessionExpired,
      clearSessionExpired,
      login,
      register,
      logout,
      updateProfile,
      refreshUser,
    }),
    [
      user,
      loading,
      sessionExpired,
      clearSessionExpired,
      login,
      register,
      logout,
      updateProfile,
      refreshUser,
    ]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return ctx;
}
