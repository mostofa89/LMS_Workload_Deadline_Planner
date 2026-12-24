"use client";

// Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)

import { useEffect, useRef, useState } from "react";
import { ArrowLeft, Info, Phone, Send, Video } from "lucide-react";
import { format, isToday, isYesterday } from "date-fns";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import type { ChatMessage, Conversation } from "./message-types";

// ============================================================
// Message thread — bubbles (sent = brand right, received =
// muted left), day separators and an always-on composer.
// ============================================================

export function MessageThread({
  conversation, messages, onSend, onBack,
}: {
  conversation: Conversation;
  messages: ChatMessage[];
  onSend: (text: string) => void;
  onBack?: () => void;
}) {
  const [draft, setDraft] = useState("");
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages.length]);

  const submit = () => {
    if (!draft.trim()) return;
    onSend(draft.trim());
    setDraft("");
  };

  return (
    <div className="flex h-full flex-col">
      {/* Header */}
      <div className="flex items-center gap-3 border-b border-border/60 px-4 py-3">
        {onBack && (
          <Button variant="ghost" size="icon" className="h-8 w-8 md:hidden" onClick={onBack} aria-label="Back to conversations">
            <ArrowLeft className="h-4 w-4" />
          </Button>
        )}
        <span className="relative">
          <Avatar className="h-9 w-9 border border-border/60">
            <AvatarFallback className="text-[11px] font-bold text-white" style={{ backgroundColor: conversation.color }}>
              {conversation.initials}
            </AvatarFallback>
          </Avatar>
          {conversation.online && (
            <span className="absolute -bottom-0.5 -right-0.5 h-2.5 w-2.5 rounded-full border-2 border-white bg-success" />
          )}
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-xs font-semibold text-foreground">{conversation.withName}</p>
          <p className="text-[10px] text-muted-foreground">
            {conversation.online ? "Online now" : "Offline"} · {conversation.role}
          </p>
        </div>
        <div className="flex items-center gap-0.5">
          <Button variant="ghost" size="icon" className="h-8 w-8 text-muted-foreground hover:text-brand" aria-label="Call" onClick={() => undefined}>
            <Phone className="h-4 w-4" />
          </Button>
          <Button variant="ghost" size="icon" className="h-8 w-8 text-muted-foreground hover:text-brand" aria-label="Video call" onClick={() => undefined}>
            <Video className="h-4 w-4" />
          </Button>
          <Button variant="ghost" size="icon" className="h-8 w-8 text-muted-foreground hover:text-brand" aria-label="Conversation details" onClick={() => undefined}>
            <Info className="h-4 w-4" />
          </Button>
        </div>
      </div>

      {/* Messages */}
      <div className="flex-1 space-y-1 overflow-y-auto bg-muted/50/60 p-4 scroll-slim">
        {messages.length === 0 ? (
          <p className="py-10 text-center text-xs text-muted-foreground">No messages yet — say hello.</p>
        ) : (
          messages.map((m, i) => {
            const prev = messages[i - 1];
            const showDay = !prev || !isSameDay(new Date(prev.at), new Date(m.at));
            return (
              <div key={i}>
                {showDay && (
                  <div className="flex justify-center py-2">
                    <span className="rounded-full bg-muted px-2.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                      {isToday(new Date(m.at)) ? "Today" : isYesterday(new Date(m.at)) ? "Yesterday" : format(new Date(m.at), "EEEE, d MMMM")}
                    </span>
                  </div>
                )}
                <div className={cn("flex", m.sent ? "justify-end" : "justify-start")}>
                  <div
                    className={cn(
                      "max-w-[78%] rounded-2xl px-3 py-2 text-xs leading-relaxed shadow-sm",
                      m.sent ? "rounded-br-sm bg-brand text-white" : "rounded-bl-sm border border-border/60 bg-card text-foreground/80",
                    )}
                  >
                    {m.text}
                    <span className={cn("mt-0.5 block text-right text-[9px]", m.sent ? "text-white/70" : "text-muted-foreground")}>
                      {format(new Date(m.at), "HH:mm")}
                    </span>
                  </div>
                </div>
              </div>
            );
          })
        )}
        <div ref={bottomRef} />
      </div>

      {/* Composer */}
      <div className="flex items-center gap-2 border-t border-border/60 p-3">
        <Input
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); } }}
          placeholder={`Message ${conversation.withName.split(" ")[0]}…`}
          className="h-9 bg-card text-xs"
          aria-label="Message input"
        />
        <Button
          size="icon"
          className="h-9 w-9 shrink-0 bg-brand text-white hover:bg-brand/90"
          onClick={submit}
          aria-label="Send message"
        >
          <Send className="h-4 w-4" />
        </Button>
      </div>
    </div>
  );
}

function isSameDay(a: Date, b: Date) {
  return format(a, "yyyy-MM-dd") === format(b, "yyyy-MM-dd");
}
