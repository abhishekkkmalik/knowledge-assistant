import { useEffect, useRef, useState } from "react";
import {
  Alert,
  Box,
  Button,
  Checkbox,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
  LinearProgress,
  List,
  ListItem,
  ListItemText,
  Stack,
  TextField,
  Typography,
} from "@mui/material";
import UploadIcon from "@mui/icons-material/CloudUploadOutlined";
import { errorText, useUploadFilesMutation } from "../api/api";
import type { Dataset, UploadResult } from "../api/types";
import { formatBytes, formatDate } from "../format";

const RESULT_SEVERITY = { processing: "success", skipped_duplicate: "info", rejected: "error" } as const;
const RESULT_LABEL = { processing: "Uploaded, processing", skipped_duplicate: "Skipped (duplicate)", rejected: "Rejected" } as const;

export default function UploadDialog({
  dataset,
  open,
  onClose,
  initialFiles,
}: {
  dataset: Dataset;
  open: boolean;
  onClose: () => void;
  /** files dropped on the dataset page: start with these selected */
  initialFiles?: File[];
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [snapshotDate, setSnapshotDate] = useState("");
  const [allowDuplicate, setAllowDuplicate] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [results, setResults] = useState<UploadResult[] | null>(null);
  const [upload, { isLoading, error, reset }] = useUploadFilesMutation();

  useEffect(() => {
    if (open && initialFiles?.length) {
      setResults(null);
      setFiles(initialFiles);
    }
  }, [open, initialFiles]);

  const close = () => {
    setFiles([]);
    setSnapshotDate("");
    setAllowDuplicate(false);
    setResults(null);
    reset();
    onClose();
  };

  const addFiles = (list: FileList | null) => {
    if (!list) return;
    setResults(null);
    setFiles((prev) => [...prev, ...Array.from(list).filter((f) => !prev.some((p) => p.name === f.name))]);
  };

  const submit = async () => {
    try {
      const res = await upload({
        datasetId: dataset.id,
        files,
        snapshotDate: snapshotDate || undefined,
        allowDuplicate,
      }).unwrap();
      setResults(res);
      setFiles([]);
    } catch {
      /* shown via `error` */
    }
  };

  return (
    <Dialog open={open} onClose={close} maxWidth="sm" fullWidth>
      <DialogTitle>Upload to “{dataset.name}”</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ mt: 1 }}>
          <Box
            onClick={() => inputRef.current?.click()}
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragging(false);
              addFiles(e.dataTransfer.files);
            }}
            sx={{
              border: "2px dashed",
              borderColor: dragging ? "primary.main" : "divider",
              bgcolor: dragging ? "action.hover" : "transparent",
              borderRadius: 2,
              p: 3,
              textAlign: "center",
              cursor: "pointer",
            }}
          >
            <UploadIcon color="primary" sx={{ fontSize: 40 }} />
            <Typography>Drop Excel files here, or click to choose</Typography>
            <Typography variant="body2" color="text.secondary">
              .xlsx / .xlsm, up to 25 MB each. Each file becomes one dated snapshot.
            </Typography>
            <input
              ref={inputRef}
              type="file"
              multiple
              accept=".xlsx,.xlsm"
              hidden
              onChange={(e) => {
                addFiles(e.target.files);
                e.target.value = "";
              }}
            />
          </Box>

          {files.length > 0 && (
            <List dense disablePadding>
              {files.map((f) => (
                <ListItem
                  key={f.name}
                  secondaryAction={
                    <Button size="small" onClick={() => setFiles(files.filter((x) => x !== f))}>
                      Remove
                    </Button>
                  }
                >
                  <ListItemText primary={f.name} secondary={formatBytes(f.size)} />
                </ListItem>
              ))}
            </List>
          )}

          <TextField
            type="date"
            label="Snapshot date (optional)"
            value={snapshotDate}
            onChange={(e) => setSnapshotDate(e.target.value)}
            helperText="Leave empty to use the date in each file name, otherwise today. If set, it applies to all files."
            slotProps={{ inputLabel: { shrink: true } }}
            size="small"
          />
          <FormControlLabel
            control={<Checkbox checked={allowDuplicate} onChange={(e) => setAllowDuplicate(e.target.checked)} />}
            label="Store even if the identical file already exists for that date"
          />

          {isLoading && <LinearProgress />}
          {error && <Alert severity="error">{errorText(error)}</Alert>}
          {results?.map((r) => (
            <Alert key={r.original_name} severity={RESULT_SEVERITY[r.status]}>
              <strong>{r.original_name}</strong> — {RESULT_LABEL[r.status]}
              {r.snapshot_date && ` · snapshot ${formatDate(r.snapshot_date)}`}
              {r.message && ` · ${r.message}`}
            </Alert>
          ))}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={close}>{results ? "Done" : "Cancel"}</Button>
        <Button variant="contained" onClick={submit} disabled={!files.length || isLoading}>
          Upload {files.length > 0 ? files.length : ""}
        </Button>
      </DialogActions>
    </Dialog>
  );
}
