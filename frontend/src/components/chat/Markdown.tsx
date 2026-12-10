import { Box } from "@mui/material";
import { alpha, type Theme } from "@mui/material/styles";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

const mono = "ui-monospace, 'Cascadia Code', Consolas, monospace";

const sx = (t: Theme) => ({
  fontSize: 15,
  lineHeight: 1.7,
  overflowWrap: "anywhere" as const,
  "& > :first-of-type": { mt: 0 },
  "& > :last-child": { mb: 0 },
  "& p": { my: 1.25 },
  "& ul, & ol": { my: 1.25, pl: 3 },
  "& li": { my: 0.4 },
  "& h1, & h2, & h3, & h4": { lineHeight: 1.35, mt: 2.5, mb: 1, fontWeight: 650 },
  "& h1": { fontSize: 22 },
  "& h2": { fontSize: 19 },
  "& h3": { fontSize: 17 },
  "& h4": { fontSize: 15 },
  "& a": { color: t.palette.primary.main },
  "& strong": { fontWeight: 650 },
  "& blockquote": { m: 0, my: 1.5, pl: 2, borderLeft: `3px solid ${t.palette.divider}`, color: t.palette.text.secondary },
  "& hr": { border: 0, borderTop: `1px solid ${t.palette.divider}`, my: 2 },
  "& code": { fontFamily: mono, fontSize: 13, bgcolor: t.palette.surface.bubble, px: 0.6, py: 0.15, borderRadius: 1 },
  "& pre": { bgcolor: t.palette.surface.subtle, border: `1px solid ${t.palette.divider}`, p: 1.5, borderRadius: 2, overflowX: "auto", my: 1.5 },
  "& pre code": { bgcolor: "transparent", p: 0, fontSize: 13 },
  "& table": {
    display: "block", overflowX: "auto", maxWidth: "100%", width: "max-content",
    borderCollapse: "separate", borderSpacing: 0, fontSize: 14, my: 1.5,
    border: `1px solid ${t.palette.divider}`, borderRadius: 2,
  },
  "& th, & td": { px: 1.5, py: 0.9, textAlign: "left", borderBottom: `1px solid ${t.palette.divider}`, whiteSpace: "nowrap" },
  "& tr:last-child td": { borderBottom: 0 },
  "& th": { fontWeight: 600, bgcolor: t.palette.surface.subtle },
  "& tbody tr:hover td": { bgcolor: alpha(t.palette.primary.main, 0.04) },
});

/** Answer text: GitHub-flavoured markdown with tables and code blocks styled for both themes. */
export default function Markdown({ text, cursor }: { text: string; cursor?: boolean }) {
  return (
    <Box
      sx={[
        sx,
        cursor
          ? (t: Theme) => ({
              "& > :last-child::after": {
                content: '""', display: "inline-block", width: 8, height: 16, ml: 0.5, verticalAlign: "-2px",
                borderRadius: 0.5, bgcolor: t.palette.text.primary, animation: "kaBlink 1s step-end infinite",
              },
            })
          : {},
      ]}
    >
      <ReactMarkdown remarkPlugins={[remarkGfm]}>{text}</ReactMarkdown>
    </Box>
  );
}
