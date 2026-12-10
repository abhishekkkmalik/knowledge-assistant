import { useState } from "react";
import {
  Alert,
  Box,
  Chip,
  IconButton,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Tooltip,
} from "@mui/material";
import DeleteIcon from "@mui/icons-material/DeleteOutlined";
import DownloadIcon from "@mui/icons-material/FileDownloadOutlined";
import PreviewIcon from "@mui/icons-material/VisibilityOutlined";
import { errorText, fileContentUrl, useDeleteFileMutation } from "../api/api";
import type { FileInfo } from "../api/types";
import { formatBytes, formatDate, formatDateTime } from "../format";
import { useAppDispatch } from "../app/store";
import { openFile } from "../features/ui/uiSlice";
import ConfirmDialog from "./ConfirmDialog";
import StatusChip from "./StatusChip";

export default function FileTable({ datasetId, files }: { datasetId: number; files: FileInfo[] }) {
  const dispatch = useAppDispatch();
  const open = (f: FileInfo) =>
    dispatch(openFile({ id: f.id, name: f.original_name, fileType: f.file_type, size: f.size_bytes }));
  const [toDelete, setToDelete] = useState<FileInfo | null>(null);
  const [deleteFile, { isLoading: deleting, error }] = useDeleteFileMutation();

  return (
    <>
      {error && <Alert severity="error" sx={{ mb: 1 }}>{errorText(error)}</Alert>}
      <TableContainer sx={{ overflowX: "auto" }}>
        <Table size="small">
          <TableHead>
            <TableRow>
              <TableCell>Snapshot date</TableCell>
              <TableCell>File</TableCell>
              <TableCell>Status</TableCell>
              <TableCell>Sheets (rows)</TableCell>
              <TableCell>Uploaded</TableCell>
              <TableCell align="right">Actions</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {files.map((f) => (
              <TableRow key={f.id} hover>
                <TableCell sx={{ whiteSpace: "nowrap", fontWeight: 600 }}>{formatDate(f.snapshot_date)}</TableCell>
                <TableCell>
                  <Box component="button" type="button" onClick={() => open(f)} title="Preview"
                    sx={{ all: "unset", fontWeight: 500, cursor: "pointer", wordBreak: "break-word", minWidth: 180, display: "inline-block",
                      "&:hover": { textDecoration: "underline" }, "&:focus-visible": { outline: 2, outlineColor: "primary.main" } }}>
                    {f.original_name}
                  </Box>
                  <Box sx={{ fontSize: 12, color: "text.secondary" }}>{formatBytes(f.size_bytes)}</Box>
                </TableCell>
                <TableCell>
                  <StatusChip status={f.status} error={f.error} warnings={f.warnings} />
                </TableCell>
                <TableCell>
                  <Stack direction="row" spacing={0.5} useFlexGap sx={{ flexWrap: "wrap" }}>
                    {f.sheets.map((s) => (
                      <Tooltip key={s.sheet_name} title={s.columns.map((c) => c.name).join(", ")}>
                        <Chip size="small" label={`${s.sheet_name} (${s.row_count})`} variant="outlined" />
                      </Tooltip>
                    ))}
                  </Stack>
                </TableCell>
                <TableCell sx={{ whiteSpace: "nowrap" }}>{formatDateTime(f.uploaded_at)}</TableCell>
                <TableCell align="right" sx={{ whiteSpace: "nowrap" }}>
                  <Tooltip title="Preview">
                    <IconButton size="small" aria-label={`Preview ${f.original_name}`} onClick={() => open(f)}>
                      <PreviewIcon fontSize="small" />
                    </IconButton>
                  </Tooltip>
                  <Tooltip title="Download">
                    <IconButton size="small" aria-label={`Download ${f.original_name}`} component="a"
                      href={fileContentUrl(f.id, true)} download={f.original_name}>
                      <DownloadIcon fontSize="small" />
                    </IconButton>
                  </Tooltip>
                  <Tooltip title="Delete this snapshot">
                    <IconButton size="small" onClick={() => setToDelete(f)}>
                      <DeleteIcon fontSize="small" />
                    </IconButton>
                  </Tooltip>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </TableContainer>

      <ConfirmDialog
        open={!!toDelete}
        title="Delete snapshot?"
        message={`"${toDelete?.original_name}" and all its parsed data will be removed. The assistant will no longer use it.`}
        busy={deleting}
        onClose={() => setToDelete(null)}
        onConfirm={async () => {
          if (toDelete) await deleteFile({ fileId: toDelete.id, datasetId }).unwrap().catch(() => undefined);
          setToDelete(null);
        }}
      />
    </>
  );
}
