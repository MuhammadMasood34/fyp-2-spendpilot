"use client";

import { messageOf } from "@/lib/api/errors";
import { useMarkChecked, type FileCheck } from "@/lib/simple";
import { Icon, useSay } from "./kit";

/** The receipt check: "No problems found", or "Needs review" with short reasons. Never blocks,
 * and never calls a receipt fake: the check can be wrong, so it gives reasons and a person decides. */
export function CheckBox({ check, documentId }: { check: FileCheck | null | undefined; documentId: string }) {
  const mark = useMarkChecked();
  const say = useSay();
  if (!check) return null;
  if (check.state === "fine") {
    return (
      <p className="okline">
        <Icon name="check" size={16} />
        No problems found
      </p>
    );
  }
  return (
    <div className="nt warn" role="note">
      <b className="nt-title">
        <Icon name="alert" size={16} />
        Needs review
      </b>
      <ul className="reasons">
        {check.reasons.map((reason, index) => (
          <li key={index}>{reason.words}</li>
        ))}
      </ul>
      {check.checked_by ? (
        <p className="okline" style={{ marginTop: 10 }}>
          <Icon name="check" size={16} />
          {check.checked_by} checked it. You can still save it.
        </p>
      ) : (
        <>
          <p className="g" style={{ marginTop: 8 }}>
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
