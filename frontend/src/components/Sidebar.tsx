import { useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import {
  Box,
  ButtonBase,
  IconButton,
  ListItemIcon,
  Menu,
  MenuItem,
  Skeleton,
  Tooltip,
  Typography,
} from "@mui/material";
import { alpha } from "@mui/material/styles";
import NewChatIcon from "@mui/icons-material/EditNoteOutlined";
import ChatIcon from "@mui/icons-material/ChatOutlined";
import DriveIcon from "@mui/icons-material/FolderOutlined";
import MoreIcon from "@mui/icons-material/MoreHoriz";
import DeleteIcon from "@mui/icons-material/DeleteOutlined";
import DarkIcon from "@mui/icons-material/DarkModeOutlined";
import LightIcon from "@mui/icons-material/LightModeOutlined";
import CollapseIcon from "@mui/icons-material/ViewSidebarOutlined";
import {
  useDeleteConversationMutation,
  useGetHealthQuery,
  useListConversationsQuery,
} from "../api/api";
import type { Conversation } from "../api/types";
import { useAppDispatch, useAppSelector } from "../app/store";
import { toggleColorMode, toggleSidebar } from "../features/ui/uiSlice";
import ConfirmDialog from "./ConfirmDialog";

const WIDTH = 264;

function groupOf(iso: string): string {
  const d = new Date(iso);
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const days = Math.floor((today.getTime() - new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()) / 86_400_000);
  if (days <= 0) return "Today";
  if (days === 1) return "Yesterday";
  if (days < 7) return "Previous 7 days";
  if (days < 30) return "Previous 30 days";
  return "Older";
}

function grouped(list: Conversation[]): [string, Conversation[]][] {
  const out = new Map<string, Conversation[]>();
  for (const c of list) {
    const g = groupOf(c.updated_at);
    if (!out.has(g)) out.set(g, []);
    out.get(g)!.push(c);
  }
  return [...out.entries()];
}

function NavRow({ icon, label, active, onClick }: { icon: React.ReactNode; label: string; active?: boolean; onClick: () => void }) {
  return (
    <ButtonBase
      onClick={onClick}
      sx={(t) => ({
        width: "100%", justifyContent: "flex-start", gap: 1.25, px: 1.25, py: 0.9, borderRadius: 2,
        fontSize: 14, fontWeight: 500, color: "text.primary",
        bgcolor: active ? t.palette.surface.hover : "transparent",
        "&:hover": { bgcolor: t.palette.surface.hover },
        "& svg": { fontSize: 20, color: "text.secondary" },
      })}
    >
      {icon}
      {label}
    </ButtonBase>
  );
}

function ModelStatus() {
  const { data, isError } = useGetHealthQuery(undefined, { pollingInterval: 30_000 });
  const ok = data?.status === "ok";
  const color = isError ? "error.main" : ok ? "success.main" : "warning.main";
  const label = isError ? "Server offline" : ok ? "Running locally" : data ? "Needs attention" : "Checking…";
  const problems = data
    ? Object.values(data.checks).filter((c) => !c.ok).map((c) => c.error ?? "Something isn't ready yet.")
    : [];
  const tip = isError
    ? "Can't reach the server. Check that it's running."
    : ok
      ? "The database and the local model are ready. Your typed questions, files and answers stay on this machine."
      : problems.join(" · ") || "Checking…";
  return (
    <Tooltip title={tip} placement="top">
      <Box sx={{ display: "flex", alignItems: "center", gap: 1, minWidth: 0, px: 1 }}>
        <Box sx={{ width: 8, height: 8, borderRadius: "50%", bgcolor: color, flexShrink: 0 }} />
        <Typography variant="caption" color="text.secondary" noWrap>{label}</Typography>
      </Box>
    </Tooltip>
  );
}

export default function Sidebar() {
  const dispatch = useAppDispatch();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const open = useAppSelector((s) => s.ui.sidebarOpen);
  const mode = useAppSelector((s) => s.ui.colorMode);
  const pending = useAppSelector((s) => s.chat.pending);
  const { data: chats, isLoading } = useListConversationsQuery();
  const [deleteConversation, { isLoading: deleting }] = useDeleteConversationMutation();
  const [menu, setMenu] = useState<{ el: HTMLElement; id: string } | null>(null);
  const [toDelete, setToDelete] = useState<string | null>(null);

  const activeId = pathname.startsWith("/chat/") ? pathname.slice(6) : undefined;
  const onDrive = pathname.startsWith("/drive");
  const themeIcon = mode === "dark" ? <LightIcon /> : <DarkIcon />;
  const themeLabel = mode === "dark" ? "Light mode" : "Dark mode";

  if (!open) {
    return (
      <Box sx={(t) => ({ width: 60, flexShrink: 0, bgcolor: t.palette.surface.sidebar, borderRight: 1, borderColor: "divider",
        display: "flex", flexDirection: "column", alignItems: "center", py: 1.5, gap: 0.5 })}>
        <Tooltip title="Open sidebar" placement="right"><IconButton onClick={() => dispatch(toggleSidebar())}><CollapseIcon /></IconButton></Tooltip>
        <Tooltip title="New chat" placement="right"><IconButton onClick={() => navigate("/chat")}><NewChatIcon /></IconButton></Tooltip>
        <Tooltip title="Drive" placement="right"><IconButton onClick={() => navigate("/drive")} color={onDrive ? "primary" : "default"}><DriveIcon /></IconButton></Tooltip>
        <Box sx={{ flex: 1 }} />
        <Tooltip title={themeLabel} placement="right"><IconButton onClick={() => dispatch(toggleColorMode())}>{themeIcon}</IconButton></Tooltip>
      </Box>
    );
  }

  return (
    <Box
      component="nav"
      sx={(t) => ({ width: WIDTH, flexShrink: 0, bgcolor: t.palette.surface.sidebar, borderRight: 1, borderColor: "divider",
        display: "flex", flexDirection: "column", minHeight: 0 })}
    >
      <Box sx={{ display: "flex", alignItems: "center", px: 1.5, pt: 1.5, pb: 1 }}>
        <Box sx={(t) => ({ width: 28, height: 28, borderRadius: 1.5, mr: 1.25, display: "grid", placeItems: "center",
          background: `linear-gradient(135deg, ${t.palette.primary.main}, ${alpha(t.palette.primary.main, 0.6)})`,
          color: t.palette.primary.contrastText, fontWeight: 700, fontSize: 14 })}>K</Box>
        <Typography sx={{ fontWeight: 650, fontSize: 15, flex: 1 }} noWrap>Knowledge Assistant</Typography>
        <Tooltip title="Close sidebar"><IconButton size="small" onClick={() => dispatch(toggleSidebar())}><CollapseIcon fontSize="small" /></IconButton></Tooltip>
      </Box>

      <Box sx={{ px: 1, display: "flex", flexDirection: "column", gap: 0.25 }}>
        <NavRow icon={<NewChatIcon />} label="New chat" active={pathname === "/chat"} onClick={() => navigate("/chat")} />
        <NavRow icon={<DriveIcon />} label="Drive" active={onDrive} onClick={() => navigate("/drive")} />
      </Box>

      <Box sx={{ flex: 1, overflowY: "auto", px: 1, pt: 2, pb: 1 }}>
        {isLoading && [0, 1, 2, 3].map((i) => <Skeleton key={i} height={32} sx={{ mx: 1 }} />)}
        {chats?.length === 0 && (
          <Typography variant="body2" color="text.secondary" sx={{ px: 1.25 }}>
            <ChatIcon sx={{ fontSize: 16, verticalAlign: "-3px", mr: 0.75 }} />No chats yet
          </Typography>
        )}
        {chats && grouped(chats).map(([group, list]) => (
          <Box key={group} sx={{ mb: 1.5 }}>
            <Typography variant="caption" sx={{ px: 1.25, color: "text.secondary", fontWeight: 600, display: "block", mb: 0.25 }}>
              {group}
            </Typography>
            {list.map((c) => {
              const active = c.id === activeId;
              const busy = pending[c.id]?.phase === "streaming" || pending[c.id]?.phase === "saving";
              return (
                <Box
                  key={c.id}
                  sx={(t) => ({
                    position: "relative", borderRadius: 2,
                    bgcolor: active ? t.palette.surface.hover : "transparent",
                    "&:hover": { bgcolor: t.palette.surface.hover },
                    "&:hover .more, & .more.open": { opacity: 1 },
                  })}
                >
                  <ButtonBase
                    onClick={() => navigate(`/chat/${c.id}`)}
                    sx={{ width: "100%", justifyContent: "flex-start", px: 1.25, py: 0.85, pr: 4.5, borderRadius: 2, fontSize: 14, textAlign: "left" }}
                  >
                    <Typography component="span" noWrap sx={{ fontSize: 14, flex: 1 }}>{c.title || "New chat"}</Typography>
                    {busy && (
                      <Tooltip title="Answering…">
                        <Box sx={{ width: 7, height: 7, borderRadius: "50%", bgcolor: "primary.main", ml: 1, flexShrink: 0,
                          animation: "kaPulse 1.2s ease-in-out infinite" }} />
                      </Tooltip>
                    )}
                  </ButtonBase>
                  <IconButton
                    size="small"
                    className={`more${menu?.id === c.id ? " open" : ""}`}
                    aria-label="Chat options"
                    onClick={(e) => setMenu({ el: e.currentTarget, id: c.id })}
                    sx={{ position: "absolute", right: 4, top: "50%", transform: "translateY(-50%)", opacity: 0, transition: "opacity .15s" }}
                  >
                    <MoreIcon fontSize="small" />
                  </IconButton>
                </Box>
              );
            })}
          </Box>
        ))}
      </Box>

      <Box sx={{ borderTop: 1, borderColor: "divider", px: 1, py: 1, display: "flex", alignItems: "center", gap: 1 }}>
        <Box sx={{ flex: 1, minWidth: 0 }}><ModelStatus /></Box>
        <Tooltip title={themeLabel}><IconButton size="small" onClick={() => dispatch(toggleColorMode())}>{themeIcon}</IconButton></Tooltip>
      </Box>

      <Menu anchorEl={menu?.el} open={!!menu} onClose={() => setMenu(null)}>
        <MenuItem
          sx={{ color: "error.main" }}
          onClick={() => { setToDelete(menu!.id); setMenu(null); }}
        >
          <ListItemIcon sx={{ color: "inherit" }}><DeleteIcon fontSize="small" /></ListItemIcon>
          Delete
        </MenuItem>
      </Menu>
      <ConfirmDialog
        open={!!toDelete}
        title="Delete chat?"
        message="The conversation and the files attached to it will be deleted. This can't be undone."
        busy={deleting}
        onClose={() => setToDelete(null)}
        onConfirm={async () => {
          const id = toDelete;
          setToDelete(null);
          if (!id) return;
          await deleteConversation(id).unwrap().catch(() => undefined);
          if (id === activeId) navigate("/chat");
        }}
      />
    </Box>
  );
}
