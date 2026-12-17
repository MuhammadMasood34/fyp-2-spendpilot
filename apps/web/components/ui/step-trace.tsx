import { Spinner } from "./icons";

type Step = { step: string; message: string };

/** What happened, one past-tense line at a time. Every line comes from a real job event. */
export function StepTrace({ steps, working }: { steps: Step[]; working: string | null }) {
  return (
    <ol aria-live="polite" aria-label="What happened">
      {steps.map(({ step, message }) => {
        const [first, ...rest] = message.split(" ");
        return (
          <li key={step} className="animate-fade py-0.5 text-small wrap-anywhere text-ink-2">
            <span className="text-ink">{first}</span> {rest.join(" ")}
          </li>
        );
      })}
      {working && (
        <li className="flex items-center gap-1.5 py-0.5 text-small text-ink-2">
          <Spinner /> {working}
        </li>
      )}
    </ol>
  );
}
