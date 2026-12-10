import { useEffect, useState } from "react";
import { Alert, Box, Button, Chip, IconButton, Tooltip, Typography } from "@mui/material";
import CopyIcon from "@mui/icons-material/ContentCopyOutlined";
import DoneIcon from "@mui/icons-material/Check";
import DatasetIcon from "@mui/icons-material/TableChartOutlined";
import FileIcon from "@mui/icons-material/InsertDriveFileOutlined";
import type { AttachmentRef, Source } from "../../api/types";
import { useAppDispatch } from "../../app/store";
import type { AnswerMeta } from "../../features/chat/chatSlice";
import { openFile } from "../../features/ui/uiSlice";
import FileCard from "./FileCard";
import Markdown from "./Markdown";

export function UserMessage({ text, attachments = [] }: { text: string; attachments?: AttachmentRef[] }) {
  const dispatch = useAppDispatch();
  return (
    <Box sx={{ display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 1, mb: 3 }}>
      {attachments.length > 0 && (
        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1, justifyContent: "flex-end", maxWidth: "85%" }}>
          {attachments.map((f) => (
            <FileCard key={f.id} name={f.name} fileType={f.file_type} size={f.size_bytes}
              state={f.status === "processing" ? "processing" : f.status}
              onOpen={() => dispatch(openFile({ id: f.id, name: f.name, fileType: f.file_type, size: f.size_bytes }))} />
          ))}
        </Box>
      )}
      {text && (
        <Box sx={(t) => ({ maxWidth: "85%", px: 2, py: 1.25, borderRadius: "20px", bgcolor: t.palette.surface.bubble,
          whiteSpace: "pre-wrap", overflowWrap: "anywhere", fontSize: 15, lineHeight: 1.6 })}>
          {text}
        </Box>
      )}
    </Box>
  );
}

function SourceChips({ sources }: { sources: Source[] }) {
  if (!sources.length) return null;
  return (
    <Box sx={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 0.75, mt: 1.5 }}>
      <Typography variant="caption" color="text.secondary" sx={{ mr: 0.25 }}>Sources</Typography>
      {sources.map((s) => (
        <Tooltip key={`${s.kind}:${s.name}`} title={s.kind === "dataset" ? "Drive dataset" : "File attached to this chat"}>
          <Chip
            size="small" variant="outlined" label={s.name}
            icon={s.kind === "dataset" ? <DatasetIcon /> : <FileIcon />}
            sx={{ maxWidth: 260, height: 26, "& .MuiChip-icon": { fontSize: 15, ml: 0.75 } }}
          />
        </Tooltip>
      ))}
    </Box>
  );
}

function CopyButton({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <Tooltip title={done ? "Copied" : "Copy"}>
      <IconButton
        size="small"
        onClick={async () => {
          await navigator.clipboard?.writeText(text).catch(() => undefined);
          setDone(true);
          setTimeout(() => setDone(false), 1500);
        }}
      >
        {done ? <DoneIcon sx={{ fontSize: 16 }} /> : <CopyIcon sx={{ fontSize: 16 }} />}
      </IconButton>
    </Tooltip>
  );
}

export function AssistantMessage({ text, sources = [], meta, last, model, setting }: {
  text: string; sources?: Source[]; meta?: AnswerMeta; last?: boolean;
  /** the model and setting that wrote a saved answer */
  model?: string | null; setting?: string;
}) {
  const by = [meta?.model || model, setting].filter(Boolean).join(" · ");
  const time = meta ? `${meta.seconds < 10 ? meta.seconds.toFixed(1) : meta.seconds.toFixed(0)} s` : "";
  return (
    <Box sx={{ mb: 3, "&:hover .actions": { opacity: 1 } }}>
      <Markdown text={text || "_(no answer)_"} />
      <SourceChips sources={sources} />
      <Box className="actions" sx={{ display: "flex", alignItems: "center", gap: 0.5, mt: 0.75, ml: -0.75,
        opacity: last ? 1 : 0, transition: "opacity .15s" }}>
        <CopyButton text={text} />
        {(by || time) && (
          <Typography variant="caption" color="text.secondary">
            {[by, time].filter(Boolean).join(" · ")}
          </Typography>
        )}
      </Box>
    </Box>
  );
}

function useElapsed(startedAt: number) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  return Math.max(0, Math.floor((now - startedAt) / 1000));
}

/** The answer while it is being written: a status line until text arrives, then the text. */
export function StreamingMessage({ status, text, startedAt }: { status: string | null; text: string; startedAt: number }) {
  const s = useElapsed(startedAt);
  return (
    <Box sx={{ mb: 3 }}>
      {text ? (
        <Markdown text={text} cursor />
      ) : (
        <Box sx={{ display: "flex", alignItems: "center", gap: 1.25, minHeight: 28 }}>
          <Box sx={{ width: 10, height: 10, borderRadius: "50%", bgcolor: "primary.main", animation: "kaPulse 1.2s ease-in-out infinite" }} />
          <Typography
            sx={(t) => ({
              fontSize: 15,
              background: `linear-gradient(90deg, ${t.palette.text.secondary} 0%, ${t.palette.text.secondary} 40%, ${t.palette.text.primary} 50%, ${t.palette.text.secondary} 60%, ${t.palette.text.secondary} 100%)`,
              backgroundSize: "200% 100%", WebkitBackgroundClip: "text", backgroundClip: "text", color: "transparent",
              animation: "kaShimmer 2s linear infinite",
            })}
          >
            {status || "Thinking…"}
          </Typography>
          {s >= 3 && <Typography variant="caption" color="text.secondary">{s}s</Typography>}
        </Box>
      )}
    </Box>
  );
}

export function FailedMessage({ error, onDismiss }: { error: string; onDismiss: () => void }) {
  return (
    <Alert severity="error" sx={{ mb: 3, borderRadius: 2 }}
      action={<Button color="inherit" size="small" onClick={onDismiss}>Dismiss</Button>}>
      {error}
    </Alert>
  );
}
