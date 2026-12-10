import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  Alert,
  Box,
  Button,
  ButtonBase,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  IconButton,
  LinearProgress,
  ListItemIcon,
  Menu,
  MenuItem,
  Skeleton,
  Stack,
  TextField,
  Typography,
} from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import BackIcon from "@mui/icons-material/ArrowBack";
import DeleteIcon from "@mui/icons-material/DeleteOutlined";
import MoreIcon from "@mui/icons-material/MoreHoriz";
import UploadIcon from "@mui/icons-material/FileUploadOutlined";
import DatasetIcon from "@mui/icons-material/TableChartOutlined";
import {
  errorText,
  useCreateDatasetMutation,
  useDeleteDatasetMutation,
  useListDatasetsQuery,
  useListFilesQuery,
} from "../api/api";
import type { Dataset } from "../api/types";
import ConfirmDialog from "../components/ConfirmDialog";
import FileTable from "../components/FileTable";
import UploadDialog from "../components/UploadDialog";
import { formatDate } from "../format";

function NewDatasetDialog({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (d: Dataset) => void }) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [create, { isLoading, error, reset }] = useCreateDatasetMutation();
  const close = () => {
    setName("");
    setDescription("");
    reset();
    onClose();
  };
  const submit = async () => {
    try {
      const d = await create({ name: name.trim(), description: description.trim() || undefined }).unwrap();
      close();
      onCreated(d);
    } catch {
      /* shown below */
    }
  };
  return (
    <Dialog open={open} onClose={close} maxWidth="sm" fullWidth>
      <DialogTitle>New dataset</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ mt: 1 }}>
          <Typography variant="body2" color="text.secondary">
            A dataset groups every file of one report, for example one file per day. The assistant picks the right
            snapshot(s) for each question.
          </Typography>
          <TextField label="Name" value={name} onChange={(e) => setName(e.target.value)} autoFocus required />
          <TextField
            label="Description (helps the assistant)"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="e.g. Full month-to-date snapshot, one file per day"
            multiline
            minRows={2}
          />
          {error && <Alert severity="error">{errorText(error)}</Alert>}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={close}>Cancel</Button>
        <Button variant="contained" onClick={submit} disabled={!name.trim() || isLoading}>
          Create
        </Button>
      </DialogActions>
    </Dialog>
  );
}

const fileCount = (n: number) => `${n} file${n === 1 ? "" : "s"}`;

function DatasetCard({ dataset, onOpen }: { dataset: Dataset; onOpen: () => void }) {
  return (
    <ButtonBase
      onClick={onOpen}
      sx={(t) => ({ display: "block", textAlign: "left", p: 2, borderRadius: 3, border: `1px solid ${t.palette.divider}`,
        bgcolor: t.palette.background.paper, transition: "border-color .15s, background-color .15s",
        "&:hover": { borderColor: t.palette.mode === "light" ? "#c9c9ce" : "#4a4a4f", bgcolor: t.palette.surface.subtle } })}
    >
      <Box sx={(t) => ({ width: 36, height: 36, borderRadius: 2, display: "grid", placeItems: "center", mb: 1.5,
        bgcolor: t.palette.surface.bubble, color: "primary.main" })}>
        <DatasetIcon fontSize="small" />
      </Box>
      <Typography sx={{ fontWeight: 600, fontSize: 15 }} noWrap>{dataset.name}</Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mt: 0.25, minHeight: 40,
        display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical", overflow: "hidden" }}>
        {dataset.description || "No description"}
      </Typography>
      <Typography variant="caption" color="text.secondary" sx={{ display: "block", mt: 1.25 }}>
        {fileCount(dataset.file_count)} · latest {formatDate(dataset.latest_snapshot)}
      </Typography>
    </ButtonBase>
  );
}

function DatasetList({ datasets, loading, onNew }: { datasets?: Dataset[]; loading: boolean; onNew: () => void }) {
  const navigate = useNavigate();
  return (
    <>
      <Stack direction="row" sx={{ alignItems: "flex-end", mb: 3, gap: 2 }}>
        <Box sx={{ flex: 1 }}>
          <Typography sx={{ fontSize: 26, fontWeight: 600, letterSpacing: -0.3 }}>Drive</Typography>
          <Typography color="text.secondary">
            Reports the assistant can answer from in any chat. Each dataset holds one report's dated snapshots.
          </Typography>
        </Box>
        <Button variant="contained" startIcon={<AddIcon />} onClick={onNew}>New dataset</Button>
      </Stack>
      <Box sx={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(240px, 1fr))", gap: 1.5 }}>
        {loading && [0, 1, 2].map((i) => <Skeleton key={i} variant="rounded" height={150} sx={{ borderRadius: 3 }} />)}
        {datasets?.map((d) => <DatasetCard key={d.id} dataset={d} onOpen={() => navigate(`/drive/${d.id}`)} />)}
      </Box>
      {datasets?.length === 0 && (
        <Box sx={(t) => ({ textAlign: "center", py: 8, border: `1px dashed ${t.palette.divider}`, borderRadius: 3, color: "text.secondary" })}>
          No datasets yet. Create one, then upload your first Excel report.
        </Box>
      )}
    </>
  );
}

function DatasetDetail({ dataset }: { dataset: Dataset }) {
  const navigate = useNavigate();
  const [upload, setUpload] = useState<{ files?: File[] } | null>(null);
  const [menu, setMenu] = useState<HTMLElement | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [deleteDataset, { isLoading: deleting }] = useDeleteDatasetMutation();
  const [polling, setPolling] = useState(0);
  const { data: files, isLoading, error } = useListFilesQuery(dataset.id, { pollingInterval: polling });

  // Poll while any file is still being processed.
  const processing = files?.some((f) => f.status === "processing") ?? false;
  useEffect(() => setPolling(processing ? 2000 : 0), [processing]);

  return (
    <Box
      onDragOver={(e) => {
        if (e.dataTransfer.types.includes("Files")) {
          e.preventDefault();
          setDragging(true);
        }
      }}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false);
      }}
      onDrop={(e) => {
        if (!e.dataTransfer.files.length) return;
        e.preventDefault();
        setDragging(false);
        setUpload({ files: Array.from(e.dataTransfer.files) });
      }}
    >
      <Button startIcon={<BackIcon />} onClick={() => navigate("/drive")} sx={{ color: "text.secondary", ml: -1.5, mb: 1 }}>
        Drive
      </Button>
      <Stack direction="row" spacing={1} sx={{ alignItems: "flex-start", mb: 3 }}>
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Typography sx={{ fontSize: 26, fontWeight: 600, letterSpacing: -0.3 }}>{dataset.name}</Typography>
          <Typography color="text.secondary">{dataset.description || "No description"}</Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
            {fileCount(dataset.file_count)} · latest snapshot {formatDate(dataset.latest_snapshot)}
          </Typography>
        </Box>
        <Button variant="contained" startIcon={<UploadIcon />} onClick={() => setUpload({})}>Upload</Button>
        <IconButton aria-label="Dataset options" onClick={(e) => setMenu(e.currentTarget)}><MoreIcon /></IconButton>
      </Stack>

      <Box sx={(t) => ({ border: `1px solid ${t.palette.divider}`, borderRadius: 3, overflow: "hidden", bgcolor: "background.paper" })}>
        {isLoading && <LinearProgress />}
        {error && <Alert severity="error">{errorText(error)}</Alert>}
        {files && files.length > 0 && <FileTable datasetId={dataset.id} files={files} />}
        {files && files.length === 0 && (
          <Box sx={{ p: 5, textAlign: "center", color: "text.secondary" }}>
            No files yet. Upload the first snapshot to start asking questions.
          </Box>
        )}
      </Box>

      <ButtonBase
        onClick={() => setUpload({})}
        sx={(t) => ({ display: "flex", width: "100%", mt: 2, py: 3, borderRadius: 3, gap: 1, color: "text.secondary", fontSize: 14,
          border: `1.5px dashed ${dragging ? t.palette.primary.main : t.palette.divider}`,
          bgcolor: dragging ? t.palette.surface.hover : "transparent",
          "&:hover": { bgcolor: t.palette.surface.subtle } })}
      >
        <UploadIcon fontSize="small" />
        Drop Excel files here, or click to choose. The date in the file name becomes the snapshot date.
      </ButtonBase>

      <UploadDialog dataset={dataset} open={!!upload} initialFiles={upload?.files} onClose={() => setUpload(null)} />
      <Menu anchorEl={menu} open={!!menu} onClose={() => setMenu(null)}>
        <MenuItem sx={{ color: "error.main" }} onClick={() => { setMenu(null); setConfirmDelete(true); }}>
          <ListItemIcon sx={{ color: "inherit" }}><DeleteIcon fontSize="small" /></ListItemIcon>
          Delete dataset
        </MenuItem>
      </Menu>
      <ConfirmDialog
        open={confirmDelete}
        title="Delete dataset?"
        message={`"${dataset.name}" and all ${dataset.file_count} of its files will be deleted permanently.`}
        busy={deleting}
        onClose={() => setConfirmDelete(false)}
        onConfirm={async () => {
          await deleteDataset(dataset.id).unwrap().catch(() => undefined);
          setConfirmDelete(false);
          navigate("/drive");
        }}
      />
    </Box>
  );
}

export default function DrivePage() {
  const { datasetId } = useParams();
  const navigate = useNavigate();
  const [newOpen, setNewOpen] = useState(false);
  const { data: datasets, isLoading, error } = useListDatasetsQuery();
  const selected = datasetId ? datasets?.find((d) => String(d.id) === datasetId) : undefined;

  return (
    <Box sx={{ flex: 1, overflowY: "auto", px: { xs: 2, md: 5 }, py: 4 }}>
      <Box sx={{ maxWidth: 1100, mx: "auto" }}>
        {error && <Alert severity="error" sx={{ mb: 2 }}>{errorText(error)}</Alert>}
        {!datasetId && <DatasetList datasets={datasets} loading={isLoading} onNew={() => setNewOpen(true)} />}
        {datasetId && selected && <DatasetDetail key={selected.id} dataset={selected} />}
        {datasetId && datasets && !selected && (
          <Alert severity="info" action={<Button color="inherit" onClick={() => navigate("/drive")}>Back to Drive</Button>}>
            This dataset doesn't exist any more.
          </Alert>
        )}
      </Box>
      <NewDatasetDialog open={newOpen} onClose={() => setNewOpen(false)} onCreated={(d) => navigate(`/drive/${d.id}`)} />
    </Box>
  );
}
