import { useEffect, useState } from "react";
import {
  ButtonBase,
  CircularProgress,
  Divider,
  ListItemIcon,
  ListItemText,
  ListSubheader,
  Menu,
  MenuItem,
  Tooltip,
  Typography,
} from "@mui/material";
import ExpandIcon from "@mui/icons-material/KeyboardArrowDown";
import CheckIcon from "@mui/icons-material/Check";
import { useGetModelsQuery, useWarmModelMutation } from "../../api/api";
import type { ModelChoice, ModelInfo } from "../../api/types";
import { settingLabel } from "../../features/models/choice";

function describe(m: ModelInfo, loaded: boolean, warming: boolean): string {
  if (!m.usable) return m.unusable_reason ?? "Can't be used here.";
  const size = m.parameter_size ? `${m.parameter_size} parameters` : null;
  const state = warming ? "Loading…" : loaded ? "Ready" : "Takes 15–25 s to load";
  return [size, state].filter(Boolean).join(" · ");
}

/** The model picker and the selected model's setting (reasoning effort or thinking).
 *  The list comes from Ollama, so a newly pulled model appears here by itself. Picking a
 *  model loads it into memory straight away (8 GB of VRAM holds one model at a time). */
export default function ModelPill({ choice, onChoose }: { choice: ModelChoice; onChoose: (c: ModelChoice) => void }) {
  const [warming, setWarming] = useState<string | null>(null);
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  // refresh when the menu opens, so a model pulled meanwhile shows up
  const { data, refetch } = useGetModelsQuery(undefined, { pollingInterval: warming ? 2000 : 0 });
  const [warm] = useWarmModelMutation();
  const info = data?.models.find((m) => m.name === choice.model);
  const setting = info?.setting;

  useEffect(() => {
    if (warming && data?.loaded.includes(warming)) setWarming(null);
  }, [data, warming]);

  async function pickModel(m: ModelInfo) {
    if (m.name === choice.model) return;
    const prev = choice.reasoning;
    const reasoning = m.setting ? (prev && m.setting.choices.includes(prev) ? prev : m.setting.default) : null;
    onChoose({ model: m.name, reasoning });
    if (data?.loaded.includes(m.name)) return;
    setWarming(m.name);
    try {
      const r = await warm(m.name).unwrap();
      if (r.loaded) setWarming(null);
    } catch {
      setWarming(null);
    }
  }

  const loading = warming === choice.model;
  const label = [choice.model || "Model", settingLabel(info, choice.reasoning)].filter(Boolean).join(" · ");
  return (
    <>
      <Tooltip title={loading ? `Loading ${choice.model} into memory (15–25 s)…` : "Model and settings (runs on this machine)"}>
        <ButtonBase
          aria-label="Model and settings"
          onClick={(e) => {
            setAnchor(e.currentTarget);
            refetch();
          }}
          sx={(t) => ({ gap: 0.5, px: 1.25, py: 0.6, borderRadius: 5, fontSize: 13, color: "text.secondary", maxWidth: 320,
            "&:hover": { bgcolor: t.palette.surface.hover } })}
        >
          {loading && <CircularProgress size={12} sx={{ mr: 0.5 }} />}
          <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
            {loading ? `Loading ${choice.model}…` : label}
          </span>
          <ExpandIcon sx={{ fontSize: 18 }} />
        </ButtonBase>
      </Tooltip>
      <Menu
        anchorEl={anchor} open={!!anchor} onClose={() => setAnchor(null)}
        anchorOrigin={{ vertical: "top", horizontal: "right" }} transformOrigin={{ vertical: "bottom", horizontal: "right" }}
        slotProps={{ paper: { sx: { width: 320, maxHeight: "70vh" } }, list: { dense: true, sx: { py: 0.5 } } }}
      >
        <ListSubheader sx={{ lineHeight: "32px", bgcolor: "transparent" }}>Model</ListSubheader>
        {!data?.models.length && (
          <MenuItem disabled><ListItemText primary="No models found" secondary="Is Ollama running?" /></MenuItem>
        )}
        {data?.models.map((m) => (
          <MenuItem key={m.name} onClick={() => pickModel(m)} disabled={!m.usable} selected={m.name === choice.model}>
            <ListItemText
              primary={m.name + (m.name === data.default ? " (default)" : "")}
              secondary={describe(m, data.loaded.includes(m.name), warming === m.name)}
              slotProps={{ secondary: { sx: { whiteSpace: "normal" } } }}
            />
            {m.name === choice.model && <CheckIcon fontSize="small" color="primary" sx={{ ml: 1 }} />}
          </MenuItem>
        ))}
        {setting && <Divider sx={{ my: 0.5 }} />}
        {setting && <ListSubheader sx={{ lineHeight: "32px", bgcolor: "transparent" }}>{setting.label}</ListSubheader>}
        {setting?.choices.map((v) => (
          <MenuItem key={v} selected={v === choice.reasoning} onClick={() => onChoose({ model: choice.model, reasoning: v })}>
            <ListItemText primary={settingLabel(info, v) + (v === setting.default ? " (default)" : "")} />
            {v === choice.reasoning && (
              <ListItemIcon sx={{ minWidth: 0 }}><CheckIcon fontSize="small" color="primary" /></ListItemIcon>
            )}
          </MenuItem>
        ))}
        {setting && (
          <Typography variant="caption" color="text.secondary" component="div" sx={{ px: 2, pt: 0.5, pb: 1 }}>
            {setting.help}
          </Typography>
        )}
        <Divider sx={{ my: 0.5 }} />
        <Typography variant="caption" color="text.secondary" component="div" sx={{ px: 2, py: 0.75 }}>
          This chat keeps its model and setting. Models come from Ollama on this machine, so one you pull shows up here.
        </Typography>
      </Menu>
    </>
  );
}
