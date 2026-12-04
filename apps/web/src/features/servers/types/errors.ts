import { type z } from "zod";

import {
    ServerNotFoundErrorSchema,
    ServerCreationErrorSchema,
    ContainerNotFoundErrorSchema,
    ContainerIdUndefinedErrorSchema,
    ContainerNameAlreadyUsedErrorSchema,
    ContainerPortAlreadyUsedErrorSchema,
    ContainerNotRunningErrorSchema,
    AgentErrorSchema,
    AgentRequestErrorSchema,
} from "@/features/servers";
import { AppError, AppErrorSchema } from "@/types";

export type ServerNotFoundErrorData = z.infer<typeof ServerNotFoundErrorSchema>;

export type ServerCreationErrorData = z.infer<typeof ServerCreationErrorSchema>;

export type ContainerNotFoundErrorData = z.infer<typeof ContainerNotFoundErrorSchema>;

export type ContainerIdUndefinedErrorData = z.infer<typeof ContainerIdUndefinedErrorSchema>;

export type ContainerNameAlreadyUsedErrorData = z.infer<typeof ContainerNameAlreadyUsedErrorSchema>;

export type ContainerPortAlreadyUsedErrorData = z.infer<typeof ContainerPortAlreadyUsedErrorSchema>;

export type ContainerNotRunningErrorData = z.infer<typeof ContainerNotRunningErrorSchema>;

export type AgentErrorData = z.infer<typeof AgentErrorSchema>;

export type AgentRequestErrorData = z.infer<typeof AgentRequestErrorSchema>;

export class ServerNotFoundError extends AppError implements ServerNotFoundErrorData {
    readonly serverId: ServerNotFoundErrorData["serverId"];

    constructor(data: ServerNotFoundErrorData) {
        super(data);
        this.serverId = data.serverId;
    }
}

export class ServerCreationError extends AppError implements ServerCreationErrorData {
    readonly serverId: ServerCreationErrorData["serverId"];
    readonly phase: ServerCreationErrorData["phase"];

    constructor(data: ServerCreationErrorData) {
        super(data);
        this.serverId = data.serverId;
        this.phase = data.phase;
    }
}

export class ContainerNotFoundError extends AppError implements ContainerNotFoundErrorData {
    readonly containerId: ContainerNotFoundErrorData["containerId"];

    constructor(data: ContainerNotFoundErrorData) {
        super(data);
        this.containerId = data.containerId;
    }
}

export class ContainerIdUndefinedError extends AppError implements ContainerIdUndefinedErrorData {}

export class ContainerNameAlreadyUsedError
    extends AppError
    implements ContainerNameAlreadyUsedErrorData
{
    readonly name: ContainerNameAlreadyUsedErrorData["name"];

    constructor(data: ContainerNameAlreadyUsedErrorData) {
        super(data);
        this.name = data.name;
    }
}

export class ContainerPortAlreadyUsedError
    extends AppError
    implements ContainerPortAlreadyUsedErrorData
{
    readonly portType: ContainerPortAlreadyUsedErrorData["portType"];
    readonly port: ContainerPortAlreadyUsedErrorData["port"];

    constructor(data: ContainerPortAlreadyUsedErrorData) {
        super(data);
        this.portType = data.portType;
        this.port = data.port;
    }
}

export class ContainerNotRunningError extends AppError implements ContainerNotRunningErrorData {}

export class AgentError extends AppError implements AgentErrorData {}

export class AgentRequestError extends AgentError implements AgentRequestErrorData {
    readonly baseUrl: AgentRequestErrorData["baseUrl"];
    readonly endpoint: AgentRequestErrorData["endpoint"];

    constructor(data: AgentRequestErrorData) {
        super(data);
        this.baseUrl = data.baseUrl;
        this.endpoint = data.endpoint;
    }
}

export function parseServerError(data: unknown): AppError {
    const serverNotFound = ServerNotFoundErrorSchema.safeParse(data);
    if (serverNotFound.success) {
        return new ServerNotFoundError(serverNotFound.data);
    }

    const serverCreation = ServerCreationErrorSchema.safeParse(data);
    if (serverCreation.success) {
        return new ServerCreationError(serverCreation.data);
    }

    const containerNotFound = ContainerNotFoundErrorSchema.safeParse(data);
    if (containerNotFound.success) {
        return new ContainerNotFoundError(containerNotFound.data);
    }

    const containerNameUsed = ContainerNameAlreadyUsedErrorSchema.safeParse(data);
    if (containerNameUsed.success) {
        return new ContainerNameAlreadyUsedError(containerNameUsed.data);
    }

    const containerPortUsed = ContainerPortAlreadyUsedErrorSchema.safeParse(data);
    if (containerPortUsed.success) {
        return new ContainerPortAlreadyUsedError(containerPortUsed.data);
    }

    const agentRequest = AgentRequestErrorSchema.safeParse(data);
    if (agentRequest.success) {
        return new AgentRequestError(agentRequest.data);
    }

    const baseError = AppErrorSchema.safeParse(data);
    if (baseError.success) {
        return new AppError(baseError.data);
    }

    return new AppError({
        statusCode: 500,
        detail:
            typeof data === "object" &&
            data !== null &&
            "detail" in data &&
            typeof data.detail === "string"
                ? data.detail
                : "Unexpected server error",
    });
}
