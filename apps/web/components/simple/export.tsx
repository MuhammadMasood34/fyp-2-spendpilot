"use client";

import { useState } from "react";
import { useOrganization } from "@/lib/organization";
import { useExport, type ExportName } from "@/lib/simple";
import { Dialog, useSay } from "./kit";

type Part = { name: ExportName; title: string; about: string; ownerOnly: boolean };

const PARTS: Part[] = [
  {
    name: "receipts",
    title: "Receipts and costs",
    about: "Every receipt, with the part each project paid.",
    ownerOnly: false,
  },
  {
    name: "bank",
    title: "Bank payments",
    about: "Every payment on your statements, and what it is.",
    ownerOnly: true,
  },
];

/** "Export my data": each part as a CSV file that opens in Excel or Google Sheets. */
export function ExportData() {
  const { role } = useOrganization();
  const download = useExport();
  const say = useSay();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState<ExportName | null>(null);
  const [failed, setFailed] = useState(false);

  const start = async (file: Part) => {
    setBusy(file.name);
    setFailed(false);
    try {
      await download(file.name);
      say(`${file.title} downloaded`);
    } catch {
      setFailed(true);
    } finally {
      setBusy(null);
    }
  };

  return (
    <>
      <button className="btn" onClick={() => setOpen(true)}>
        Export my data
      </button>
      {open ? (
        <Dialog title="Export my data" onClose={() => setOpen(false)}>
          <p className="g">CSV files, for Excel or Google Sheets. Exporting changes nothing here.</p>
          <div style={{ marginTop: 14 }}>
            {PARTS.filter((file) => role === "owner" || !file.ownerOnly).map((file) => (
              <div className="row" key={file.name}>
                <div className="t">
                  {file.title}
                  <small>{file.about}</small>
                </div>
                <button
                  className="btn"
                  aria-label={`Download ${file.title}`}
                  disabled={busy !== null}
                  onClick={() => void start(file)}
                >
                  {busy === file.name ? "Making it…" : "Download"}
                </button>
              </div>
            ))}
          </div>
          {failed ? (
            <p className="err" role="alert" style={{ marginTop: 12 }}>
              The file couldn’t be made. Try again.
            </p>
          ) : null}
          <div className="ft">
            <button className="btn" onClick={() => setOpen(false)}>
              Close
            </button>
          </div>
        </Dialog>
      ) : null}
    </>
  );
}
