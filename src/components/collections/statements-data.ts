import { useQuery } from "@tanstack/react-query";

export interface LatestStatement {
  client_id: string;
  version: number;
  confirmed_by: string;
  confirmed_at: string;
  total: string;
}
export interface StatementsInfo {
  mode: "n8n" | "shadow" | "core";
  latest: LatestStatement[];
}

/** The mode of the switch and the latest confirmed statement of each client (one request shared by every row). */
export function useStatements() {
  return useQuery({
    queryKey: ["statements"],
    staleTime: 30_000,
    queryFn: async (): Promise<StatementsInfo> => {
      const res = await fetch("/api/statements");
      if (!res.ok) return { mode: "n8n", latest: [] };
      return (await res.json()) as StatementsInfo;
    },
  });
}
