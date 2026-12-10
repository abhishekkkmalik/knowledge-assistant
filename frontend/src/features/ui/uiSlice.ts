import { createSlice, type PayloadAction } from "@reduxjs/toolkit";
import type { ColorMode } from "../../theme";

const MODE_KEY = "ka.colorMode";
const MODEL_KEY = "ka.model";
const SIDEBAR_KEY = "ka.sidebarOpen";
const REASONING_KEY = "ka.reasoning";

function savedReasoning(): Record<string, string> {
  try {
    const v = JSON.parse(localStorage.getItem(REASONING_KEY) ?? "{}");
    return v && typeof v === "object" ? v : {};
  } catch {
    return {};
  }
}

function initialMode(): ColorMode {
  const saved = localStorage.getItem(MODE_KEY);
  if (saved === "light" || saved === "dark") return saved;
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

/** The file shown in the side panel (what's known before its details load). */
export interface OpenFile {
  id: number;
  name: string;
  fileType?: string;
  size?: number;
}

interface UiState {
  colorMode: ColorMode;
  /** for new chats; "" = the server's default model */
  model: string;
  /** for new chats: the setting last picked per model */
  reasoningByModel: Record<string, string>;
  sidebarOpen: boolean;
  openFile: OpenFile | null;
}

const initialState: UiState = {
  colorMode: initialMode(),
  model: localStorage.getItem(MODEL_KEY) ?? "",
  reasoningByModel: savedReasoning(),
  sidebarOpen: localStorage.getItem(SIDEBAR_KEY) !== "false",
  openFile: null,
};

const uiSlice = createSlice({
  name: "ui",
  initialState,
  reducers: {
    toggleColorMode(state) {
      state.colorMode = state.colorMode === "light" ? "dark" : "light";
      localStorage.setItem(MODE_KEY, state.colorMode);
    },
    setModel(state, action: PayloadAction<string>) {
      state.model = action.payload;
      localStorage.setItem(MODEL_KEY, action.payload);
    },
    setReasoning(state, action: PayloadAction<{ model: string; reasoning: string }>) {
      state.reasoningByModel[action.payload.model] = action.payload.reasoning;
      localStorage.setItem(REASONING_KEY, JSON.stringify(state.reasoningByModel));
    },
    toggleSidebar(state) {
      state.sidebarOpen = !state.sidebarOpen;
      localStorage.setItem(SIDEBAR_KEY, String(state.sidebarOpen));
    },
    openFile(state, action: PayloadAction<OpenFile>) {
      state.openFile = action.payload;
    },
    closeFile(state) {
      state.openFile = null;
    },
  },
});

export const { toggleColorMode, setModel, setReasoning, toggleSidebar, openFile, closeFile } = uiSlice.actions;
export default uiSlice.reducer;
