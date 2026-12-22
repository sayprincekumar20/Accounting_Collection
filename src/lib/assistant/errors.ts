// The assistant's error messages for the user (kept out of the route file, which exports only its Route).
/** The error the user reads: plain words, the technical detail stays in the server log. */
export function userFacingError(e: unknown): string {
  const msg = e instanceof Error ? e.message : String(e);
  const name = e instanceof Error ? e.name : "";
  if (name === "TimeoutError" || name === "AbortError")
    return "The AI service took too long to answer. Please ask again.";
  if (/^OpenAI error 401/.test(msg))
    return "The AI service refused the API key (OPENAI_API_KEY). An admin needs to check it in Dokploy.";
  if (/^OpenAI error 404/.test(msg) || /model.*(not exist|deprecated|not found)/i.test(msg))
    return "The AI model is not available (OPENAI_MODEL). An admin needs to set a current model in Dokploy.";
  if (/^OpenAI error 429/.test(msg))
    return "The AI service is busy or out of credit (429). Please try again in a minute.";
  if (/^OpenAI error 5\d\d/.test(msg))
    return "The AI service had a problem on its side. Please ask again.";
  if (/fetch failed|ECONNREFUSED|ENOTFOUND|network/i.test(msg))
    return "The AI service could not be reached. Please ask again in a moment.";
  return msg;
}
