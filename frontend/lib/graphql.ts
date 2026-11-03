import { getToken } from "./auth";

// Same-origin by default, like the REST client: the edge serves /graphql beside the UI.
const GRAPHQL_URL = process.env.NEXT_PUBLIC_GRAPHQL_URL || "/graphql";

export async function graphqlRequest<T>(
  query: string,
  variables: Record<string, unknown> = {},
  token?: string
): Promise<T> {
  const activeToken = token || getToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    Accept: "application/json",
  };
  if (activeToken) {
    headers["Authorization"] = `Bearer ${activeToken}`;
  }

  const response = await fetch(GRAPHQL_URL, {
    method: "POST",
    headers,
    body: JSON.stringify({ query, variables }),
  });

  if (!response.ok) {
    throw new Error(`GraphQL request failed with HTTP ${response.status}`);
  }

  const result = await response.json();
  if (result.errors && result.errors.length > 0) {
    throw new Error(result.errors[0].message || "GraphQL Execution Error");
  }

  return result.data as T;
}
