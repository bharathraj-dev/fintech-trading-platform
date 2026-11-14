import { api } from "./api";
import { getToken } from "./auth";

// Same-origin by default, like the REST client: the edge serves /graphql beside the UI.
const GRAPHQL_URL = process.env.NEXT_PUBLIC_GRAPHQL_URL || "/graphql";

type GraphQLPayload<T> = { data?: T; errors?: { message?: string }[] };

async function send(
  query: string,
  variables: Record<string, unknown>,
  token?: string
): Promise<Response> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    Accept: "application/json",
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  return fetch(GRAPHQL_URL, {
    method: "POST",
    headers,
    body: JSON.stringify({ query, variables }),
  });
}

export async function graphqlRequest<T>(
  query: string,
  variables: Record<string, unknown> = {},
  token?: string
): Promise<T> {
  let activeToken = token || getToken();
  let response = await send(query, variables, activeToken);

  if (response.status === 401 && !token) {
    // Delegate to the REST client instead of writing a second refresh loop. It owns
    // the single in-flight refresh promise; two independent rotations would revoke
    // each other's tokens whenever a REST poll and a GraphQL query expire together.
    const refreshed = await api.getAuthUser().catch(() => null);
    if (!refreshed) {
      throw new Error("GraphQL request failed with HTTP 401");
    }
    activeToken = getToken();
    response = await send(query, variables, activeToken);
  }

  if (!response.ok) {
    throw new Error(`GraphQL request failed with HTTP ${response.status}`);
  }

  const result = (await response.json()) as GraphQLPayload<T>;
  if (result.errors && result.errors.length > 0) {
    throw new Error(result.errors[0].message || "GraphQL Execution Error");
  }

  return result.data as T;
}
