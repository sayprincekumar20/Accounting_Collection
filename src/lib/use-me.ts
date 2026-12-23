import { useQuery } from "@tanstack/react-query";
import type { Team } from "./auth";

/** Who is signed in; the name only for an employee's own login. */
export function useMe() {
  return useQuery({
    queryKey: ["auth-me"],
    queryFn: async () => {
      const r = await fetch("/api/auth/me");
      return r.ok ? ((await r.json()) as { team?: Team; name?: string }) : {};
    },
    staleTime: 300000,
  });
}
