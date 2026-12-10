import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { Alert, Box, Button, Drawer, IconButton, LinearProgress, Tooltip, Typography, useMediaQuery } from "@mui/material";
import type { Theme } from "@mui/material/styles";
import CloseIcon from "@mui/icons-material/Close";
import DownloadIcon from "@mui/icons-material/FileDownloadOutlined";
import OpenInNewIcon from "@mui/icons-material/OpenInNew";
import { errorText, fileContentUrl, useGetFileQuery, useGetFileTextQuery } from "../api/api";
import type { FileInfo } from "../api/types";
import { useAppDispatch, useAppSelector } from "../app/store";
import { closeFile, type OpenFile } from "../features/ui/uiSlice";
import { formatBytes } from "../format";
import Markdown from "./chat/Markdown";
import { kindOf } from "./chat/FileCard";
import SheetView from "./SheetView";

const IMAGES = new Set(["png", "jpg", "jpeg", "gif", "webp"]);
/** Types the browser can show in a tab of its own (the server sends the rest as downloads). */
const VIEWABLE = new Set(["pdf", "txt", "md", "csv", "tsv", ...IMAGES]);
/** Extracted text that keeps headings and tables as markdown. */
const MARKDOWN = new Set(["md", "docx"]);

const extOf = (f: OpenFile) => (f.fileType || f.name.split(".").pop() || "").toLowerCase();

function TextView({ fileId, markdown }: { fileId: number; markdown: boolean }) {
  const { data, isFetching, error } = useGetFileTextQuery(fileId);
  if (isFetching && !data) return <LinearProgress />;
  if (error) return <Message text={errorText(error)} />;
  if (!data) return null;
  return (
    <Box sx={{ flex: 1, minHeight: 0, overflow: "auto", px: 3, py: 2.5 }}>
      {data.truncated && (
        <Alert severity="info" sx={{ mb: 2 }}>
          This file is long, so only the first part is shown here. Download it to read it all.
        </Alert>
      )}
      {markdown ? (
        <Markdown text={data.text} />
      ) : (
        <Box component="pre" sx={{ m: 0, whiteSpace: "pre-wrap", overflowWrap: "anywhere", fontSize: 13.5, lineHeight: 1.65,
          fontFamily: "ui-monospace, 'Cascadia Code', Consolas, monospace" }}>
          {data.text}
        </Box>
      )}
    </Box>
  );
}

function Message({ text, severity = "info" }: { text: string; severity?: "info" | "error" | "warning" }) {
  return <Alert severity={severity} sx={{ m: 2 }}>{text}</Alert>;
}

function Body({ open, info }: { open: OpenFile; info: FileInfo }) {
  const ext = extOf(open);
  if (info.status === "processing") return <Message text="This file is still being read. It will show here in a moment." />;
  if (ext === "pdf")
    return <Box component="iframe" title={open.name} src={fileContentUrl(open.id)} sx={{ flex: 1, border: 0, width: "100%", bgcolor: "#525659" }} />;
  if (IMAGES.has(ext))
    return (
      <Box sx={{ flex: 1, minHeight: 0, overflow: "auto", display: "grid", placeItems: "center", p: 2, bgcolor: (t) => t.palette.surface.subtle }}>
        <Box component="img" src={fileContentUrl(open.id)} alt={open.name} sx={{ maxWidth: "100%", maxHeight: "100%", objectFit: "contain" }} />
      </Box>
    );
  if (info.sheets.length) return <SheetView file={info} />;
  if (info.status === "failed")
    return <Message severity="warning" text={`${info.error || "This file couldn't be read."} You can still download the original.`} />;
  return <TextView fileId={open.id} markdown={MARKDOWN.has(ext)} />;
}

/** The side panel that previews a Drive or chat file, with Download. */
function PanelContent({ file, onClose }: { file: OpenFile; onClose: () => void }) {
  // poll while the file is still being read
  const [poll, setPoll] = useState(0);
  const { data: info, error, isLoading } = useGetFileQuery(file.id, { pollingInterval: poll });
  const processing = info?.status === "processing";
  useEffect(() => setPoll(processing ? 1500 : 0), [processing]);

  const kind = kindOf(file.name, file.fileType);
  const ext = extOf(file);
  const size = info?.size_bytes ?? file.size;
  return (
    <Box sx={{ height: "100%", display: "flex", flexDirection: "column", minWidth: 0, bgcolor: "background.default" }}
      role="complementary" aria-label={`Preview of ${file.name}`}>
      <Box sx={{ display: "flex", alignItems: "center", gap: 1.25, px: 2, py: 1.25, borderBottom: 1, borderColor: "divider" }}>
        <Box sx={{ width: 34, height: 34, borderRadius: 1.75, flexShrink: 0, display: "grid", placeItems: "center",
          bgcolor: kind.color, color: "#fff", fontSize: 10, fontWeight: 700, letterSpacing: 0.3 }}>
          {kind.badge}
        </Box>
        <Box sx={{ minWidth: 0, flex: 1 }}>
          <Tooltip title={file.name} placement="bottom-start">
            <Typography noWrap sx={{ fontSize: 14, fontWeight: 600 }}>{file.name}</Typography>
          </Tooltip>
          <Typography noWrap sx={{ fontSize: 12, color: "text.secondary" }}>
            {[kind.label, size != null ? formatBytes(size) : null].filter(Boolean).join(" · ")}
          </Typography>
        </Box>
        {VIEWABLE.has(ext) && !error && (
          <Tooltip title="Open in a new tab">
            <IconButton size="small" component="a" href={fileContentUrl(file.id)} target="_blank" rel="noopener" aria-label="Open in a new tab">
              <OpenInNewIcon fontSize="small" />
            </IconButton>
          </Tooltip>
        )}
        <Button size="small" variant="outlined" startIcon={<DownloadIcon />} disabled={!!error}
          component="a" href={fileContentUrl(file.id, true)} download={file.name}
          sx={{ borderRadius: 5, textTransform: "none", flexShrink: 0 }}>
          Download
        </Button>
        <Tooltip title="Close (Esc)">
          <IconButton size="small" onClick={onClose} aria-label="Close preview"><CloseIcon fontSize="small" /></IconButton>
        </Tooltip>
      </Box>
      {isLoading && <LinearProgress />}
      {error && <Message severity="error" text={errorText(error)} />}
      {info && <Body open={file} info={info} />}
    </Box>
  );
}

export default function FilePanel() {
  const file = useAppSelector((s) => s.ui.openFile);
  const dispatch = useAppDispatch();
  const wide = useMediaQuery((t: Theme) => t.breakpoints.up("md"));
  const close = () => dispatch(closeFile());

  // A file belongs to the page it was opened from: close it when the page changes.
  const { pathname } = useLocation();
  const first = useRef(pathname);
  useEffect(() => {
    if (pathname !== first.current) dispatch(closeFile());
    first.current = pathname;
  }, [pathname, dispatch]);

  useEffect(() => {
    if (!file) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && !e.defaultPrevented && dispatch(closeFile());
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [file, dispatch]);

  if (!file) return null;
  const content = <PanelContent key={file.id} file={file} onClose={close} />;
  if (!wide)
    return (
      <Drawer anchor="right" open onClose={close} sx={{ "& .MuiDrawer-paper": { width: "100vw", maxWidth: "100vw" } }}>
        {content}
      </Drawer>
    );
  return (
    <Box sx={{ width: "min(720px, 48vw)", minWidth: 400, flexShrink: 0, borderLeft: 1, borderColor: "divider", height: "100vh" }}>
      {content}
    </Box>
  );
}
