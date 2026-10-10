import * as React from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, refreshAccessToken, tokens } from "@/api/client";
import type { Role, TokenPair, User } from "@/api/types";

interface AuthState {
  user: User | null;
  status: "loading" | "authenticated" | "anonymous";
  login: (email: string, password: string) => Promise<User>;
  logout: () => void;
  register: (body: {
    display_name: string;
    email: string;
    password: string;
    grade_level: number | null;
    institution: string | null;
  }) => Promise<User>;
}

const AuthContext = React.createContext<AuthState | null>(null);

export const ROLE_HOME: Record<Role, string> = {
  student: "/ask",
  teacher: "/reviews",
  researcher: "/research/experiments",
  annotator: "/annotate",
  admin: "/admin/system",
};

export const ROLE_LABEL: Record<Role, string> = {
  student: "Student",
  teacher: "Teacher",
  researcher: "Researcher",
  annotator: "Annotator",
  admin: "Admin",
};

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = React.useState<User | null>(null);
  const [status, setStatus] = React.useState<AuthState["status"]>("loading");
  const qc = useQueryClient();

  const logout = React.useCallback(() => {
    tokens.clear();
    setUser(null);
    setStatus("anonymous");
    qc.clear();
  }, [qc]);

  React.useEffect(() => {
    tokens.onAuthLost(() => {
      setUser(null);
      setStatus("anonymous");
    });
    let cancelled = false;
    (async () => {
      if (!tokens.refresh()) {
        setStatus("anonymous");
        return;
      }
      const ok = await refreshAccessToken();
      if (!ok) {
        tokens.clear();
        if (!cancelled) setStatus("anonymous");
        return;
      }
      try {
        const me = await api.get<User>("auth/me/");
        if (!cancelled) {
          setUser(me);
          setStatus("authenticated");
        }
      } catch {
        if (!cancelled) setStatus("anonymous");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const login = React.useCallback(async (email: string, password: string) => {
    const pair = await api.post<TokenPair>("auth/token/", { email, password }, { auth: false });
    tokens.setPair(pair);
    const me = await api.get<User>("auth/me/");
    setUser(me);
    setStatus("authenticated");
    return me;
  }, []);

  const register = React.useCallback<AuthState["register"]>(
    async (body) => {
      await api.post<User>("auth/register/", body, { auth: false });
      return login(body.email, body.password);
    },
    [login],
  );

  const value = React.useMemo(() => ({ user, status, login, logout, register }), [user, status, login, logout, register]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = React.useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}

export function useUser(): User {
  const { user } = useAuth();
  if (!user) throw new Error("useUser called without an authenticated user");
  return user;
}

export function hasRole(user: User | null, roles: Role[]) {
  return !!user && (user.role === "admin" || roles.includes(user.role));
}
