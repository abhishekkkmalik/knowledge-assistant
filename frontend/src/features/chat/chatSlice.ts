import { createSlice, type PayloadAction } from "@reduxjs/toolkit";
import type { AttachmentRef } from "../../api/types";

/** A question being answered in one chat. Kept per conversation, so several chats can be
 *  answering at once and switching chats never loses progress. */
export interface PendingTurn {
  question: string;
  attachments: AttachmentRef[];
  /** messages in the saved chat before this question: the pending bubbles disappear once
   *  the refetched chat contains the question (and its answer) */
  baseCount: number;
  startedAt: number;
  status: string | null;
  text: string;
  phase: "streaming" | "saving" | "error";
  error?: string;
}

export interface AnswerMeta {
  model: string;
  seconds: number;
  /** index of the assistant message this belongs to */
  index: number;
}

interface ChatState {
  pending: Record<string, PendingTurn>;
  meta: Record<string, AnswerMeta>;
}

const initialState: ChatState = { pending: {}, meta: {} };

const chatSlice = createSlice({
  name: "chat",
  initialState,
  reducers: {
    started(state, a: PayloadAction<{ id: string; question: string; attachments: AttachmentRef[]; baseCount: number }>) {
      const { id, ...rest } = a.payload;
      state.pending[id] = { ...rest, startedAt: Date.now(), status: null, text: "", phase: "streaming" };
    },
    status(state, a: PayloadAction<{ id: string; text: string }>) {
      const p = state.pending[a.payload.id];
      if (p) p.status = a.payload.text;
    },
    token(state, a: PayloadAction<{ id: string; text: string }>) {
      const p = state.pending[a.payload.id];
      if (p) {
        p.text += a.payload.text;
        p.status = null;
      }
    },
    reset(state, a: PayloadAction<{ id: string }>) {
      const p = state.pending[a.payload.id];
      if (p) p.text = "";
    },
    finishing(state, a: PayloadAction<{ id: string; answer: string; meta: { model: string; seconds: number } }>) {
      const p = state.pending[a.payload.id];
      if (p) {
        p.text = a.payload.answer;
        p.phase = "saving";
        p.status = null;
        state.meta[a.payload.id] = { ...a.payload.meta, index: p.baseCount + 1 };
      }
    },
    /** the server's start time (a resumed answer started before this page loaded) */
    runInfo(state, a: PayloadAction<{ id: string; startedAt: number }>) {
      const p = state.pending[a.payload.id];
      if (p && Number.isFinite(a.payload.startedAt)) p.startedAt = a.payload.startedAt;
    },
    failed(state, a: PayloadAction<{ id: string; error: string }>) {
      const p = state.pending[a.payload.id];
      if (p) {
        p.phase = "error";
        p.error = a.payload.error;
        p.status = null;
      }
    },
    /** keepError: leave a failed turn on screen until the user dismisses it */
    cleared(state, a: PayloadAction<{ id: string; keepError?: boolean }>) {
      if (a.payload.keepError && state.pending[a.payload.id]?.phase === "error") return;
      delete state.pending[a.payload.id];
    },
  },
});

export const chatActions = chatSlice.actions;
export default chatSlice.reducer;
