"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { api, type LabUser } from "./api";

type AuthState = {
  user: LabUser | null;
  loading: boolean;
  login: (username: string, password?: string) => Promise<void>;
  /** Store a token issued elsewhere (self-registration) and load the user. */
  adopt: (token: string, user: LabUser) => void;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
};

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<LabUser | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    const token = localStorage.getItem("lab_token");
    if (!token) {
      setUser(null);
      setLoading(false);
      return;
    }
    try {
      const me = await api.me();
      setUser(me);
    } catch {
      localStorage.removeItem("lab_token");
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // Another tab logged in or out: follow it, so this tab never shows one user
  // while its requests act as another (the token lives in shared localStorage).
  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (e.key !== "lab_token" && e.key !== null) return;
      if (e.newValue) {
        // A different user now: reload so every page refetches as that user.
        window.location.assign("/dashboard");
      } else {
        void refresh(); // logged out elsewhere: AppShell sends this tab to /login
      }
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, [refresh]);

  const login = useCallback(async (username: string, password?: string) => {
    const res = await api.login(username, password);
    localStorage.setItem("lab_token", res.access_token);
    setUser(res.user);
  }, []);

  const adopt = useCallback((token: string, next: LabUser) => {
    localStorage.setItem("lab_token", token);
    setUser(next);
  }, []);

  const logout = useCallback(async () => {
    // Revoke the session server-side first (it needs the token), then forget it locally.
    await api.logout().catch(() => undefined);
    localStorage.removeItem("lab_token");
    setUser(null);
  }, []);

  const value = useMemo(
    () => ({ user, loading, login, adopt, logout, refresh }),
    [user, loading, login, adopt, logout, refresh]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth outside AuthProvider");
  return ctx;
}
