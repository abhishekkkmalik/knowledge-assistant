import { createApi, fetchBaseQuery } from "@reduxjs/toolkit/query/react";
import type {
  Conversation,
  ConversationDetail,
  Dataset,
  FileInfo,
  FileText,
  Health,
  ModelChoice,
  Models,
  Preview,
  UploadResult,
} from "./types";

export const api = createApi({
  reducerPath: "api",
  baseQuery: fetchBaseQuery({ baseUrl: "/api" }),
  tagTypes: ["Datasets", "Files", "Conversations", "Conversation"],
  endpoints: (b) => ({
    // ------------------------------------------------------------ system
    getHealth: b.query<Health, void>({ query: () => "/health" }),
    getModels: b.query<Models, void>({ query: () => "/models" }),
    /** Load a model into memory ahead of its first message (picked in the composer). */
    warmModel: b.mutation<{ model: string; loaded: boolean }, string>({
      query: (model) => ({ url: "/models/warm", method: "POST", body: { model } }),
    }),

    // ------------------------------------------------------------ drive
    listDatasets: b.query<Dataset[], void>({
      query: () => "/datasets",
      providesTags: ["Datasets"],
    }),
    createDataset: b.mutation<Dataset, { name: string; description?: string }>({
      query: (body) => ({ url: "/datasets", method: "POST", body }),
      invalidatesTags: ["Datasets"],
    }),
    deleteDataset: b.mutation<void, number>({
      query: (id) => ({ url: `/datasets/${id}`, method: "DELETE" }),
      invalidatesTags: ["Datasets"],
    }),
    listFiles: b.query<FileInfo[], number>({
      query: (datasetId) => `/datasets/${datasetId}/files`,
      providesTags: (_r, _e, datasetId) => [{ type: "Files", id: datasetId }],
    }),
    uploadFiles: b.mutation<
      UploadResult[],
      { datasetId: number; files: File[]; snapshotDate?: string; allowDuplicate?: boolean }
    >({
      query: ({ datasetId, files, snapshotDate, allowDuplicate }) => {
        const form = new FormData();
        files.forEach((f) => form.append("files", f));
        if (snapshotDate) form.append("snapshot_date", snapshotDate);
        if (allowDuplicate) form.append("allow_duplicate", "true");
        return { url: `/datasets/${datasetId}/files`, method: "POST", body: form };
      },
      invalidatesTags: (_r, _e, { datasetId }) => [{ type: "Files", id: datasetId }, "Datasets"],
    }),
    deleteFile: b.mutation<void, { fileId: number; datasetId: number }>({
      query: ({ fileId }) => ({ url: `/files/${fileId}`, method: "DELETE" }),
      invalidatesTags: (_r, _e, { datasetId }) => [{ type: "Files", id: datasetId }, "Datasets"],
    }),
    getFile: b.query<FileInfo, number>({
      query: (fileId) => `/files/${fileId}`,
    }),
    getFileText: b.query<FileText, number>({
      query: (fileId) => `/files/${fileId}/text`,
    }),
    previewFile: b.query<Preview, { fileId: number; sheet?: string; limit?: number }>({
      query: ({ fileId, sheet, limit = 100 }) => ({
        url: `/files/${fileId}/preview`,
        params: { limit, ...(sheet ? { sheet } : {}) },
      }),
    }),

    // ------------------------------------------------------------ chat
    listConversations: b.query<Conversation[], void>({
      query: () => "/conversations",
      providesTags: ["Conversations"],
    }),
    createConversation: b.mutation<Conversation, void>({
      query: () => ({ url: "/conversations", method: "POST", body: {} }),
      invalidatesTags: ["Conversations"],
    }),
    getConversation: b.query<ConversationDetail, string>({
      query: (id) => `/conversations/${id}`,
      providesTags: (_r, _e, id) => [{ type: "Conversation", id }],
    }),
    /** Save the model and setting picked for a chat (shown at once; saved in the background). */
    updateChatSettings: b.mutation<Conversation, { id: string } & ModelChoice>({
      query: ({ id, model, reasoning }) => ({ url: `/conversations/${id}`, method: "PATCH", body: { model, reasoning } }),
      async onQueryStarted({ id, model, reasoning }, { dispatch, queryFulfilled }) {
        const patch = dispatch(api.util.updateQueryData("getConversation", id, (c) => {
          c.model = model;
          c.reasoning = reasoning;
        }));
        try {
          await queryFulfilled;
        } catch {
          patch.undo();
        }
      },
    }),
    deleteConversation: b.mutation<void, string>({
      query: (id) => ({ url: `/conversations/${id}`, method: "DELETE" }),
      invalidatesTags: ["Conversations"],
    }),
    uploadAttachments: b.mutation<FileInfo[], { id: string; files: File[] }>({
      query: ({ id, files }) => {
        const form = new FormData();
        files.forEach((f) => form.append("files", f));
        return { url: `/conversations/${id}/attachments`, method: "POST", body: form };
      },
      invalidatesTags: (_r, _e, { id }) => [{ type: "Conversation", id }, "Conversations"],
    }),
    deleteAttachment: b.mutation<void, { id: string; fileId: number }>({
      query: ({ id, fileId }) => ({ url: `/conversations/${id}/attachments/${fileId}`, method: "DELETE" }),
      invalidatesTags: (_r, _e, { id }) => [{ type: "Conversation", id }],
    }),
  }),
});

export const {
  useGetHealthQuery,
  useGetModelsQuery,
  useWarmModelMutation,
  useListDatasetsQuery,
  useCreateDatasetMutation,
  useDeleteDatasetMutation,
  useListFilesQuery,
  useUploadFilesMutation,
  useDeleteFileMutation,
  usePreviewFileQuery,
  useGetFileQuery,
  useGetFileTextQuery,
  useListConversationsQuery,
  useCreateConversationMutation,
  useGetConversationQuery,
  useDeleteConversationMutation,
  useUpdateChatSettingsMutation,
  useUploadAttachmentsMutation,
  useDeleteAttachmentMutation,
} = api;

/** A plain sentence for a failed request. The server's own `detail` is written for users
 *  (it never contains exception text); anything else is described here, never shown raw. */
export function messageFor(status: unknown, body?: unknown): string {
  const detail = (body as { detail?: unknown } | null | undefined)?.detail;
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) return "Some of the information sent isn't valid.";
  switch (status) {
    case "FETCH_ERROR":
      return "Can't reach the server. Check that it's running, then try again.";
    case "TIMEOUT_ERROR":
      return "The server took too long to reply. Please try again.";
    case "PARSING_ERROR":
      return "The server sent an unexpected reply. It may be restarting, so try again in a moment.";
    case 404:
      return "This item wasn't found. It may have been deleted.";
    case 409:
      return "That can't be done right now. Please try again in a moment.";
    case 413:
      return "That file is too large to upload.";
    case 502:
    case 503:
    case 504:
      return "The server isn't available right now. Check that it's running, then try again.";
  }
  if (typeof status === "number" && status >= 500) return "Something went wrong on the server. Please try again.";
  return "That didn't work. Please try again.";
}

/** Turn an RTK Query error (or anything thrown) into one readable line. */
export function errorText(err: unknown): string {
  if (!err) return "";
  const e = err as { status?: unknown; originalStatus?: unknown; data?: unknown };
  // PARSING_ERROR: the reply wasn't JSON (e.g. a proxy error page); judge it by its HTTP status
  if (e.status === "PARSING_ERROR" && typeof e.originalStatus === "number" && e.originalStatus >= 500)
    return messageFor(e.originalStatus);
  return messageFor(e.status, e.data);
}

/** The original file: shown by the browser (PDF, text, images) or, with `download`, saved. */
export const fileContentUrl = (fileId: number, download = false) =>
  `/api/files/${fileId}/content${download ? "?download=true" : ""}`;
