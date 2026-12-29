"use client";

import { useSeenRise, useSubscriptions } from "@/lib/simple";
import { day, Failed, Head, Icon, Loading, plural, rs, useSay } from "./kit";

export function SubscriptionsScreen() {
  const subs = useSubscriptions();
  const seen = useSeenRise();
  const say = useSay();
  if (subs.isPending)
    return (
      <>
        <Head title="Subscriptions" />
        <Loading />
      </>
    );
  if (subs.isError)
    return (
      <>
        <Head title="Subscriptions" />
        <Failed error={subs.error} retry={() => subs.refetch()} />
      </>
    );
  const { items, monthly } = subs.data;
  const rises = items.filter((item) => item.rose && !item.seen);
  const ordered = [...items].sort((a, b) => a.next_on.localeCompare(b.next_on));
  return (
    <>
      <Head
        title="Subscriptions"
        lead={items.length ? `${plural(items.length, "service")}, ${rs(monthly)} every month.` : "Services you pay for every month."}
      />
      {rises.map((item) => (
        <div className="nt warn" key={item.key}>
          <b className="nt-title">
            <Icon name="alert" size={16} />
            {item.name} raised its price
          </b>
          It went up from <span className="n">{rs(item.previous)}</span> to <span className="n">{rs(item.amount)}</span> a month.
          <div>
            <button
              className="btn"
              disabled={seen.isPending}
              onClick={() => seen.mutate(item.key, { onSuccess: () => say("Noted") })}
            >
              OK, I know
            </button>
          </div>
        </div>
      ))}
      {ordered.length === 0 ? (
        <p className="g">
          None found yet. When the same service is paid two months in a row on your bank statement, it shows here.
        </p>
      ) : (
        ordered.map((item) => (
          <div className="row" key={item.key}>
            <div className="t">
              {item.name}
              <small>{item.kind}</small>
            </div>
            <span className="g n">Renews {day(item.next_on)}</span>
            <div className="a n">{rs(item.amount)}</div>
          </div>
        ))
      )}
      <p className="g" style={{ marginTop: 14 }}>
        Found automatically from payments that repeat every month.
      </p>
    </>
  );
}
