import { appEnv } from "@/utils/env";

const TOKEN_STORAGE_KEY = "collectiq_access_token";
const DEFAULT_TIMEOUT_MS = 45_000;

export function getStoredToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setStoredToken(token: string | null): void {
  try {
    if (token) {
      localStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      localStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // Ignore storage unavailability errors in restricted browsing contexts
  }
}

export class ApiError extends Error {
  public readonly status: number;
  public readonly code: string;
  public readonly details: unknown;
  public readonly requestId: string | null;

  constructor(
    message: string,
    status: number,
    code = "API_ERROR",
    details: unknown = null,
    requestId: string | null = null,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
    this.requestId = requestId;
  }
}

interface ErrorEnvelope {
  error?: {
    code?: string;
    message?: string;
    details?: unknown;
    request_id?: string | null;
  };
  detail?: string;
}

function formatValidationDetails(details: unknown): string | null {
  if (!Array.isArray(details) || details.length === 0) return null;
  const fields = details
    .map((item) => {
      if (!item || typeof item !== "object") return null;
      const loc = (item as { loc?: unknown }).loc;
      if (!Array.isArray(loc) || loc.length === 0) return null;
      const name = String(loc[loc.length - 1]);
      return name.replace(/_/g, " ");
    })
    .filter((f): f is string => Boolean(f));
  if (fields.length === 0) return null;
  return `Please check the following field(s): ${Array.from(new Set(fields)).join(", ")}.`;
}

function friendlyHttpMessage(
  status: number,
  serverMessage: string | undefined,
  details: unknown,
  requestId: string | null,
): string {
  const refSuffix = requestId ? ` (Ref: ${requestId.slice(0, 8)})` : "";
  if (status === 409) {
    return serverMessage || "An account or record with these details already exists.";
  }
  if (status === 422) {
    return formatValidationDetails(details) || serverMessage || "Please check your input fields.";
  }
  if (status === 429) {
    return "Too many attempts right now. Please wait a minute and try again.";
  }
  if (status === 502 || status === 503 || status === 504) {
    return (
      serverMessage ||
      "The backend service is temporarily unavailable. Please try again in a few moments."
    );
  }
  if (status >= 500) {
    return `An unexpected server error occurred. Please try again shortly.${refSuffix}`;
  }
  return serverMessage || `Request failed with HTTP ${status}`;
}

export async function apiRequest<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(options.headers);
  if (!headers.has("Accept")) {
    headers.set("Accept", "application/json");
  }
  if (!(options.body instanceof FormData) && options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const controller = new AbortController();
  const externalSignal = options.signal;
  const onExternalAbort = () => controller.abort();
  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort();
    } else {
      externalSignal.addEventListener("abort", onExternalAbort, { once: true });
    }
  }
  const timer = setTimeout(() => controller.abort(), DEFAULT_TIMEOUT_MS);

  let response: Response;
  try {
    response = await fetch(`${appEnv.VITE_API_BASE_URL}${path}`, {
      ...options,
      headers,
      signal: controller.signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new ApiError(
        "The request timed out while waiting for the server. Please try again.",
        0,
        "REQUEST_TIMEOUT",
      );
    }
    throw new ApiError(
      "Unable to reach the server. Check your internet connection or try again shortly (the server may have rejected the cross-origin response).",
      0,
      "NETWORK_ERROR",
    );
  } finally {
    clearTimeout(timer);
    externalSignal?.removeEventListener("abort", onExternalAbort);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const text = await response.text();
  let payload: unknown = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
  }

  if (!response.ok) {
    const env = (payload ?? {}) as ErrorEnvelope;
    const requestId = env.error?.request_id ?? response.headers?.get?.("X-Request-ID") ?? null;
    const serverMessage = env.error?.message || env.detail;
    const message = friendlyHttpMessage(
      response.status,
      serverMessage,
      env.error?.details ?? null,
      requestId,
    );
    const code = env.error?.code || `HTTP_${response.status}`;
    throw new ApiError(message, response.status, code, env.error?.details ?? null, requestId);
  }

  return payload as T;
}
