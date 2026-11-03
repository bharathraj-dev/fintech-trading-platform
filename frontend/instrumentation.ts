/// Server-side error hook. Next calls `onRequestError` for anything that throws while
/// rendering a route, running a server action or streaming a response, which is the only
/// place a server-side failure can be seen without asking a reader to describe it.
///
/// This exists so a broken deployment reports itself. It is not a substitute for a full
/// APM product, but it turns "the site was down for two hours and nobody knew" into a
/// record with a route and a stack.
export async function onRequestError(
  error: unknown,
  request: { path?: string; method?: string },
  context: { routerKind?: string; routePath?: string; routeType?: string; renderSource?: string },
): Promise<void> {
  const { reportError } = await import("./lib/errors");
  await reportError(error, {
    source: "server",
    route: request.path,
    tags: {
      method: request.method ?? "GET",
      router_kind: context.routerKind ?? "unknown",
      route_type: context.routeType ?? context.routePath ?? "unknown",
    },
  });
}
