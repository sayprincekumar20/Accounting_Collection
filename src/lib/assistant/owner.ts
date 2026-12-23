// SERVER-ONLY. Who owns an assistant request: worked out from the signed-in session, never sent by the browser.
// Phase 1: the team login owns the history (admin, ar). Employee logins later: owner_type "employee".
import { requestTeam } from "@/lib/auth-gate";

export interface AssistantOwner {
  ownerType: "team" | "employee";
  ownerId: string;
  teamId: string;
  /** "admin" may change business memory. */
  role: "admin" | "member";
  /** Shown in records: the typed name and the login, e.g. "Ana (AR login)". */
  actor: string;
}

const LOGIN = {
  admin: "admin login",
  ar: "AR login",
  sales: "Sales login",
  purchases: "Purchases login",
} as const;

export async function ownerOf(request: Request, typedName = ""): Promise<AssistantOwner | null> {
  const team = await requestTeam(request);
  if (!team) return null;
  const name = typedName.trim().slice(0, 60) || "dashboard user";
  return {
    ownerType: "team",
    ownerId: team,
    teamId: team,
    role: team === "admin" ? "admin" : "member",
    actor: `${name} (${LOGIN[team]})`.slice(0, 80),
  };
}

export const ownerHeaders = (o: AssistantOwner): Record<string, string> => ({
  "X-Owner-Type": o.ownerType,
  "X-Owner-Id": o.ownerId,
  "X-Owner-Team": o.teamId,
  "X-Owner-Role": o.role,
});
