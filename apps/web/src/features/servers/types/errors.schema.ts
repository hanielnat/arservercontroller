import * as z from "zod";

import {
    ContainerIdSchema,
    NameSchema,
    PortSchema,
    ServerIdSchema,
} from "@/features/servers/types/server.schema";
import { AppErrorSchema } from "@/types";

export const ServerNotFoundErrorSchema = AppErrorSchema.extend({
    serverId: ServerIdSchema,
});

export const ServerCreationErrorSchema = AppErrorSchema.extend({
    serverId: ServerIdSchema,
    phase: z.string(),
});

export const ContainerNotFoundErrorSchema = AppErrorSchema.extend({
    containerId: ContainerIdSchema,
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

export const AgentRequestErrorSchema = AppErrorSchema.extend({
    baseUrl: z.url(),
    endpoint: z.string(),
});
