export class GraphQLContractUnavailableError extends Error {
    constructor() {
        super("Backend contract pending: dashboard GraphQL schema");
        this.name = "GraphQLContractUnavailableError";
    }
}

export function graphqlRequest<T>(_query: string, _variables: Record<string, unknown> = {}, _token?: string): Promise<T> {
    return Promise.reject(new GraphQLContractUnavailableError());
}
