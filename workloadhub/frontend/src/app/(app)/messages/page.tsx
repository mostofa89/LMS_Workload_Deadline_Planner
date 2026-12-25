"use client";

// Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)

import { useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { MessageSquare } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/common/states";
import { PageHeader } from "@/components/common/page-header";
import { api, errorMessage } from "@/lib/api";
import { cn } from "@/lib/utils";
import { ComposeDialog } from "@/components/features/messages/compose-dialog";
import { ConversationList } from "@/components/features/messages/conversation-list";
import { MessageThread } from "@/components/features/messages/message-thread";
import type { ChatMessage, Conversation } from "@/components/features/messages/message-types";

// ============================================================
// /messages — two-pane inbox. Mobile swaps between the
// conversation list and the detail pane with a back button.
// Threads and sends go through /api/v1/app/conversations.
// ============================================================

export default function MessagesPage() {
  const searchParams = useSearchParams();
  const qc = useQueryClient();
  const conversationsQuery = useQuery({ queryKey: ["conversations"], queryFn: () => api.getConversations() });
  const conversations = (conversationsQuery.data ?? []) as Conversation[];

  const [selectedId, setSelectedId] = useState<string | null>(searchParams.get("conversation"));
  const [mobileView, setMobileView] = useState<"list" | "detail">("list");
  const [search, setSearch] = useState("");
  const [composeOpen, setComposeOpen] = useState(false);
  // Selected conversation falls back to the most recent one.
  const selected = useMemo(
    () => conversations.find((c) => c.id === selectedId) ?? conversations[0] ?? null,
    [conversations, selectedId],
  );
  const threadQ = useQuery({
    queryKey: ["messages", selected?.id],
    queryFn: () => api.getMessages(selected!.id),
    enabled: !!selected,
    refetchInterval: 15_000,
  });
  const thread: ChatMessage[] = (threadQ.data ?? []).map((m) => ({ text: m.body, sent: m.mine, at: m.at, sender: m.sender }));
  const sendM = useMutation({
    mutationFn: ({ id, text }: { id: string; text: string }) => api.sendMessage(id, text),
    onSuccess: (_m, v) => {
      void qc.invalidateQueries({ queryKey: ["messages", v.id] });
      void qc.invalidateQueries({ queryKey: ["conversations"] });
    },
    onError: (e) => toast.error("Message not sent", { description: errorMessage(e) }),
  });

  const openConversation = (id: string) => {
    setSelectedId(id);
    setMobileView("detail");
    // Opening marks it read on the server (GET messages); refresh the badges.
    setTimeout(() => void qc.invalidateQueries({ queryKey: ["conversations"] }), 500);
  };

  return (
    <div className="space-y-4">
      <PageHeader
        title="Messages"
        subtitle="Direct conversations with instructors, TAs, teammates and advisors."
        actions={
          <Button className="bg-brand text-white hover:bg-brand/90" onClick={() => setComposeOpen(true)}>
            <MessageSquare className="h-4 w-4" /> Compose
          </Button>
        }
      />

      {conversationsQuery.isLoading ? (
        <Card className="rounded-xl border-border/70 shadow-card">
          <div className="grid gap-4 p-4 md:grid-cols-[300px_1fr]">
            <div className="space-y-3">
              {Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-16 w-full rounded-lg" />)}
            </div>
            <Skeleton className="h-[420px] w-full rounded-xl" />
          </div>
        </Card>
      ) : conversations.length === 0 ? (
        <EmptyState
          icon={MessageSquare}
          title="No conversations yet"
          description="Start one with the compose button — instructors, TAs and teammates are one message away."
        />
      ) : (
        <Card className="overflow-hidden rounded-xl border-border/70 p-0 shadow-card">
          <div className="grid h-[560px] md:grid-cols-[320px_1fr]">
            {/* List pane */}
            <div
              className={cn(
                "border-border/60 md:border-r",
                mobileView === "list" ? "block" : "hidden md:block",
              )}
            >
              <ConversationList
                conversations={conversations}
                selectedId={selected?.id ?? null}
                onSelect={openConversation}
                search={search}
                onSearchChange={setSearch}
                onCompose={() => setComposeOpen(true)}
              />
            </div>

            {/* Detail pane */}
            <div className={cn("h-full", mobileView === "detail" ? "block" : "hidden md:block")}>
              {selected ? (
                <MessageThread
                  conversation={selected}
                  messages={thread}
                  onSend={(text) => sendM.mutate({ id: selected.id, text })}
                  onBack={() => setMobileView("list")}
                />
              ) : (
                <div className="flex h-full items-center justify-center text-xs text-muted-foreground">
                  Select a conversation to start reading.
                </div>
              )}
            </div>
          </div>
        </Card>
      )}

      <ComposeDialog open={composeOpen} onOpenChange={setComposeOpen} />
    </div>
  );
}
