import { useState } from "react";
import {
  Alert,
  Box,
  LinearProgress,
  Tab,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Tabs,
  Typography,
} from "@mui/material";
import { errorText, usePreviewFileQuery } from "../api/api";
import type { FileInfo } from "../api/types";
import { formatCell } from "../format";

const LIMIT = 200;

/** A file's sheets as the assistant sees them: a tab per sheet, header row detected, values typed. */
export default function SheetView({ file }: { file: FileInfo }) {
  const [sheet, setSheet] = useState<string | undefined>(file.sheets[0]?.sheet_name);
  const { data, isFetching, error } = usePreviewFileQuery({ fileId: file.id, sheet, limit: LIMIT });
  const info = file.sheets.find((s) => s.sheet_name === sheet);

  return (
    <Box sx={{ display: "flex", flexDirection: "column", minHeight: 0, flex: 1 }}>
      {file.sheets.length > 1 && (
        <Tabs value={sheet ?? false} onChange={(_, v) => setSheet(v)} variant="scrollable"
          sx={{ px: 1, minHeight: 40, borderBottom: 1, borderColor: "divider", "& .MuiTab-root": { minHeight: 40, textTransform: "none" } }}>
          {file.sheets.map((s) => (
            <Tab key={s.sheet_name} value={s.sheet_name} label={`${s.sheet_name} (${s.row_count})`} />
          ))}
        </Tabs>
      )}
      {isFetching && <LinearProgress />}
      {error && <Alert severity="error" sx={{ m: 2 }}>{errorText(error)}</Alert>}
      {info?.warnings.map((w) => (
        <Alert key={w} severity="warning" sx={{ m: 1 }}>{w}</Alert>
      ))}
      {data && (
        <>
          <TableContainer sx={{ flex: 1, minHeight: 0 }}>
            <Table size="small" stickyHeader>
              <TableHead>
                <TableRow>
                  {data.columns.map((c) => (
                    <TableCell key={c.key} sx={{ fontWeight: 600, whiteSpace: "nowrap", bgcolor: (t) => t.palette.surface.subtle }}>
                      {c.name}
                    </TableCell>
                  ))}
                </TableRow>
              </TableHead>
              <TableBody>
                {data.rows.map((row, i) => (
                  <TableRow key={i} hover>
                    {data.columns.map((c) => {
                      const v = row[c.key];
                      return (
                        <TableCell key={c.key} align={typeof v === "number" ? "right" : "left"} sx={{ whiteSpace: "nowrap" }}>
                          {formatCell(v, c)}
                        </TableCell>
                      );
                    })}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
          <Typography variant="caption" color="text.secondary" sx={{ px: 2, py: 1, borderTop: 1, borderColor: "divider" }}>
            {data.rows.length < data.row_count
              ? `Showing the first ${data.rows.length} of ${data.row_count} rows. Download the file to see them all.`
              : `${data.row_count} rows`}
          </Typography>
        </>
      )}
    </Box>
  );
}
