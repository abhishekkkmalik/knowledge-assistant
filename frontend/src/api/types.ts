export interface Health {
  status: "ok" | "degraded";
  checks: Record<string, { ok: boolean; error?: string; [k: string]: unknown }>;
}

/** The one setting a model offers: reasoning effort (gpt-oss) or thinking on/off. */
export interface ModelSetting {
  kind: "effort" | "thinking";
  label: string;
  choices: string[];
  default: string;
  help: string;
}

/** A local Ollama model, as Ollama describes it (nothing is configured by hand). */
export interface ModelInfo {
  name: string;
  size_bytes: number | null;
  capabilities: string[];
  family: string | null;
  parameter_size: string | null;
  quantization: string | null;
  context_length: number | null;
  vision: boolean;
  /** false = it can't call tools, so it can't read the data */
  usable: boolean;
  unusable_reason: string | null;
  setting: ModelSetting | null;
}

export interface Models {
  default: string;
  /** usable model names */
  installed: string[];
  loaded: string[];
  models: ModelInfo[];
}

/** The model and setting for a chat. reasoning null = the model has no setting. */
export interface ModelChoice {
  model: string;
  reasoning: string | null;
}

export interface Dataset {
  id: number;
  name: string;
  slug: string;
  description: string | null;
  created_at: string;
  file_count: number;
  latest_snapshot: string | null;
}

export interface Column {
  name: string;
  key: string;
  type: "number" | "date" | "text" | "bool" | "empty";
  format?: "currency" | "percent" | null;
}

export interface SheetInfo {
  sheet_name: string;
  table_name: string;
  row_count: number;
  columns: Column[];
  warnings: string[];
}

export type FileStatus = "processing" | "ready" | "partial" | "failed";

export interface FileInfo {
  id: number;
  original_name: string;
  file_type: string;
  size_bytes: number;
  snapshot_date: string | null;
  status: FileStatus;
  error: string | null;
  warnings: string[];
  uploaded_at: string;
  sheets: SheetInfo[];
  /** which user message the file was sent with; null = waiting in the composer */
  message_index?: number | null;
}

/** Text the assistant reads from a PDF, Word or text file. */
export interface FileText {
  name: string;
  text: string;
  char_count: number;
  truncated: boolean;
}

export interface UploadResult {
  original_name: string;
  file_id: number | null;
  snapshot_date: string | null;
  status: "processing" | "skipped_duplicate" | "rejected";
  message: string | null;
}

export interface Preview {
  sheet_name: string;
  table_name: string;
  columns: Column[];
  row_count: number;
  rows: Record<string, unknown>[];
  available_sheets: string[];
}

export interface Conversation {
  id: string;
  title: string | null;
  created_at: string;
  updated_at: string;
  /** the model and setting picked for this chat; null = the defaults */
  model?: string | null;
  reasoning?: string | null;
}

export interface TraceStep {
  tool: string;
  args: Record<string, unknown>;
  result: string | null;
}

/** A file shown on a message (or in the composer). */
export interface AttachmentRef {
  id: number;
  name: string;
  file_type: string;
  size_bytes: number;
  status: FileStatus;
}

/** What an answer was based on: names only. */
export interface Source {
  kind: "dataset" | "file";
  name: string;
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
  attachments?: AttachmentRef[];
  sources?: Source[];
  trace?: TraceStep[];
  /** answers: the model and setting that wrote them */
  model?: string | null;
  reasoning?: string | null;
}

export interface ConversationDetail extends Conversation {
  messages: ChatMessage[];
  attachments: FileInfo[];
  staged: FileInfo[];
  answering: boolean;
}

export interface MessageOut {
  answer: string;
  sources: Source[];
  trace: TraceStep[];
  model: string;
  reasoning?: string | null;
  seconds: number;
}

/** The `done` event of the answer stream. */
export type StreamDone = MessageOut;
