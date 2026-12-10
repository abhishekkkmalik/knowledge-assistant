import { Chip, CircularProgress, Tooltip } from "@mui/material";
import type { FileStatus } from "../api/types";

const COLORS = { ready: "success", partial: "warning", failed: "error", processing: "default" } as const;
const LABELS = { ready: "Ready", partial: "Partial", failed: "Failed", processing: "Processing" } as const;

export default function StatusChip({
  status,
  error,
  warnings = [],
}: {
  status: FileStatus;
  error?: string | null;
  warnings?: string[];
}) {
  const tip = [error, ...warnings].filter(Boolean).join("\n");
  const chip = (
    <Chip
      size="small"
      color={COLORS[status]}
      variant={status === "ready" ? "outlined" : "filled"}
      label={LABELS[status] + (status !== "failed" && warnings.length ? ` · ${warnings.length} warning${warnings.length > 1 ? "s" : ""}` : "")}
      icon={status === "processing" ? <CircularProgress size={12} sx={{ ml: 0.5 }} /> : undefined}
    />
  );
  return tip ? (
    <Tooltip title={<span style={{ whiteSpace: "pre-line" }}>{tip}</span>}>{chip}</Tooltip>
  ) : (
    chip
  );
}
