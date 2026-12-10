import { alpha, createTheme, type Theme } from "@mui/material/styles";

export type ColorMode = "light" | "dark";

declare module "@mui/material/styles" {
  interface Palette {
    surface: { sidebar: string; bubble: string; composer: string; hover: string; subtle: string };
  }
  interface PaletteOptions {
    surface?: { sidebar: string; bubble: string; composer: string; hover: string; subtle: string };
  }
}

const FONT = '"Inter Variable", "Inter", "Segoe UI", system-ui, -apple-system, sans-serif';

const tokens = {
  light: {
    primary: "#2563eb",
    bg: "#ffffff",
    paper: "#ffffff",
    text: "#0f0f10",
    text2: "#5f6368",
    divider: "#e8e8ea",
    surface: { sidebar: "#f7f7f8", bubble: "#f1f1f3", composer: "#ffffff", hover: "#ececef", subtle: "#f7f7f8" },
  },
  dark: {
    primary: "#7aa2ff",
    bg: "#1e1e20",
    paper: "#262628",
    text: "#ececee",
    text2: "#a1a1a8",
    divider: "#343437",
    surface: { sidebar: "#161618", bubble: "#2e2e31", composer: "#2a2a2d", hover: "#2c2c2f", subtle: "#232325" },
  },
} as const;

export function createAppTheme(mode: ColorMode): Theme {
  const t = tokens[mode];
  return createTheme({
    palette: {
      mode,
      primary: { main: t.primary },
      background: { default: t.bg, paper: t.paper },
      text: { primary: t.text, secondary: t.text2 },
      divider: t.divider,
      surface: { ...t.surface },
    },
    shape: { borderRadius: 10 },
    typography: {
      fontFamily: FONT,
      fontSize: 14,
      button: { textTransform: "none", fontWeight: 600 },
      h4: { fontWeight: 650, letterSpacing: "-0.02em" },
      h5: { fontWeight: 650, letterSpacing: "-0.015em" },
      h6: { fontWeight: 600, letterSpacing: "-0.01em" },
    },
    components: {
      MuiCssBaseline: {
        styleOverrides: {
          body: { WebkitFontSmoothing: "antialiased" },
          "@keyframes kaPulse": { "0%, 100%": { opacity: 1 }, "50%": { opacity: 0.35 } },
          "@keyframes kaBlink": { "0%, 100%": { opacity: 1 }, "50%": { opacity: 0 } },
          "@keyframes kaShimmer": { "0%": { backgroundPosition: "100% 0" }, "100%": { backgroundPosition: "-100% 0" } },
          "*::-webkit-scrollbar": { width: 10, height: 10 },
          "*::-webkit-scrollbar-thumb": {
            backgroundColor: alpha(t.text2, 0.25),
            borderRadius: 8,
            border: `2px solid ${t.bg}`,
          },
          "*::-webkit-scrollbar-track": { background: "transparent" },
        },
      },
      MuiPaper: { defaultProps: { elevation: 0 }, styleOverrides: { root: { backgroundImage: "none" } } },
      MuiButton: {
        defaultProps: { disableElevation: true },
        styleOverrides: { root: { borderRadius: 10, paddingInline: 14 } },
      },
      MuiIconButton: { styleOverrides: { root: { borderRadius: 10 } } },
      MuiChip: { styleOverrides: { root: { borderRadius: 8, fontWeight: 500 } } },
      MuiTooltip: {
        defaultProps: { arrow: false, enterDelay: 400 },
        styleOverrides: { tooltip: { fontSize: 12, borderRadius: 8, padding: "6px 10px" } },
      },
      MuiDialog: {
        styleOverrides: { paper: { borderRadius: 16, border: `1px solid ${t.divider}` } },
      },
      MuiMenu: {
        styleOverrides: { paper: { borderRadius: 12, border: `1px solid ${t.divider}`, minWidth: 160 } },
      },
      MuiOutlinedInput: { styleOverrides: { root: { borderRadius: 10 } } },
      MuiTableCell: {
        styleOverrides: {
          root: { borderColor: t.divider },
          head: { fontWeight: 600, color: t.text2, fontSize: 12.5, textTransform: "uppercase", letterSpacing: "0.03em" },
        },
      },
    },
  });
}
