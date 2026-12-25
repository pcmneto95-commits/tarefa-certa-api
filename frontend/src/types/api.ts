export interface ProblemDetails {
  type?: string;
  title?: string;
  status?: number;
  detail?: string;
  instance?: string;
  request_id?: string;
  errors?: Array<{
    loc?: Array<string | number>;
    msg?: string;
    type?: string;
  }>;
}

export interface UserResponse {
  id: string;
  name: string;
  email: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface TokenPair {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
}

export type TaskStatus = "pendente" | "em_andamento" | "concluida";
export type TaskPriority = "baixa" | "media" | "alta";

export interface TaskResponse {
  id: string;
  owner_id: string;
  title: string;
  description: string | null;
  status: TaskStatus;
  priority: TaskPriority;
  due_date: string | null;
  version: number;
  deleted_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface TaskCreatePayload {
  title: string;
  description?: string | null;
  status?: TaskStatus;
  priority?: TaskPriority;
  due_date?: string | null;
}

export interface TaskUpdatePayload {
  version: number;
  title?: string;
  description?: string | null;
  status?: TaskStatus;
  priority?: TaskPriority;
  due_date?: string | null;
}

export type AiSource = "gemini" | "fallback" | "manual";

export interface TrilhaAnalysisResponse {
  focus_items: string[];
  skip_items: string[];
  relevance_score: number;
  summary: string;
  extracted_text: string | null;
  ai_source: "gemini" | "fallback";
}

export interface TrilhaCreatePayload {
  title: string;
  objective: string;
  syllabus?: string;
  focus_items?: string[] | null;
  skip_items?: string[] | null;
  relevance_score?: number | null;
}

export interface TrilhaResponse {
  id: string;
  owner_id: string;
  title: string;
  objective: string;
  syllabus: string;
  focus_items: string[];
  skip_items: string[];
  relevance_score: number;
  ai_source: AiSource;
  version: number;
  deleted_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

export interface IdempotentResult<T> {
  data: T;
  replayed: boolean;
  requestId: string | null;
}
