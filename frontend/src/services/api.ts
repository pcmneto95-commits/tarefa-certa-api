import type {
  IdempotentResult,
  PaginatedResponse,
  ProblemDetails,
  TaskCreatePayload,
  TaskPriority,
  TaskResponse,
  TaskStatus,
  TaskUpdatePayload,
  TokenPair,
  TrilhaAnalysisResponse,
  TrilhaCreatePayload,
  TrilhaResponse,
  UserResponse,
} from "../types/api";

const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000"
).replace(/\/+$/, "");

const API_V1 = `${API_BASE_URL}/api/v1`;

// Tokens ficam apenas em sessionStorage (nunca em URLs nem logs de console).
const ACCESS_TOKEN_KEY = "tc_access_token";
const REFRESH_TOKEN_KEY = "tc_refresh_token";

type UnauthorizedHandler = () => void;

export class ApiError extends Error {
  readonly status: number;
  readonly title: string;
  readonly detail: string;
  readonly type: string | null;
  readonly requestId: string | null;

  constructor(params: {
    status: number;
    title: string;
    detail: string;
    type?: string | null;
    requestId?: string | null;
  }) {
    super(params.detail);
    this.name = "ApiError";
    this.status = params.status;
    this.title = params.title;
    this.detail = params.detail;
    this.type = params.type ?? null;
    this.requestId = params.requestId ?? null;
  }
}

export function generateIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  // Fallback RFC 4122 v4 para contextos sem crypto.randomUUID
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0"));
  return `${hex.slice(0, 4).join("")}-${hex.slice(4, 6).join("")}-${hex
    .slice(6, 8)
    .join("")}-${hex.slice(8, 10).join("")}-${hex.slice(10, 16).join("")}`;
}

function getAccessToken(): string | null {
  return sessionStorage.getItem(ACCESS_TOKEN_KEY);
}

function getRefreshToken(): string | null {
  return sessionStorage.getItem(REFRESH_TOKEN_KEY);
}

export function hasStoredSession(): boolean {
  return Boolean(getAccessToken() || getRefreshToken());
}

function storeTokens(tokens: TokenPair): void {
  sessionStorage.setItem(ACCESS_TOKEN_KEY, tokens.access_token);
  sessionStorage.setItem(REFRESH_TOKEN_KEY, tokens.refresh_token);
}

export function clearTokens(): void {
  sessionStorage.removeItem(ACCESS_TOKEN_KEY);
  sessionStorage.removeItem(REFRESH_TOKEN_KEY);
}

let unauthorizedHandler: UnauthorizedHandler | null = null;
let refreshInFlight: Promise<boolean> | null = null;

export function setUnauthorizedHandler(handler: UnauthorizedHandler | null): void {
  unauthorizedHandler = handler;
}

async function parseErrorResponse(response: Response): Promise<ApiError> {
  const headerRequestId = response.headers.get("X-Request-ID");
  let problem: ProblemDetails | null = null;
  try {
    problem = (await response.json()) as ProblemDetails;
  } catch {
    problem = null;
  }

  const defaultMessages: Record<number, { title: string; detail: string }> = {
    401: {
      title: "Sessão expirada ou inválida",
      detail: "Faça login novamente para continuar.",
    },
    409: {
      title: "Conflito de versão (Optimistic Locking)",
      detail:
        "Este registro foi alterado em outro momento. Recarregue os dados e tente novamente.",
    },
    422: {
      title: "Dados inválidos ou divergentes",
      detail:
        "Verifique os campos enviados. Se reutilizou uma Idempotency-Key, o payload precisa ser idêntico.",
    },
    429: {
      title: "Limite de requisições atingido",
      detail: "Aguarde alguns instantes e tente novamente.",
    },
  };

  const fallback = defaultMessages[response.status] ?? {
    title: `Erro HTTP ${response.status}`,
    detail: "Não foi possível concluir a operação. Tente novamente.",
  };

  return new ApiError({
    status: response.status,
    title: problem?.title || fallback.title,
    detail: problem?.detail || fallback.detail,
    type: problem?.type ?? null,
    requestId: problem?.request_id ?? headerRequestId,
  });
}

async function tryRefreshSession(): Promise<boolean> {
  const refreshToken = getRefreshToken();
  if (!refreshToken) {
    return false;
  }

  // Single-flight: chamadas paralelas que receberem 401 compartilham o mesmo refresh.
  if (!refreshInFlight) {
    refreshInFlight = (async () => {
      try {
        const res = await fetch(`${API_V1}/auth/refresh`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ refresh_token: refreshToken }),
        });
        if (!res.ok) {
          clearTokens();
          return false;
        }
        const pair = (await res.json()) as TokenPair;
        storeTokens(pair);
        return true;
      } catch {
        clearTokens();
        return false;
      } finally {
        refreshInFlight = null;
      }
    })();
  }

  return refreshInFlight;
}

interface RequestOptions {
  method?: string;
  body?: unknown;
  formData?: FormData;
  headers?: Record<string, string>;
  skipAuth?: boolean;
  skipRefresh?: boolean;
}

async function requestResponse(
  path: string,
  options: RequestOptions = {},
  retriedAfterRefresh = false,
): Promise<Response> {
  const headers: Record<string, string> = { ...(options.headers ?? {}) };

  if (!options.skipAuth) {
    const token = getAccessToken();
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }
  }

  let body: BodyInit | undefined;
  if (options.formData) {
    body = options.formData;
  } else if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }

  let response: Response;
  try {
    response = await fetch(`${API_V1}${path}`, {
      method: options.method ?? "GET",
      headers,
      body,
    });
  } catch {
    throw new ApiError({
      status: 0,
      title: "Falha de conexão",
      detail: `Não foi possível conectar à API em ${API_BASE_URL}. Verifique se o servidor está ativo.`,
    });
  }

  // Em 401: tenta renovar uma única vez via /auth/refresh (sem loop infinito).
  if (
    response.status === 401 &&
    !options.skipAuth &&
    !options.skipRefresh &&
    !retriedAfterRefresh
  ) {
    const refreshed = await tryRefreshSession();
    if (refreshed) {
      return requestResponse(path, options, true);
    }
    clearTokens();
    unauthorizedHandler?.();
  }

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  return response;
}

async function requestJson<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const response = await requestResponse(path, options);
  return (await response.json()) as T;
}

export const api = {
  baseUrl: API_BASE_URL,

  // --- Autenticação ---
  async register(payload: {
    name: string;
    email: string;
    password: string;
  }): Promise<UserResponse> {
    return requestJson<UserResponse>("/auth/register", {
      method: "POST",
      body: payload,
      skipAuth: true,
      skipRefresh: true,
    });
  },

  async login(payload: { email: string; password: string }): Promise<TokenPair> {
    const pair = await requestJson<TokenPair>("/auth/login", {
      method: "POST",
      body: payload,
      skipAuth: true,
      skipRefresh: true,
    });
    storeTokens(pair);
    return pair;
  },

  async me(): Promise<UserResponse> {
    return requestJson<UserResponse>("/auth/me");
  },

  async refresh(): Promise<boolean> {
    return tryRefreshSession();
  },

  async logout(): Promise<void> {
    const refreshToken = getRefreshToken();
    try {
      if (refreshToken) {
        await requestResponse("/auth/logout", {
          method: "POST",
          body: { refresh_token: refreshToken },
          skipAuth: true,
          skipRefresh: true,
        });
      }
    } finally {
      clearTokens();
    }
  },

  // --- Tarefas ---
  async listTasks(params: {
    status?: TaskStatus | "";
    priority?: TaskPriority | "";
    search?: string;
    includeDeleted?: boolean;
    page?: number;
    size?: number;
  }): Promise<PaginatedResponse<TaskResponse>> {
    const qs = new URLSearchParams();
    if (params.status) qs.set("status", params.status);
    if (params.priority) qs.set("priority", params.priority);
    if (params.search?.trim()) qs.set("search", params.search.trim());
    if (params.includeDeleted) qs.set("include_deleted", "true");
    qs.set("page", String(params.page ?? 1));
    qs.set("size", String(params.size ?? 20));
    return requestJson<PaginatedResponse<TaskResponse>>(`/tasks?${qs.toString()}`);
  },

  async getTask(taskId: string): Promise<TaskResponse> {
    return requestJson<TaskResponse>(`/tasks/${encodeURIComponent(taskId)}`);
  },

  async createTask(
    payload: TaskCreatePayload,
    idempotencyKey: string,
  ): Promise<IdempotentResult<TaskResponse>> {
    const response = await requestResponse("/tasks", {
      method: "POST",
      body: payload,
      headers: { "Idempotency-Key": idempotencyKey },
    });
    const data = (await response.json()) as TaskResponse;
    return {
      data,
      replayed: response.headers.get("X-Idempotent-Replayed") === "true",
      requestId: response.headers.get("X-Request-ID"),
    };
  },

  async updateTask(
    taskId: string,
    payload: TaskUpdatePayload,
  ): Promise<TaskResponse> {
    return requestJson<TaskResponse>(`/tasks/${encodeURIComponent(taskId)}`, {
      method: "PATCH",
      body: payload,
    });
  },

  async deleteTask(taskId: string): Promise<void> {
    await requestResponse(`/tasks/${encodeURIComponent(taskId)}`, {
      method: "DELETE",
    });
  },

  async restoreTask(taskId: string, version: number): Promise<TaskResponse> {
    return requestJson<TaskResponse>(
      `/tasks/${encodeURIComponent(taskId)}/restore`,
      {
        method: "POST",
        body: { version },
      },
    );
  },

  // --- Trilhas ---
  async analyzeTrilha(params: {
    objective: string;
    syllabus: string;
    image?: File | null;
  }): Promise<TrilhaAnalysisResponse> {
    const formData = new FormData();
    formData.append("objective", params.objective);
    if (params.syllabus.trim()) {
      formData.append("syllabus", params.syllabus);
    }
    if (params.image) {
      formData.append("image", params.image);
    }
    return requestJson<TrilhaAnalysisResponse>("/trilhas/analyze-image", {
      method: "POST",
      formData,
    });
  },

  async listTrilhas(params: {
    includeDeleted?: boolean;
    page?: number;
    size?: number;
  }): Promise<PaginatedResponse<TrilhaResponse>> {
    const qs = new URLSearchParams();
    if (params.includeDeleted) qs.set("include_deleted", "true");
    qs.set("page", String(params.page ?? 1));
    qs.set("size", String(params.size ?? 20));
    return requestJson<PaginatedResponse<TrilhaResponse>>(
      `/trilhas?${qs.toString()}`,
    );
  },

  async createTrilha(
    payload: TrilhaCreatePayload,
    idempotencyKey: string,
  ): Promise<IdempotentResult<TrilhaResponse>> {
    const response = await requestResponse("/trilhas", {
      method: "POST",
      body: payload,
      headers: { "Idempotency-Key": idempotencyKey },
    });
    const data = (await response.json()) as TrilhaResponse;
    return {
      data,
      replayed: response.headers.get("X-Idempotent-Replayed") === "true",
      requestId: response.headers.get("X-Request-ID"),
    };
  },

  async deleteTrilha(trilhaId: string): Promise<void> {
    await requestResponse(`/trilhas/${encodeURIComponent(trilhaId)}`, {
      method: "DELETE",
    });
  },

  async restoreTrilha(trilhaId: string, version: number): Promise<TrilhaResponse> {
    return requestJson<TrilhaResponse>(
      `/trilhas/${encodeURIComponent(trilhaId)}/restore`,
      {
        method: "POST",
        body: { version },
      },
    );
  },
};
