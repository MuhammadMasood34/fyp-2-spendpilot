"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import type { components } from "@/lib/api/schema";
import { messageOf } from "@/lib/api/errors";
import { useAsk } from "@/lib/simple";
import { Head, ReceiptLine } from "./kit";

type AskOut = components["schemas"]["AskOut"];
type Turn = { question: string; answer: AskOut | null; error: string | null };

const QUESTIONS = [
  "Where did most money go?",
  "What can I bill Harbor?",
  "Which receipts are missing?",
  "What renews next?",
];

export function AskScreen() {
  const ask = useAsk();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [typed, setTyped] = useState("");
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [turns]);

  const send = (question: string) => {
    const text = question.trim();
    if (!text || ask.isPending) return;
    const index = turns.length;
    setTurns((all) => [...all, { question: text, answer: null, error: null }]);
    setTyped("");
    ask.mutate(text, {
      onSuccess: (answer) =>
        setTurns((all) => all.map((turn, at) => (at === index ? { ...turn, answer } : turn))),
      onError: (error) =>
        setTurns((all) => all.map((turn, at) => (at === index ? { ...turn, error: messageOf(error) } : turn))),
    });
  };

  return (
    <>
      <Head title="Ask" lead="Ask about your spending in normal words." />
      {turns.map((turn, index) => (
        <div key={index}>
          <div className="q">{turn.question}</div>
          <div className="an">
            {turn.answer ? (
              <>
                <p>{turn.answer.answer}</p>
                {turn.answer.receipts.length ? (
                  <div style={{ marginTop: 8 }}>
                    {turn.answer.receipts.map((row) => (
                      <ReceiptLine
                        key={row.document_id ?? row.charge_id}
                        row={row}
                        project={turn.answer?.project_id ?? undefined}
                      />
                    ))}
                  </div>
                ) : null}
              </>
            ) : turn.error ? (
              <p className="err">{turn.error}</p>
            ) : (
              <p className="g">
                <span className="spin" /> Looking at your receipts…
              </p>
            )}
          </div>
        </div>
      ))}
      <div className="ch" style={{ marginTop: 22 }}>
        {QUESTIONS.map((question) => (
          <button key={question} disabled={ask.isPending} onClick={() => send(question)}>
            {question}
          </button>
        ))}
      </div>
      <form
        className="ask"
        onSubmit={(event: FormEvent) => {
          event.preventDefault();
          send(typed);
        }}
      >
        <input
          type="text"
          value={typed}
          maxLength={300}
          onChange={(event) => setTyped(event.target.value)}
          placeholder="Type a question"
          aria-label="Question"
        />
        <button className="btn p" disabled={ask.isPending || !typed.trim()}>
          Ask
        </button>
      </form>
      <p className="g" style={{ marginTop: 10, fontSize: 14 }}>
        Answers use only your saved receipts and bank statement.
      </p>
      <div ref={end} />
    </>
  );
}
