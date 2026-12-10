import { Box, CircularProgress, IconButton, Tooltip, Typography } from "@mui/material";
import CloseIcon from "@mui/icons-material/Close";
import { formatBytes } from "../../format";

const KINDS: Record<string, { label: string; color: string }> = {
  pdf: { label: "PDF", color: "#e5484d" },
  xlsx: { label: "Excel", color: "#1f9d55" },
  xlsm: { label: "Excel", color: "#1f9d55" },
  xls: { label: "Excel", color: "#1f9d55" },
  csv: { label: "CSV", color: "#1f9d55" },
  tsv: { label: "TSV", color: "#1f9d55" },
  docx: { label: "Word", color: "#2b6cdf" },
  txt: { label: "Text", color: "#8b8d98" },
  md: { label: "Markdown", color: "#8b8d98" },
  png: { label: "Image", color: "#8e4ec6" },
  jpg: { label: "Image", color: "#8e4ec6" },
  jpeg: { label: "Image", color: "#8e4ec6" },
  gif: { label: "Image", color: "#8e4ec6" },
  webp: { label: "Image", color: "#8e4ec6" },
};

const BADGES: Record<string, string> = { Excel: "XLS", Markdown: "MD", Image: "IMG", Text: "TXT" };

export function kindOf(name: string, fileType?: string) {
  const ext = (fileType || name.split(".").pop() || "").toLowerCase();
  const kind = KINDS[ext] ?? { label: ext ? ext.toUpperCase() : "File", color: "#8b8d98" };
  /** the short text on the coloured badge */
  const badge = (BADGES[kind.label] ?? kind.label).slice(0, 4).toUpperCase();
  return { ...kind, badge };
}

export interface FileCardProps {
  name: string;
  fileType?: string;
  size?: number;
  /** uploading = being sent to the server; processing = being read */
  state?: "uploading" | "processing" | "ready" | "partial" | "failed";
  detail?: string | null;
  onRemove?: () => void;
  /** click to preview (the side panel) */
  onOpen?: () => void;
}

/** A file chip like the ones in ChatGPT/Claude: coloured type badge, name, type and size. */
export default function FileCard({ name, fileType, size, state = "ready", detail, onRemove, onOpen }: FileCardProps) {
  const kind = kindOf(name, fileType);
  const busy = state === "uploading" || state === "processing";
  const subtitle = busy
    ? state === "uploading" ? "Uploading…" : "Reading…"
    : state === "failed"
      ? "Couldn't be read"
      : [kind.label, size != null ? formatBytes(size) : null].filter(Boolean).join(" · ");
  const openable = !!onOpen && state !== "uploading";
  const card = (
    <Box
      {...(openable && {
        role: "button", tabIndex: 0, "aria-label": `Open ${name}`, onClick: onOpen,
        onKeyDown: (e: React.KeyboardEvent) => {
          if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); onOpen!(); }
        },
      })}
      sx={(t) => ({
        position: "relative", display: "flex", alignItems: "center", gap: 1.25, p: 1, pr: onRemove ? 4 : 1.5,
        width: 228, borderRadius: 2.5, border: `1px solid ${state === "failed" ? t.palette.error.main : t.palette.divider}`,
        bgcolor: t.palette.background.paper,
        "&:hover .rm": { opacity: 1 },
        ...(openable && {
          cursor: "pointer", transition: "background-color .15s, border-color .15s",
          "&:hover": { bgcolor: t.palette.surface.hover },
          "&:focus-visible": { outline: `2px solid ${t.palette.primary.main}`, outlineOffset: 1 },
        }),
      })}
    >
      <Box sx={{ width: 36, height: 36, borderRadius: 1.75, flexShrink: 0, display: "grid", placeItems: "center",
        bgcolor: kind.color, color: "#fff", fontSize: 10, fontWeight: 700, letterSpacing: 0.3 }}>
        {busy ? <CircularProgress size={16} sx={{ color: "#fff" }} /> : kind.badge}
      </Box>
      <Box sx={{ minWidth: 0 }}>
        <Typography noWrap sx={{ fontSize: 13, fontWeight: 550 }}>{name}</Typography>
        <Typography noWrap sx={{ fontSize: 12, color: state === "failed" ? "error.main" : "text.secondary" }}>{subtitle}</Typography>
      </Box>
      {onRemove && (
        <IconButton
          className="rm" size="small" aria-label={`Remove ${name}`}
          onClick={(e) => { e.stopPropagation(); onRemove(); }} onKeyDown={(e) => e.stopPropagation()}
          sx={(t) => ({ position: "absolute", top: 4, right: 4, p: 0.25, opacity: { xs: 1, md: 0.6 },
            bgcolor: t.palette.surface.hover })}
        >
          <CloseIcon sx={{ fontSize: 14 }} />
        </IconButton>
      )}
    </Box>
  );
  return detail ? <Tooltip title={<span style={{ whiteSpace: "pre-line" }}>{detail}</span>}>{card}</Tooltip> : card;
}
