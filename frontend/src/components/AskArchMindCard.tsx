"use client";

import { useState } from "react";
import { ArrowUpIcon, SparkleIcon } from "./StudioIcons";

interface AskArchMindCardProps {
  placeholder: string;
  busy?: boolean;
  reply?: string | null;
  onSubmit: (prompt: string) => Promise<void> | void;
}

export function AskArchMindCard({
  placeholder,
  busy = false,
  reply,
  onSubmit,
}: AskArchMindCardProps) {
  const [text, setText] = useState("");

  const submit = async () => {
    const trimmed = text.trim();
    if (!trimmed || busy) return;
    setText("");
    await onSubmit(trimmed);
  };

  return (
    <div className="ask-card">
      <div className="ask-card-title">
        <SparkleIcon size={17} />
        <span>Ask ArchMind</span>
      </div>
      <div className="ask-input-row">
        <textarea
          aria-label="Ask ArchMind"
          placeholder={placeholder}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              void submit();
            }
          }}
        />
        <button
          type="button"
          className="ask-send-btn"
          aria-label="Send prompt"
          disabled={busy || !text.trim()}
          onClick={() => void submit()}
        >
          <ArrowUpIcon size={16} />
        </button>
      </div>
      {reply && <div className="ask-reply">{reply}</div>}
    </div>
  );
}
