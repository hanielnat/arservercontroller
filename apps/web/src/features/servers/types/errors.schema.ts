import * as z from "zod";

import { NameSchema, PortSchema, ServerIdSchema } from "@/features/servers/types/server.schema";
import { AppErrorSchema, StatusCodeSchema } from "@/types";

export const ServerNotFoundErrorSchema = AppErrorSchema.extend({
    serverId: ServerIdSchema,
});

export const ServerCreationErrorSchema = AppErrorSchema.extend({
    serverId: ServerIdSchema,
    phase: z.string(),
});

export const ContainerNotFoundErrorSchema = AppErrorSchema.extend({
    containerId: z.string(),
});

export const ContainerIdUndefinedErrorSchema = AppErrorSchema;

export const ContainerNameAlreadyUsedErrorSchema = AppErrorSchema.extend({
    name: NameSchema,
});

export const ContainerPortAlreadyUsedErrorSchema = AppErrorSchema.extend({
    portType: z.string(),
    port: PortSchema,
});

export const ContainerNotRunningErrorSchema = AppErrorSchema;

export const AgentErrorSchema = AppErrorSchema;

export const AgentHTTPErrorSchema = AgentErrorSchema.extend({
    request: z.object({
        method: z.string(),
        url: z.url(),
    }),
    response: z.object({
        statusCode: StatusCodeSchema,
        elapsedMs: z.int().positive(),
    }),
});
