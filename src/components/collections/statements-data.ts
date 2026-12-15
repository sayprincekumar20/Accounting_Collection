import { useQuery } from "@tanstack/react-query";

export interface LatestStatement {
  id: number;
  client_id: string;
  version: number;
  confirmed_by: string;
  confirmed_at: string;
  total: string;
  /** The "As of" date printed on the PDF (MM/DD/YYYY). */
  as_of?: string;
  invoice_numbers?: string[];
  /** "approval" = made automatically when Accounting approved the client. */
  source?: string;
  /** The copy in Google Drive ("" when not uploaded). */
  drive_file_id?: string;
  /** The last PDF approved before this week (null when there is none). */
  previous?: LatestStatement | null;
}
/** A statement that went out with a sent reminder: what the customer really received. */
export interface ReceivedStatement extends LatestStatement {
  channel: string;
  sent_at: string;
}
export interface StatementsInfo {
  mode: "core" | "off";
  latest: LatestStatement[];
  received?: ReceivedStatement[];
}

/** Whether the backend answered, and the latest confirmed statement of each client (one request shared by every row). */
export function useStatements() {
  return useQuery({
    queryKey: ["statements"],
    staleTime: 30_000,
    queryFn: async (): Promise<StatementsInfo> => {
      const res = await fetch("/api/statements");
      if (!res.ok) return { mode: "off", latest: [], received: [] };
      return (await res.json()) as StatementsInfo;
    },
  });
}

/** Every statement PDF the client has had, newest first (only asked for when the list is opened). */
export function useStatementHistory(clientId: string, enabled: boolean) {
  return useQuery({
    queryKey: ["statements", "history", clientId],
    enabled,
    staleTime: 30_000,
    queryFn: async (): Promise<LatestStatement[]> => {
      const res = await fetch(`/api/statements?history=${encodeURIComponent(clientId)}`);
      if (!res.ok) return [];
      const out = (await res.json()) as { items?: LatestStatement[] };
      return out.items ?? [];
    },
  });
}
