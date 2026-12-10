import { useEffect, useState } from "react";
import { Box, Button, Dialog, DialogActions, DialogContent, DialogContentText, DialogTitle, IconButton, Snackbar, Alert, Tooltip } from "@mui/material";
import MicIcon from "@mui/icons-material/MicNoneOutlined";
import StopIcon from "@mui/icons-material/Stop";
import { useSpeechRecognition, VOICE_ENABLED, VOICE_SUPPORTED } from "./useSpeechRecognition";

const NOTICE_KEY = "ka.voiceNoticeSeen";

interface Props {
  /** called when listening starts: where the spoken words go (text before / after the cursor) */
  onBegin: () => void;
  /** the transcript so far; the caller puts it into the input box */
  onTranscript: (text: string) => void;
  onListeningChange?: (listening: boolean) => void;
  /** change this number to switch the microphone off (e.g. when the message is sent) */
  stopSignal?: number;
}

/** Microphone button for the composer. Spoken words appear in the input box to review and
 *  edit; nothing is sent until the user presses Send. Hidden when the browser has no speech
 *  recognition (Firefox) or VITE_ENABLE_VOICE=false. */
export default function MicButton({ onBegin, onTranscript, onListeningChange, stopSignal }: Props) {
  const [notice, setNotice] = useState(false);
  const voice = useSpeechRecognition({ onTranscript });
  useEffect(() => onListeningChange?.(voice.listening), [voice.listening, onListeningChange]);
  const { stop } = voice;
  useEffect(() => {
    if (stopSignal) stop();
  }, [stopSignal, stop]);

  if (!VOICE_ENABLED || !VOICE_SUPPORTED) return null;

  const begin = () => {
    onBegin();
    voice.start();
  };
  const click = () => {
    if (voice.listening) {
      voice.stop();
      return;
    }
    if (localStorage.getItem(NOTICE_KEY) !== "true") setNotice(true);
    else begin();
  };

  return (
    <>
      <Tooltip title={voice.listening ? "Stop listening (Esc)" : "Speak your question (English)"}>
        <IconButton
          size="small"
          aria-label={voice.listening ? "Stop listening" : "Voice input"}
          onClick={click}
          sx={(t) => ({
            position: "relative",
            ...(voice.listening && {
              bgcolor: t.palette.error.main, color: "#fff", "&:hover": { bgcolor: t.palette.error.dark },
            }),
          })}
        >
          {voice.listening && (
            <Box sx={(t) => ({ position: "absolute", inset: -4, borderRadius: "50%", border: `2px solid ${t.palette.error.main}`,
              animation: "kaPulse 1.2s ease-in-out infinite", pointerEvents: "none" })} />
          )}
          {voice.listening ? <StopIcon fontSize="small" /> : <MicIcon fontSize="small" />}
        </IconButton>
      </Tooltip>

      <Dialog open={notice} onClose={() => setNotice(false)} maxWidth="xs" fullWidth>
        <DialogTitle>Voice input</DialogTitle>
        <DialogContent>
          <DialogContentText>
            Voice input uses your browser's online speech service (Microsoft for Edge, Google for Chrome), so what you
            say is sent to it to be turned into text. Typed text, files and answers stay on this machine.
          </DialogContentText>
          <DialogContentText sx={{ mt: 1.5 }}>
            The words appear in the input box so you can check them before sending.
          </DialogContentText>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setNotice(false)}>Cancel</Button>
          <Button
            variant="contained"
            onClick={() => {
              localStorage.setItem(NOTICE_KEY, "true");
              setNotice(false);
              begin();
            }}
          >
            Use voice input
          </Button>
        </DialogActions>
      </Dialog>

      <Snackbar open={!!voice.error} autoHideDuration={6000} onClose={voice.clearError}
        anchorOrigin={{ vertical: "bottom", horizontal: "center" }}>
        <Alert severity="warning" onClose={voice.clearError} variant="filled">{voice.error}</Alert>
      </Snackbar>
    </>
  );
}
