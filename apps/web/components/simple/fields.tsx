"use client";

import { useState, type ReactNode } from "react";
import { messageOf } from "@/lib/api/errors";
import { CURRENCIES, moneyToInput, parseMoney, type Currency } from "@/lib/money";
import { currencyChoices } from "@/lib/review";
import { useFixReceipt, useFixVendor, type Money, type ReceiptView } from "@/lib/simple";
import { longDay, rs } from "./kit";

const ALL = Object.keys(CURRENCIES) as Currency[];

type Edit = Parameters<ReturnType<typeof useFixReceipt>["mutate"]>[0]["body"];

/**
 * What was read, each field open to change. A field the reading wasn't sure of is highlighted with
 * "It's right" and "Change"; pressing its value opens it at once. Every change is saved straight
 * away and checked again by the server, which keeps the model's own reading beside it.
 */
export function ReadFields({ view }: { view: ReceiptView }) {
  const fix = useFixReceipt();
  const vendor = useFixVendor();
  const busy = fix.isPending || vendor.isPending;
  const error = fix.error ?? vendor.error;
  const unsure = new Set(view.unsure ?? []);
  const currency = (view.total?.currency ?? "PKR") as Currency;
  const canEdit = Boolean(view.is_owner && view.receipt_id && view.version !== null && view.state === "check");

  const edit = (body: Omit<Edit, "version">, done: () => void) => {
    if (!view.receipt_id || view.version === null) return;
    fix.mutate({ receiptId: view.receipt_id, body: { ...body, version: view.version } }, { onSuccess: done });
  };
  const rename = (name: string, done: () => void) => {
    if (!view.receipt_id || view.version === null) return;
    vendor.mutate({ receiptId: view.receipt_id, version: view.version, name }, { onSuccess: done });
  };
  const converted = view.booked && view.total && view.booked.currency !== view.total.currency;

  return (
    <>
      <dl className="facts">
        <Field
          label="Paid to"
          shown={view.vendor ?? "Not read"}
          unsure={unsure.has("vendor")}
          canEdit={canEdit}
          busy={busy}
          confirm={view.vendor ? (done) => rename(view.vendor!, done) : undefined}
          editor={(done) => (
            <TextEditor label="Paid to" start={view.vendor ?? ""} busy={busy} save={(name) => rename(name, done)} cancel={done} />
          )}
        />
        <Field
          label="Date"
          shown={view.on ? longDay(view.on) : "Not read"}
          unsure={unsure.has("issued_on")}
          canEdit={canEdit}
          busy={busy}
          confirm={view.on ? (done) => edit({ issued_on: view.on }, done) : undefined}
          editor={(done) => (
            <DateEditor start={view.on ?? ""} busy={busy} save={(on) => edit({ issued_on: on }, done)} cancel={done} />
          )}
        />
        <Field
          label="Total"
          shown={
            <span className="n">
              {rs(converted ? view.booked : view.total) || "Not read"}
              {converted ? <span className="g"> ({rs(view.total)})</span> : null}
            </span>
          }
          unsure={unsure.has("total")}
          canEdit={canEdit}
          busy={busy}
          confirm={view.total ? (done) => edit({ total: view.total }, done) : undefined}
          editor={(done) => (
            <MoneyEditor
              label="Total"
              start={view.total ?? null}
              currency={currency}
              busy={busy}
              save={(total) => edit({ total }, done)}
              cancel={done}
            />
          )}
        />
        <Field
          label="Currency"
          shown={`${currency}, ${CURRENCIES[currency].name}`}
          unsure={unsure.has("currency")}
          canEdit={canEdit}
          busy={busy}
          confirm={(done) => edit({ currency }, done)}
          editor={(done) => (
            <CurrencyEditor start={currency} busy={busy} save={(code) => edit({ currency: code }, done)} cancel={done} />
          )}
        />
        <Field
          label="Tax"
          shown={<span className="n">{view.tax ? rs(view.tax) : "None"}</span>}
          unsure={unsure.has("tax")}
          canEdit={canEdit}
          busy={busy}
          confirm={(done) => edit({ tax: view.tax ?? { amount_minor: 0, currency } }, done)}
          editor={(done) => (
            <MoneyEditor
              label="Tax"
              start={view.tax ?? null}
              currency={currency}
              busy={busy}
              save={(tax) => edit({ tax }, done)}
              cancel={done}
            />
          )}
        />
        <Field
          label="Items"
          shown={
            view.lines.length ? (
              <span style={{ display: "grid", gap: 2 }}>
                {view.lines.map((line, index) => (
                  <span key={index}>
                    {line.text}
                    {line.amount ? <span className="n g"> {rs(line.amount)}</span> : null}
                  </span>
                ))}
              </span>
            ) : (
              "None read"
            )
          }
          unsure={false}
          canEdit={canEdit}
          busy={busy}
          editor={(done) => (
            <ItemsEditor
              start={view.lines}
              currency={currency}
              busy={busy}
              save={(lines) => edit({ lines }, done)}
              cancel={done}
            />
          )}
        />
        <div>
          <dt>Type</dt>
          <dd>{view.kind}</dd>
        </div>
      </dl>
      {error ? <p className="err" style={{ marginTop: 8 }}>{messageOf(error)}</p> : null}
    </>
  );
}

function Field({
  label,
  shown,
  unsure,
  canEdit,
  busy,
  confirm,
  editor,
}: {
  label: string;
  shown: ReactNode;
  unsure: boolean;
  canEdit: boolean;
  busy: boolean;
  confirm?: (done: () => void) => void;
  editor: (done: () => void) => ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const close = () => setOpen(false);
  const highlighted = canEdit && unsure;
  return (
    <div className={highlighted ? "f u" : "f"}>
      <dt>{label}</dt>
      {open ? (
        <dd>{editor(close)}</dd>
      ) : (
        <dd className="fv">
          {canEdit ? (
            <button className="fb" onClick={() => setOpen(true)} disabled={busy}>
              <b>{shown}</b>
            </button>
          ) : (
            <b>{shown}</b>
          )}
          {highlighted ? (
            <span className="fa">
              <span className="g" style={{ fontSize: 14 }}>
                We aren’t sure of this.
              </span>
              {confirm ? (
                <button className="btn" disabled={busy} onClick={() => confirm(close)}>
                  It’s right
                </button>
              ) : null}
              <button
                className="btn"
                disabled={busy}
                onClick={() => setOpen(true)}
                aria-label={`Change ${label.toLowerCase()}`}
              >
                Change
              </button>
            </span>
          ) : canEdit ? (
            <button className="lk" disabled={busy} onClick={() => setOpen(true)} aria-label={`Change ${label.toLowerCase()}`}>
              Change
            </button>
          ) : null}
        </dd>
      )}
    </div>
  );
}

function Buttons({ busy, cancel, ok = true }: { busy: boolean; cancel: () => void; ok?: boolean }) {
  return (
    <span style={{ display: "flex", gap: 8, marginTop: 8 }}>
      <button className="btn p" type="submit" disabled={busy || !ok}>
        Save
      </button>
      <button className="btn" type="button" onClick={cancel}>
        Cancel
      </button>
    </span>
  );
}

function TextEditor(props: { label: string; start: string; busy: boolean; save: (text: string) => void; cancel: () => void }) {
  const [text, setText] = useState(props.start);
  return (
    <form onSubmit={(event) => (event.preventDefault(), text.trim() && props.save(text.trim()))}>
      <input className="in" autoFocus aria-label={props.label} value={text} onChange={(event) => setText(event.target.value)} />
      <Buttons busy={props.busy} cancel={props.cancel} ok={Boolean(text.trim())} />
    </form>
  );
}

function DateEditor(props: { start: string; busy: boolean; save: (on: string) => void; cancel: () => void }) {
  const [on, setOn] = useState(props.start);
  return (
    <form onSubmit={(event) => (event.preventDefault(), on && props.save(on))}>
      <input className="in" type="date" autoFocus aria-label="Date" value={on} onChange={(event) => setOn(event.target.value)} />
      <Buttons busy={props.busy} cancel={props.cancel} ok={Boolean(on)} />
    </form>
  );
}

function MoneyEditor(props: {
  label: string;
  start: Money | null;
  currency: Currency;
  busy: boolean;
  save: (money: Money) => void;
  cancel: () => void;
}) {
  const [text, setText] = useState(moneyToInput(props.start as never));
  const money = parseMoney(text, props.currency, { receipt: true });
  return (
    <form onSubmit={(event) => (event.preventDefault(), money && props.save(money))}>
      <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
        <span className="g">{CURRENCIES[props.currency].symbol.trim()}</span>
        <input
          className="in n"
          autoFocus
          inputMode="decimal"
          aria-label={props.label}
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
      </span>
      {text.trim() && money === undefined ? (
        <p className="err" style={{ fontSize: 14, marginTop: 4 }}>
          Write the amount like 3850 or 3,850.50.
        </p>
      ) : null}
      <Buttons busy={props.busy} cancel={props.cancel} ok={Boolean(money)} />
    </form>
  );
}

function CurrencyEditor(props: { start: Currency; busy: boolean; save: (code: Currency) => void; cancel: () => void }) {
  const [code, setCode] = useState<Currency>(props.start);
  return (
    <form onSubmit={(event) => (event.preventDefault(), props.save(code))}>
      <select className="in" autoFocus aria-label="Currency" value={code} onChange={(event) => setCode(event.target.value as Currency)}>
        {currencyChoices(ALL).map((choice) => (
          <option key={choice} value={choice}>
            {choice}, {CURRENCIES[choice].name}
          </option>
        ))}
      </select>
      <Buttons busy={props.busy} cancel={props.cancel} />
    </form>
  );
}

type Line = { text: string; amount: string };

function ItemsEditor(props: {
  start: ReceiptView["lines"];
  currency: Currency;
  busy: boolean;
  save: (lines: { text: string; amount: Money | null }[]) => void;
  cancel: () => void;
}) {
  const [lines, setLines] = useState<Line[]>(
    props.start.length
      ? props.start.map((line) => ({ text: line.text, amount: moneyToInput((line.amount ?? null) as never) }))
      : [{ text: "", amount: "" }],
  );
  const read = lines.map((line) => ({ text: line.text.trim(), amount: parseMoney(line.amount, props.currency, { receipt: true }) }));
  const ok = read.every((line) => line.text && line.amount !== undefined);
  const set = (index: number, change: Partial<Line>) =>
    setLines(lines.map((line, at) => (at === index ? { ...line, ...change } : line)));
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        if (ok) props.save(read.map((line) => ({ text: line.text, amount: line.amount ?? null })));
      }}
    >
      {lines.map((line, index) => (
        <span key={index} style={{ display: "flex", gap: 6, marginBottom: 6 }}>
          <input
            className="in"
            style={{ flex: 1, minWidth: 0 }}
            aria-label={`Item ${index + 1}`}
            value={line.text}
            onChange={(event) => set(index, { text: event.target.value })}
          />
          <input
            className="in n"
            style={{ width: 110 }}
            inputMode="decimal"
            aria-label={`Item ${index + 1} amount`}
            value={line.amount}
            onChange={(event) => set(index, { amount: event.target.value })}
          />
          <button
            className="lk"
            type="button"
            aria-label={`Remove item ${index + 1}`}
            onClick={() => setLines(lines.filter((_, at) => at !== index))}
          >
            Remove
          </button>
        </span>
      ))}
      <button className="lk" type="button" onClick={() => setLines([...lines, { text: "", amount: "" }])}>
        Add an item
      </button>
      {!ok ? (
        <p className="g" style={{ fontSize: 14, marginTop: 4 }}>
          Each item needs a name, and an amount like 3850 or 3,850.50.
        </p>
      ) : null}
      <Buttons busy={props.busy} cancel={props.cancel} ok={ok} />
    </form>
  );
}
