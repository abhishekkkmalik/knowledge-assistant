import "@fontsource-variable/inter";
import { StrictMode, useMemo } from "react";
import { createRoot } from "react-dom/client";
import { Provider } from "react-redux";
import { BrowserRouter } from "react-router-dom";
import { CssBaseline, ThemeProvider } from "@mui/material";
import { store, useAppSelector } from "./app/store";
import { createAppTheme } from "./theme";
import App from "./App";

function Themed({ children }: { children: React.ReactNode }) {
  const mode = useAppSelector((s) => s.ui.colorMode);
  const theme = useMemo(() => createAppTheme(mode), [mode]);
  return (
    <ThemeProvider theme={theme}>
      <CssBaseline />
      {children}
    </ThemeProvider>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Provider store={store}>
      <Themed>
        <BrowserRouter>
          <App />
        </BrowserRouter>
      </Themed>
    </Provider>
  </StrictMode>,
);
