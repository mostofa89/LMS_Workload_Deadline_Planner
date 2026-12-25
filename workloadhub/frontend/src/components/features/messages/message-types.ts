// Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)

export type { Conversation } from "@/lib/api-remote";

export interface ChatMessage {
  text: string;
  sent: boolean;
  at: string;
  sender?: string;
}
