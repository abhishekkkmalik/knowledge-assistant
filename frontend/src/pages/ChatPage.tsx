import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Alert, Box, ButtonBase, Skeleton, Typography } from "@mui/material";
import UploadIcon from "@mui/icons-material/FileUploadOutlined";
import {
  api,
  errorText,
  useCreateConversationMutation,
  useDeleteAttachmentMutation,
  useGetConversationQuery,
  useGetModelsQuery,
  useUpdateChatSettingsMutation,
  useUploadAttachmentsMutation,
} from "../api/api";
import type { AttachmentRef, FileInfo, ModelChoice } from "../api/types";
import { useAppDispatch, useAppSelector } from "../app/store";
import { chatActions } from "../features/chat/chatSlice";
import { openFile, setModel, setReasoning } from "../features/ui/uiSlice";
import { chooseFor, settingLabel } from "../features/models/choice";
import { isFollowing, resumeAnswer, sendMessage, stopAnswer } from "../features/chat/sendMessage";
import Composer, { ComposerNote, type ComposerFile } from "../components/chat/Composer";
import { AssistantMessage, FailedMessage, StreamingMessage, UserMessage } from "../components/chat/Messages";

const SUGGESTIONS = [
  { title: "Summarise the latest sales report", prompt: "Give me a short summary of the latest Exec Sales Report." },
  { title: "Compare two dates", prompt: "How did EMEA revenue change from 7 Dec to 9 Dec?" },
  { title: "Draft an email", prompt: "Write a short, friendly email asking the team for their weekly status updates." },
  { title: "Explain a concept", prompt: "Explain the difference between revenue, gross margin and profit in simple terms." },
];

interface Upload {
  key: string;
  conversationId: string;
  name: string;
  size: number;
}

const NEW = "new";

function toRef(f: FileInfo): AttachmentRef {
  return { id: f.id, name: f.original_name, file_type: f.file_type, size_bytes: f.size_bytes, status: f.status };
}

export default function ChatPage() {
  const { conversationId } = useParams();
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const newChatModel = useAppSelector((s) => s.ui.model);
  const reasoningByModel = useAppSelector((s) => s.ui.reasoningByModel);
  const { data: models } = useGetModelsQuery();
  const pending = useAppSelector((s) => (conversationId ? s.chat.pending[conversationId] : undefined));
  const meta = useAppSelector((s) => (conversationId ? s.chat.meta[conversationId] : undefined));

  // ---------------------------------------------------------------- saved chat
  const { data, isLoading, error: loadError } = useGetConversationQuery(conversationId ?? "", {
    skip: !conversationId,
  });
  const conv = data && data.id === conversationId ? data : undefined;
  const messages = conv?.messages ?? [];
  // still answering on the server (the page was reloaded, or another tab sent it): follow it
  const answeringElsewhere = !!conv?.answering && !pending;
  useEffect(() => {
    if (conv && answeringElsewhere && !isFollowing(conv.id)) dispatch(resumeAnswer(conv.id, conv.messages.length));
  }, [conv, answeringElsewhere, dispatch]);

  // ---------------------------------------------------------------- model and setting (kept per chat)
  const chosen = chooseFor(models, conv, newChatModel, reasoningByModel);
  const choice: ModelChoice = { model: chosen.model, reasoning: chosen.reasoning };
  const [updateChatSettings] = useUpdateChatSettingsMutation();
  function choose(c: ModelChoice) {
    // new chats start with the last pick; this chat keeps its own
    dispatch(setModel(models && c.model === models.default ? "" : c.model));
    if (c.reasoning) dispatch(setReasoning({ model: c.model, reasoning: c.reasoning }));
    if (conversationId) updateChatSettings({ id: conversationId, ...c }).unwrap().catch((e) => setNotice(errorText(e)));
  }

  const [createConversation] = useCreateConversationMutation();
  const [uploadAttachments] = useUploadAttachmentsMutation();
  const [deleteAttachment] = useDeleteAttachmentMutation();

  // ---------------------------------------------------------------- per-chat drafts
  const drafts = useRef(new Map<string, string>());
  const key = conversationId ?? NEW;
  const [draft, setDraftState] = useState("");
  useEffect(() => setDraftState(drafts.current.get(key) ?? ""), [key]);
  const setDraft = (text: string, k = key) => {
    drafts.current.set(k, text);
    if (k === key) setDraftState(text);
  };

  const [uploads, setUploads] = useState<Upload[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  useEffect(() => setNotice(null), [conversationId]);

  const busy = pending?.phase === "streaming" || pending?.phase === "saving";
  const answering = busy || answeringElsewhere;
  const sentIds = new Set(pending?.attachments.map((a) => a.id) ?? []);
  const staged = (conv?.staged ?? []).filter((f) => !sentIds.has(f.id));
  const uploadsHere = uploads.filter((u) => u.conversationId === conversationId);

  async function ensureConversation(): Promise<string> {
    if (conversationId) return conversationId;
    const c = await createConversation().unwrap();
    drafts.current.set(c.id, drafts.current.get(NEW) ?? "");
    drafts.current.delete(NEW);
    navigate(`/chat/${c.id}`);
    return c.id;
  }

  async function send(textIn?: string) {
    const text = (textIn ?? draft).trim();
    if (!text || answering) return;
    setNotice(null);
    try {
      const id = await ensureConversation();
      const baseCount = id === conversationId ? messages.length : 0;
      setDraft("", id);
      if (id === key || key === NEW) setDraftState("");
      dispatch(sendMessage({ conversationId: id, text, attachments: staged.map(toRef), model: choice.model,
        reasoning: choice.reasoning, baseCount }));
    } catch (err) {
      setNotice(errorText(err));
    }
  }

  async function attach(files: File[]) {
    if (!files.length) return;
    setNotice(null);
    let id: string;
    try {
      id = await ensureConversation();
    } catch (err) {
      setNotice(errorText(err));
      return;
    }
    const entries = files.map((f) => ({ key: crypto.randomUUID(), conversationId: id, name: f.name, size: f.size }));
    setUploads((u) => [...u, ...entries]);
    try {
      const result = await uploadAttachments({ id, files }).unwrap();
      const failed = result.filter((f) => f.status === "failed");
      if (failed.length)
        setNotice(failed.map((f) => `${f.original_name}: ${f.error ?? "could not be read"}`).join(" · "));
      await dispatch(api.endpoints.getConversation.initiate(id, { subscribe: false, forceRefetch: true }));
    } catch (err) {
      setNotice(errorText(err));
    } finally {
      const done = new Set<string>(entries.map((e) => e.key));
      setUploads((u) => u.filter((x) => !done.has(x.key)));
    }
  }

  const composerFiles: ComposerFile[] = [
    ...staged.map((f) => ({
      key: `f${f.id}`, name: f.original_name, fileType: f.file_type, size: f.size_bytes,
      state: f.status,
      detail: [f.error, ...f.warnings].filter(Boolean).join("\n") || null,
      onOpen: () => dispatch(openFile({ id: f.id, name: f.original_name, fileType: f.file_type, size: f.size_bytes })),
      onRemove: () =>
        deleteAttachment({ id: conversationId!, fileId: f.id }).unwrap().catch((e) => setNotice(errorText(e))),
    })),
    ...uploadsHere.map((u) => ({ key: u.key, name: u.name, size: u.size, state: "uploading" as const })),
  ];
  const canSend = !!draft.trim() && !answering && uploadsHere.length === 0 && !staged.some((f) => f.status === "processing");

  // ---------------------------------------------------------------- scrolling
  const scroller = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  useEffect(() => {
    stick.current = true;
  }, [conversationId]);
  useLayoutEffect(() => {
    const el = scroller.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [conv?.id, messages.length, pending?.text, pending?.status, pending?.phase, answeringElsewhere]);

  // ---------------------------------------------------------------- what to show
  const empty = !conversationId || (conv && messages.length === 0 && !pending);
  const showQuestion = pending && messages.length <= pending.baseCount;
  const showSaved = pending?.phase === "saving" && messages.length < pending.baseCount + 2;

  function dismissError() {
    if (!pending || !conversationId) return;
    if (messages.length <= pending.baseCount && !draft.trim()) setDraft(pending.question);
    dispatch(chatActions.cleared({ id: conversationId }));
  }

  const composer = (
    <Composer
      draft={draft}
      onDraft={setDraft}
      files={composerFiles}
      onAttach={attach}
      onSend={() => send()}
      canSend={canSend}
      answering={answering}
      onStop={() => conversationId && stopAnswer(conversationId)}
      placeholder={empty ? "Ask anything, or attach a file" : "Reply…"}
      focusKey={key}
      choice={choice}
      onChoose={choose}
    />
  );

  return (
    <Box
      sx={{ position: "relative", flex: 1, minHeight: 0, display: "flex", flexDirection: "column" }}
      onDragOver={(e) => {
        if (e.dataTransfer.types.includes("Files")) {
          e.preventDefault();
          setDragging(true);
        }
      }}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false);
      }}
      onDrop={(e) => {
        if (!e.dataTransfer.files.length) return;
        e.preventDefault();
        setDragging(false);
        attach(Array.from(e.dataTransfer.files));
      }}
    >
      {dragging && (
        <Box sx={(t) => ({ position: "absolute", inset: 12, zIndex: 10, borderRadius: 4, border: `2px dashed ${t.palette.primary.main}`,
          bgcolor: t.palette.mode === "light" ? "rgba(255,255,255,.9)" : "rgba(30,30,32,.9)",
          display: "grid", placeItems: "center", pointerEvents: "none" })}>
          <Box sx={{ textAlign: "center" }}>
            <UploadIcon sx={{ fontSize: 40, color: "primary.main" }} />
            <Typography sx={{ fontWeight: 600, mt: 1 }}>Drop files to attach them to your next message</Typography>
            <Typography variant="body2" color="text.secondary">They stay in this chat and are not added to the Drive.</Typography>
          </Box>
        </Box>
      )}

      {/* ---------------------------------------------------------------- header */}
      <Box sx={{ height: 52, flexShrink: 0, display: "flex", alignItems: "center", px: 3 }}>
        <Typography noWrap sx={{ fontSize: 15, fontWeight: 550, color: "text.secondary" }}>
          {conv?.title ?? ""}
        </Typography>
      </Box>

      {empty ? (
        /* ---------------------------------------------------------------- empty state */
        <Box sx={{ flex: 1, overflowY: "auto", display: "flex", flexDirection: "column", justifyContent: "center", px: 2, pb: "12vh" }}>
          <Box sx={{ width: "100%", maxWidth: 768, mx: "auto" }}>
            <Typography sx={{ fontSize: { xs: 26, md: 30 }, fontWeight: 600, textAlign: "center", mb: 3.5, letterSpacing: -0.3 }}>
              How can I help today?
            </Typography>
            {notice && <Alert severity="warning" onClose={() => setNotice(null)} sx={{ mb: 1.5, borderRadius: 2 }}>{notice}</Alert>}
            {composer}
            <Box sx={{ display: "grid", gridTemplateColumns: { xs: "minmax(0, 1fr)", sm: "repeat(2, minmax(0, 1fr))" }, gap: 1.25, mt: 2.5 }}>
              {SUGGESTIONS.map((s) => (
                <ButtonBase
                  key={s.title}
                  onClick={() => send(s.prompt)}
                  sx={(t) => ({ display: "block", minWidth: 0, textAlign: "left", p: 1.75, borderRadius: 3, border: `1px solid ${t.palette.divider}`,
                    "&:hover": { bgcolor: t.palette.surface.hover } })}
                >
                  <Typography sx={{ fontSize: 14, fontWeight: 600 }}>{s.title}</Typography>
                  <Typography sx={{ fontSize: 13, color: "text.secondary", mt: 0.25 }} noWrap>{s.prompt}</Typography>
                </ButtonBase>
              ))}
            </Box>
          </Box>
        </Box>
      ) : (
        <>
          {/* ---------------------------------------------------------------- thread */}
          <Box
            ref={scroller}
            onScroll={(e) => {
              const el = e.currentTarget;
              stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
            }}
            sx={{ flex: 1, overflowY: "auto", px: 2 }}
          >
            <Box sx={{ maxWidth: 768, mx: "auto", pt: 2, pb: 4 }}>
              {isLoading && !pending && [0, 1, 2].map((i) => <Skeleton key={i} height={i % 2 ? 80 : 44} sx={{ mb: 2 }} />)}
              {loadError && <Alert severity="error">{errorText(loadError)}</Alert>}
              {messages.map((m, i) =>
                m.role === "user" ? (
                  <UserMessage key={i} text={m.content} attachments={m.attachments} />
                ) : (
                  <AssistantMessage key={i} text={m.content} sources={m.sources}
                    model={m.model} setting={settingLabel(models?.models.find((x) => x.name === m.model), m.reasoning)}
                    meta={meta?.index === i ? meta : undefined} last={i === messages.length - 1 && !pending} />
                ),
              )}
              {showQuestion && <UserMessage text={pending.question} attachments={pending.attachments} />}
              {pending?.phase === "streaming" && (
                <StreamingMessage status={pending.status} text={pending.text} startedAt={pending.startedAt} />
              )}
              {showSaved && <AssistantMessage text={pending.text} />}
              {pending?.phase === "error" && <FailedMessage error={pending.error ?? "Something went wrong."} onDismiss={dismissError} />}
            </Box>
          </Box>

          {/* ---------------------------------------------------------------- composer */}
          <Box sx={{ px: 2, pb: 1.5 }}>
            <Box sx={{ maxWidth: 768, mx: "auto" }}>
              {notice && <Alert severity="warning" onClose={() => setNotice(null)} sx={{ mb: 1, borderRadius: 2 }}>{notice}</Alert>}
              {composer}
              <ComposerNote>Runs on this machine. Answers can be wrong, so check important figures.</ComposerNote>
            </Box>
          </Box>
        </>
      )}
    </Box>
  );
}
