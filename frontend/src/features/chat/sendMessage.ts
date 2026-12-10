import { api, messageFor } from "../../api/api";
import type { AttachmentRef, StreamDone } from "../../api/types";
import type { AppDispatch } from "../../app/store";
import { chatActions } from "./chatSlice";

/** Chats this page is following an answer for (one reader per chat). */
const following = new Set<string>();

export function isFollowing(conversationId: string) {
  return following.has(conversationId);
}

/** Ask the server to stop the answer; the text so far is kept and arrives as `done`. */
export async function stopAnswer(conversationId: string) {
  await fetch(`/api/conversations/${conversationId}/stop`, { method: "POST" }).catch(() => undefined);
}

/** Parse a Server-Sent Events byte stream into {event, data} pairs (comments are skipped). */
async function* readEvents(body: ReadableStream<Uint8Array>) {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    let end: number;
    while ((end = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      let event = "message";
      const data: string[] = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
      }
      if (data.length) yield { event, data: JSON.parse(data.join("\n")) as Record<string, unknown> };
    }
  }
}

/** Follow one answer stream until it ends, then show the saved chat. */
async function follow(dispatch: AppDispatch, id: string, resuming: boolean, open: () => Promise<Response>) {
  following.add(id);
  const refresh = async () => {
    await dispatch(api.endpoints.getConversation.initiate(id, { subscribe: false, forceRefetch: true }));
    dispatch(api.util.invalidateTags(["Conversations"]));
  };
  try {
    const res = await open();
    if (!res.ok || !res.body) {
      const body = await res.json().catch(() => null);
      if (resuming && res.status === 404) {
        // the answer finished in the meantime: just show the saved chat
        await refresh();
        dispatch(chatActions.cleared({ id }));
        return;
      }
      dispatch(chatActions.failed({ id, error: messageFor(res.status, body) }));
      await refresh();
      return;
    }
    // the server has saved the title by now: show it in the sidebar straight away
    dispatch(api.util.invalidateTags(["Conversations"]));
    let finished = false;
    for await (const { event, data } of readEvents(res.body)) {
      if (event === "run") dispatch(chatActions.runInfo({ id, startedAt: Number(data.started_at) * 1000 }));
      else if (event === "status") dispatch(chatActions.status({ id, text: String(data.text ?? "") }));
      else if (event === "token") dispatch(chatActions.token({ id, text: String(data.text ?? "") }));
      else if (event === "reset") dispatch(chatActions.reset({ id }));
      else if (event === "error") {
        finished = true;
        dispatch(chatActions.failed({ id, error: String(data.message || "Something went wrong while answering. Please try again.") }));
      } else if (event === "done") {
        finished = true;
        const done = data as unknown as StreamDone;
        dispatch(chatActions.finishing({ id, answer: done.answer, meta: { model: done.model, seconds: done.seconds } }));
      }
    }
    // If the connection dropped before the end, the answer carries on on the server: show
    // what is saved, and the chat page reconnects while the chat is still answering.
    await refresh();
    dispatch(chatActions.cleared({ id, keepError: finished }));
  } catch {
    await refresh().catch(() => undefined);
    if (resuming) dispatch(chatActions.cleared({ id }));
    else dispatch(chatActions.failed({ id, error: messageFor("FETCH_ERROR") }));
  } finally {
    following.delete(id);
  }
}

interface SendArgs {
  conversationId: string;
  text: string;
  attachments: AttachmentRef[];
  model?: string;
  reasoning?: string | null;
  baseCount: number;
}

/** Send a message and follow its answer as it streams. Runs outside any page component, so
 *  the user can switch chats (or send in another chat) while it is answering. The answer is
 *  produced on the server either way: closing or reloading the page doesn't lose it. */
export function sendMessage({ conversationId: id, text, attachments, model, reasoning, baseCount }: SendArgs) {
  return async (dispatch: AppDispatch) => {
    dispatch(chatActions.started({ id, question: text, attachments, baseCount }));
    await follow(dispatch, id, false, () =>
      fetch(`/api/conversations/${id}/messages/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content: text, model: model || undefined, reasoning: reasoning ?? undefined,
          attachment_ids: attachments.map((a) => a.id) }),
      }),
    );
  };
}

/** Pick up an answer that is still being produced (after a reload, or from another tab).
 *  `savedCount` = messages in the saved chat; its last one is the question being answered. */
export function resumeAnswer(conversationId: string, savedCount: number) {
  return async (dispatch: AppDispatch) => {
    if (following.has(conversationId)) return;
    dispatch(chatActions.started({ id: conversationId, question: "", attachments: [], baseCount: Math.max(0, savedCount - 1) }));
    await follow(dispatch, conversationId, true, () => fetch(`/api/conversations/${conversationId}/stream`));
  };
}
