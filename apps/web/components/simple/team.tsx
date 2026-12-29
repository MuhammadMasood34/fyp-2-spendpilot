"use client";

import { useState } from "react";
import { InviteDialog } from "@/components/team/invite-dialog";
import { useTeam } from "@/lib/simple";
import { day, Failed, Head, Loading, useSay } from "./kit";

/** A cell that a spreadsheet can never run as a formula. */
const cell = (text: string) => {
  const safe = /^[=+\-@\t\r]/.test(text) ? `'${text}` : text;
  return `"${safe.replace(/"/g, '""')}"`;
};

export function TeamScreen() {
  const team = useTeam();
  const [inviting, setInviting] = useState(false);
  const say = useSay();

  const download = () => {
    if (!team.data) return;
    const rows = [
      ["Person", "What they did", "When"],
      ...team.data.history.map((item) => [item.who, item.what, item.when.slice(0, 16).replace("T", " ")]),
    ];
    const blob = new Blob([rows.map((row) => row.map(cell).join(",")).join("\r\n")], { type: "text/csv" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = "History.csv";
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    say("History downloaded");
  };

  if (team.isPending)
    return (
      <>
        <Head title="Team" />
        <Loading />
      </>
    );
  if (team.isError)
    return (
      <>
        <Head title="Team" />
        <Failed error={team.error} retry={() => team.refetch()} />
      </>
    );
  return (
    <>
      <Head
        title="Team"
        lead="Who can do what, and what they did."
        action={
          <span style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button className="btn" onClick={download}>
              Download history
            </button>
            <button className="btn p" onClick={() => setInviting(true)}>
              Invite someone
            </button>
          </span>
        }
      />
      <table>
        <thead>
          <tr>
            <th>Person</th>
            <th>Role</th>
            <th>Can do</th>
          </tr>
        </thead>
        <tbody>
          {team.data.people.map((person) => (
            <tr key={person.email}>
              <td>
                <b className="who-name">{person.name}</b>
                <small className="g">{person.email}</small>
              </td>
              <td>{person.role}</td>
              <td>{person.can_do}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <section>
        <h2>History</h2>
        {team.data.history.length === 0 ? (
          <p className="g">Nothing yet.</p>
        ) : (
          <ol className="tl">
            {team.data.history.map((item, index) => (
              <li key={index}>
                <span>
                  <b>{item.who}</b> {item.what}
                </span>
                <span className="g n">{day(item.when.slice(0, 10))}</span>
              </li>
            ))}
          </ol>
        )}
      </section>
      <InviteDialog open={inviting} onClose={() => setInviting(false)} />
    </>
  );
}
