"use client";

import { messageOf } from "@/lib/api/errors";
import { useMarkChecked, type FileCheck } from "@/lib/simple";
import { useSay } from "./kit";

/** The receipt check: "No problems found", or "Check this" with short reasons. Never blocks. */
export function CheckBox({ check, documentId }: { check: FileCheck | null | undefined; documentId: string }) {
  const mark = useMarkChecked();
  const say = useSay();
  if (!check) return null;
  if (check.state === "fine") {
    return (
      <p className="tag ok" style={{ display: "block", margin: "10px 0 4px" }}>
        ✓ No problems found
      </p>
    );
  }
  return (
    <div className="nt" role="note" style={{ borderLeft: "3px solid var(--accent)" }}>
      <b style={{ fontWeight: 500 }}>Check this</b>
      <ul style={{ margin: "6px 0 0 18px", listStyle: "disc" }}>
        {check.reasons.map((reason, index) => (
          <li key={index} style={{ marginTop: 3 }}>
            {reason.words}
          </li>
        ))}
      </ul>
      {check.checked_by ? (
        <p className="g" style={{ marginTop: 8, fontSize: 14 }}>
          {check.checked_by} checked it. You can still save it.
        </p>
      ) : (
        <>
          <p className="g" style={{ marginTop: 8, fontSize: 14 }}>
            You decide. Saving still works; look at the file, then say you checked it.
          </p>
          <button
            className="btn"
            disabled={mark.isPending}
            onClick={() => mark.mutate(documentId, { onSuccess: () => say("Saved in the history: you checked it") })}
          >
            I checked it
          </button>
        </>
      )}
      {mark.isError ? <p className="err">{messageOf(mark.error)}</p> : null}
    </div>
  );
}
