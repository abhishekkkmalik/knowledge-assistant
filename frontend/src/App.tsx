import { Box } from "@mui/material";
import { Navigate, Route, Routes } from "react-router-dom";
import FilePanel from "./components/FilePanel";
import Sidebar from "./components/Sidebar";
import ChatPage from "./pages/ChatPage";
import DrivePage from "./pages/DrivePage";

export default function App() {
  return (
    <Box sx={{ height: "100vh", display: "flex", bgcolor: "background.default" }}>
      <Sidebar />
      <Box component="main" sx={{ flex: 1, minWidth: 0, display: "flex", flexDirection: "column" }}>
        <Routes>
          <Route path="/" element={<Navigate to="/chat" replace />} />
          <Route path="/chat/:conversationId?" element={<ChatPage />} />
          <Route path="/drive/:datasetId?" element={<DrivePage />} />
          <Route path="*" element={<Navigate to="/chat" replace />} />
        </Routes>
      </Box>
      <FilePanel />
    </Box>
  );
}
