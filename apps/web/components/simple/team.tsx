"use client";

import { useState } from "react";
import { InviteDialog } from "@/components/team/invite-dialog";
import { useAddDepartment, useDepartments, usePlaceMember, useSetDepartmentHead } from "@/lib/approvals";
import { messageOf } from "@/lib/api/errors";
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
      <DepartmentList />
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

/** Departments, and who is in each. Requests can be sent to a whole department. */
function DepartmentList() {
  const departments = useDepartments();
  const add = useAddDepartment();
  const place = usePlaceMember();
  const head = useSetDepartmentHead();
  const say = useSay();
  const [name, setName] = useState("");
  if (departments.isPending)
    return (
      <section>
        <h2>Departments</h2>
        <Loading />
      </section>
    );
  if (departments.isError)
    return (
      <section>
        <h2>Departments</h2>
        <Failed error={departments.error} retry={() => departments.refetch()} />
      </section>
    );
  const { departments: units, people, can_change: canChange, can_set_heads: canSetHeads } = departments.data;
  return (
    <section>
      <h2>Departments</h2>
      <p className="g" style={{ marginBottom: 8 }}>
        {canSetHeads
          ? "Send to a whole department or choose its head by name in Approvals."
          : "Send to a whole department or choose a teammate by name in Approvals."}
      </p>
      {canChange ? (
        <form
          style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 8 }}
          onSubmit={(event) => {
            event.preventDefault();
            const typed = name.trim();
            if (!typed) return;
            add.mutate(typed, {
              onSuccess: () => {
                setName("");
                say(`Added ${typed}`);
              },
            });
          }}
        >
          <input
            type="text"
            aria-label="New department name"
            placeholder="New department, for example Logistics"
            maxLength={60}
            value={name}
            onChange={(event) => setName(event.target.value)}
            style={{ flex: "1 1 240px", width: "auto" }}
          />
          <button className="btn" disabled={add.isPending || !name.trim()}>
            Add department
          </button>
          {add.isError ? <p className="err" style={{ width: "100%" }}>{messageOf(add.error)}</p> : null}
        </form>
      ) : null}
      {units.length === 0 ? <p className="g">No departments yet.</p> : null}
      {people.map((person) => (
        <div className="row wr" key={person.user_id}>
          <div className="t">{person.name}</div>
          {canChange && units.length ? (
            <select
              aria-label={`Department of ${person.name}`}
              value={person.department_id ?? ""}
              disabled={place.isPending}
              onChange={(event) =>
                place.mutate(
                  { userId: person.user_id, departmentId: event.target.value || null },
                  { onSuccess: () => say(`${person.name} moved`) },
                )
              }
              style={{ width: "auto", minWidth: 180 }}
            >
              <option value="">No department</option>
              {units.map((unit) => (
                <option key={unit.id} value={unit.id}>
                  {unit.name}
                </option>
              ))}
            </select>
          ) : (
            <span className="g">{person.department ?? "No department"}</span>
          )}
        </div>
      ))}
      {place.isError ? <p className="err">{messageOf(place.error)}</p> : null}
      {canSetHeads && units.length ? <h3 style={{ marginTop: 18 }}>Department heads</h3> : null}
      {canSetHeads ? units.map((unit) => {
        const members = people.filter((person) => person.department_id === unit.id);
        return (
          <label className="row wr" key={unit.id}>
            <span className="t">Head of {unit.name}</span>
            <select
              value={unit.head_user_id ?? ""}
              disabled={head.isPending || place.isPending || members.length === 0}
              onChange={(event) => head.mutate(
                { departmentId: unit.id, userId: event.target.value || null },
                { onSuccess: () => say(`Updated the head of ${unit.name}`) },
              )}
              style={{ width: "auto", minWidth: 180 }}
            >
              <option value="">No head assigned</option>
              {members.map((person) => (
                <option key={person.user_id} value={person.user_id}>{person.name}</option>
              ))}
            </select>
          </label>
        );
      }) : null}
      {head.isError ? <p className="err">{messageOf(head.error)}</p> : null}
    </section>
  );
}
