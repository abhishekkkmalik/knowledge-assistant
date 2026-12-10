import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import {
  Box,
  IconButton,
  InputBase,
  Tooltip,
  Typography,
} from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import SendIcon from "@mui/icons-material/ArrowUpward";
import StopIcon from "@mui/icons-material/Stop";
import type { ModelChoice } from "../../api/types";
import ModelPill from "./ModelPill";
import FileCard, { type FileCardProps } from "./FileCard";
import MicButton from "../../features/voice/MicButton";

export interface ComposerFile extends FileCardProps {
  key: string;
}

interface Props {
  draft: string;
  onDraft: (text: string) => void;
  files: ComposerFile[];
  onAttach: (files: File[]) => void;
  onSend: () => void;
  canSend: boolean;
  answering: boolean;
  onStop: () => void;
  /** more buttons, next to the mic */
  extraActions?: ReactNode;
  placeholder?: string;
  focusKey?: string;
  choice: ModelChoice;
  onChoose: (c: ModelChoice) => void;
}

export default function Composer({
  draft, onDraft, files, onAttach, onSend, canSend, answering, onStop, extraActions, placeholder, focusKey, choice, onChoose,
}: Props) {
  const input = useRef<HTMLTextAreaElement>(null);
  const picker = useRef<HTMLInputElement>(null);
  const [listening, setListening] = useState(false);
  const [micStop, setMicStop] = useState(0);
  const send = () => {
    setMicStop((n) => n + 1); // the words spoken so far stay; later ones don't leak into the next message
    onSend();
  };

  // Spoken words go where the cursor was when the mic was switched on, next to what is typed.
  const around = useRef({ before: "", after: "" });
  const draftNow = useRef(draft);
  draftNow.current = draft;
  const onBegin = useCallback(() => {
    const text = draftNow.current;
    const at = input.current?.selectionStart ?? text.length;
    around.current = { before: text.slice(0, at), after: text.slice(at) };
  }, []);
  const onTranscript = useCallback((spoken: string) => {
    const { before, after } = around.current;
    const pre = before && spoken && !/\s$/.test(before) ? " " : "";
    const post = after && spoken && !/^\s/.test(after) ? " " : "";
    onDraft(before + pre + spoken + post + after);
  }, [onDraft]);
  useEffect(() => {
    if (!listening) input.current?.focus();
  }, [listening]);

  useEffect(() => {
    input.current?.focus();
  }, [focusKey]);

  return (
    <Box
      sx={(t) => ({
        borderRadius: "24px", border: `1px solid ${t.palette.divider}`, bgcolor: t.palette.surface.composer,
        boxShadow: t.palette.mode === "light" ? "0 2px 12px rgba(0,0,0,.06)" : "0 2px 12px rgba(0,0,0,.35)",
        px: 1.25, pt: 1.25, pb: 1,
        "&:focus-within": { borderColor: t.palette.mode === "light" ? "#c9c9ce" : "#4a4a4f" },
      })}
    >
      {files.length > 0 && (
        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1, px: 0.5, pb: 1 }}>
          {files.map(({ key, ...f }) => <FileCard key={key} {...f} />)}
        </Box>
      )}
      <InputBase
        inputRef={input}
        multiline
        maxRows={10}
        fullWidth
        value={draft}
        placeholder={listening ? "Listening… speak now" : placeholder ?? "Ask anything"}
        onChange={(e) => onDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            if (canSend) send();
          }
        }}
        onPaste={(e) => {
          const pasted = Array.from(e.clipboardData.files);
          if (pasted.length) {
            e.preventDefault();
            onAttach(pasted);
          }
        }}
        sx={{ px: 1, fontSize: 15, lineHeight: 1.6, "& textarea": { py: 0.5 } }}
      />
      <Box sx={{ display: "flex", alignItems: "center", gap: 0.5, mt: 0.5 }}>
        <Tooltip title="Attach files (PDF, Word, Excel, CSV, text). They stay in this chat and are not added to the Drive.">
          <IconButton size="small" onClick={() => picker.current?.click()} sx={{ border: 1, borderColor: "divider" }}>
            <AddIcon fontSize="small" />
          </IconButton>
        </Tooltip>
        <input
          ref={picker} type="file" multiple hidden
          onChange={(e) => {
            if (e.target.files?.length) onAttach(Array.from(e.target.files));
            e.target.value = "";
          }}
        />
        <Box sx={{ flex: 1 }} />
        <ModelPill choice={choice} onChoose={onChoose} />
        <MicButton onBegin={onBegin} onTranscript={onTranscript} onListeningChange={setListening} stopSignal={micStop} />
        {extraActions}
        {answering ? (
          <Tooltip title="Stop">
            <IconButton onClick={onStop} aria-label="Stop" sx={(t) => ({ bgcolor: t.palette.text.primary, color: t.palette.background.default,
              "&:hover": { bgcolor: t.palette.text.secondary } })} size="small">
              <StopIcon fontSize="small" />
            </IconButton>
          </Tooltip>
        ) : (
          <Tooltip title={canSend ? "Send (Enter)" : ""}>
            <span>
              <IconButton
                onClick={send} disabled={!canSend} size="small" aria-label="Send"
                sx={(t) => ({ bgcolor: t.palette.text.primary, color: t.palette.background.default,
                  "&:hover": { bgcolor: t.palette.text.secondary },
                  "&.Mui-disabled": { bgcolor: t.palette.surface.hover, color: t.palette.text.disabled } })}
              >
                <SendIcon fontSize="small" />
              </IconButton>
            </span>
          </Tooltip>
        )}
      </Box>
    </Box>
  );
}

export function ComposerNote({ children }: { children: ReactNode }) {
  return (
    <Typography variant="caption" color="text.secondary" sx={{ display: "block", textAlign: "center", mt: 1 }}>
      {children}
    </Typography>
  );
}
