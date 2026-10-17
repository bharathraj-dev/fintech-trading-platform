export class BackendContractUnavailableError extends Error {
    readonly dependency: string;

    constructor(dependency: string) {
        super(`Backend contract pending: ${dependency}`);
        this.name = "BackendContractUnavailableError";
        this.dependency = dependency;
    }
}

export const api = {
    login: async (_email: string, _password: string): Promise<never> => {
        throw new BackendContractUnavailableError("auth-service login/session schema");
    },
    register: async (_email: string, _password: string): Promise<never> => {
        throw new BackendContractUnavailableError("auth-service registration/session schema");
    },
};
