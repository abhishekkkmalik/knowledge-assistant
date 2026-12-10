import { useCallback, useEffect, useRef, useState } from "react";

/** Voice input is on unless VITE_ENABLE_VOICE=false at build time (it sends the audio to
 *  the browser's online speech service, so confidential setups can switch it off). */
export const VOICE_ENABLED = import.meta.env.VITE_ENABLE_VOICE !== "false";

const Recognition: SpeechRecognitionConstructor | undefined =
  typeof window === "undefined" ? undefined : window.SpeechRecognition ?? window.webkitSpeechRecognition;

export const VOICE_SUPPORTED = !!Recognition;

/** Stop listening after this long without new words. */
const SILENCE_MS = 6000;

const ERRORS: Record<string, string> = {
  "not-allowed": "Microphone access is blocked. Allow it in the browser's site settings (the icon left of the address).",
  "service-not-allowed": "This browser doesn't allow its speech service here. Type your question instead.",
  "audio-capture": "No microphone was found. Check that one is connected.",
  "no-speech": "I didn't hear anything. Click the microphone and try again.",
  network: "Voice input needs an internet connection: the browser's speech service is online.",
  "language-not-supported": "English speech recognition isn't available in this browser.",
};

interface Options {
  /** the whole transcript of this session so far: final words plus the words still being recognised */
  onTranscript: (text: string) => void;
}

/** Speech-to-text with the browser's Web Speech API (English). The caller decides where
 *  the text goes; nothing is sent anywhere by this app. */
export function useSpeechRecognition({ onTranscript }: Options) {
  const [listening, setListening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const rec = useRef<SpeechRecognition | null>(null);
  const silence = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const onText = useRef(onTranscript);
  onText.current = onTranscript;

  const stop = useCallback(() => {
    clearTimeout(silence.current);
    rec.current?.stop();
  }, []);

  const armSilenceTimer = useCallback(() => {
    clearTimeout(silence.current);
    silence.current = setTimeout(() => rec.current?.stop(), SILENCE_MS);
  }, []);

  const start = useCallback(() => {
    if (!Recognition || rec.current) return;
    setError(null);
    const r = new Recognition();
    r.lang = "en-US";
    r.continuous = true;
    r.interimResults = true;
    r.maxAlternatives = 1;
    r.onresult = (e) => {
      let text = "";
      for (let i = 0; i < e.results.length; i++) text += e.results[i][0].transcript;
      onText.current(text.replace(/\s+/g, " ").trim());
      armSilenceTimer();
    };
    r.onerror = (e) => {
      if (e.error !== "aborted") setError(ERRORS[e.error] ?? `Voice input stopped (${e.error}).`);
    };
    r.onend = () => {
      clearTimeout(silence.current);
      rec.current = null;
      setListening(false);
    };
    rec.current = r;
    try {
      r.start();
      setListening(true);
      armSilenceTimer();
    } catch {
      rec.current = null;
      setError("Voice input couldn't start. Try again.");
    }
  }, [armSilenceTimer]);

  // Esc stops listening
  useEffect(() => {
    if (!listening) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") stop();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [listening, stop]);

  // never leave the microphone on when the composer goes away
  useEffect(() => () => {
    clearTimeout(silence.current);
    rec.current?.abort();
  }, []);

  return { listening, error, clearError: () => setError(null), start, stop };
}
