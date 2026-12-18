import { QueryClient } from "@tanstack/react-query";
import { createRouter } from "@tanstack/react-router";
import { routeTree } from "./routeTree.gen";
import { installFreshFetch } from "./lib/fresh-fetch";

export const getRouter = () => {
  installFreshFetch(); // browser only: after Refresh, /api reads skip the server's saved copy
  // Keep loaded data for 5 minutes so switching tabs is instant (the Refresh buttons always reload);
  // no reload just because the browser window regains focus.
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 5 * 60_000,
        gcTime: 30 * 60_000,
        refetchOnWindowFocus: false,
        retry: 1,
      },
    },
  });

  const router = createRouter({
    routeTree,
    context: { queryClient },
    scrollRestoration: true,
    defaultPreloadStaleTime: 0,
  });

  return router;
};
