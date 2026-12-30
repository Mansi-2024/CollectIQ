import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { ApiError, apiRequest, getStoredToken, setStoredToken } from "@/services/api";
import type {
  AuthResponse,
  MeResponse,
  OrganizationSummary,
  UserSummary,
} from "@/types/api";

interface AuthContextValue {
  user: UserSummary | null;
  organization: OrganizationSummary | null;
  memberships: Array<{ organization: OrganizationSummary; role: string }>;
  role: string | null;
  isLoading: boolean;
  isAuthenticated: boolean;
  canWrite: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (payload: {
    full_name: string;
    email: string;
    password: string;
    organization_name: string;
    gstin?: string;
    default_credit_terms_days?: number;
  }) => Promise<void>;
  applyAuthResponse: (session: AuthResponse) => Promise<void>;
  switchOrganization: (organizationId: string) => Promise<void>;
  refreshMemberships: () => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [user, setUser] = useState<UserSummary | null>(null);
  const [organization, setOrganization] = useState<OrganizationSummary | null>(null);
  const [memberships, setMemberships] = useState<
    Array<{ organization: OrganizationSummary; role: string }>
  >([]);
  const [role, setRole] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(() => Boolean(getStoredToken()));

  const [sessionError, setSessionError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const applySession = useCallback((session: AuthResponse) => {
    setStoredToken(session.access_token);
    setUser(session.user);
    setOrganization(session.organization);
    setRole(session.role);
  }, []);

  const refreshMemberships = useCallback(async () => {
    if (!getStoredToken()) return;
    try {
      const me = await apiRequest<MeResponse>("/api/v1/auth/me");
      setUser(me.user);
      setOrganization(me.organization);
      setRole(me.role);
      setMemberships(me.memberships ?? []);
    } catch {
      // Leave current valid session intact if refresh fails transiently
    }
  }, []);

  const logout = useCallback(() => {
    setStoredToken(null);
    setUser(null);
    setOrganization(null);
    setMemberships([]);
    setRole(null);
    queryClient.clear();
  }, [queryClient]);

  useEffect(() => {
    const token = getStoredToken();
    if (!token) {
      setIsLoading(false);
      return;
    }
    let cancelled = false;
    apiRequest<MeResponse>("/api/v1/auth/me")
      .then((me) => {
        if (cancelled) return;
        setUser(me.user);
        setOrganization(me.organization);
        setRole(me.role);
        setMemberships(me.memberships ?? []);
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        if (!(error instanceof ApiError) || error.status !== 401) {
          setSessionError(true);
          return;
        }
        queryClient.clear();
        setStoredToken(null);
        setUser(null);
        setOrganization(null);
        setMemberships([]);
        setRole(null);
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [attempt, queryClient]);

  const applyAuthResponse = useCallback(
    async (session: AuthResponse) => {
      applySession(session);
      queryClient.clear();
      await refreshMemberships();
    },
    [applySession, queryClient, refreshMemberships],
  );

  const switchOrganization = useCallback(
    async (organizationId: string) => {
      const session = await apiRequest<AuthResponse>("/api/v1/auth/switch-organization", {
        method: "POST",
        body: JSON.stringify({ organization_id: organizationId }),
      });
      await applyAuthResponse(session);
    },
    [applyAuthResponse],
  );

  const login = useCallback(
    async (email: string, password: string) => {
      const session = await apiRequest<AuthResponse>("/api/v1/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      await applyAuthResponse(session);
    },
    [applyAuthResponse],
  );

  const register = useCallback(
    async (payload: {
      full_name: string;
      email: string;
      password: string;
      organization_name: string;
      gstin?: string;
      default_credit_terms_days?: number;
    }) => {
      const session = await apiRequest<AuthResponse>("/api/v1/auth/register", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      await applyAuthResponse(session);
    },
    [applyAuthResponse],
  );

  if (sessionError)
    return (
      <main className="mx-auto max-w-lg p-8">
        <h1 className="text-xl font-bold">Could not verify your session</h1>
        <p role="alert">Check your connection and try again.</p>
        <button
          className="mt-4 rounded bg-blue-600 px-4 py-2 text-white"
          onClick={() => {
            setSessionError(false);
            setIsLoading(true);
            setAttempt((n) => n + 1);
          }}
        >
          Retry
        </button>
        <button
          className="ml-4 underline"
          onClick={() => {
            logout();
            setSessionError(false);
          }}
        >
          Sign out
        </button>
      </main>
    );
  const canWrite = role === "owner" || role === "admin" || role === "finance";

  return (
    <AuthContext.Provider
      value={{
        user,
        organization,
        memberships,
        role,
        isLoading,
        isAuthenticated: Boolean(user && organization),
        canWrite,
        login,
        register,
        applyAuthResponse,
        switchOrganization,
        refreshMemberships,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider.");
  }
  return ctx;
}
