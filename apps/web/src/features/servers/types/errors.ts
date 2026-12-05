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
    AgentHTTPErrorSchema,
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

export type AgentHTTPErrorData = z.infer<typeof AgentHTTPErrorSchema>;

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

export class AgentHTTPError extends AgentError implements AgentHTTPErrorData {
    readonly request: AgentHTTPErrorData["request"];
    readonly response: AgentHTTPErrorData["response"];

    constructor(data: AgentHTTPErrorData) {
        super(data);
        this.request = data.request;
        this.response = data.response;
    }
}

export function parseServerError(data: unknown, statusCode = 500): AppError {
    const errorData =
        typeof data === "object" && data !== null && !Array.isArray(data)
            ? { ...data, statusCode: "statusCode" in data ? data.statusCode : statusCode }
            : data;

    const serverNotFound = ServerNotFoundErrorSchema.safeParse(errorData);
    if (serverNotFound.success) {
        return new ServerNotFoundError(serverNotFound.data);
    }

    const serverCreation = ServerCreationErrorSchema.safeParse(errorData);
    if (serverCreation.success) {
        return new ServerCreationError(serverCreation.data);
    }

    const containerNotFound = ContainerNotFoundErrorSchema.safeParse(errorData);
    if (containerNotFound.success) {
        return new ContainerNotFoundError(containerNotFound.data);
    }

    const containerNameUsed = ContainerNameAlreadyUsedErrorSchema.safeParse(errorData);
    if (containerNameUsed.success) {
        return new ContainerNameAlreadyUsedError(containerNameUsed.data);
    }

    const containerPortUsed = ContainerPortAlreadyUsedErrorSchema.safeParse(errorData);
    if (containerPortUsed.success) {
        return new ContainerPortAlreadyUsedError(containerPortUsed.data);
    }

    const agentHttp = AgentHTTPErrorSchema.safeParse(errorData);
    if (agentHttp.success) {
        return new AgentHTTPError(agentHttp.data);
    }

    const baseError = AppErrorSchema.safeParse(errorData);
    if (baseError.success) {
        return new AppError(baseError.data);
    }

    return new AppError({
        detail:
            typeof errorData === "object" &&
            errorData !== null &&
            "detail" in errorData &&
            typeof errorData.detail === "string"
                ? errorData.detail
                : "Unexpected server error",
        statusCode,
    });
}
