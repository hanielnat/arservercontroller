import * as z from "zod";

import { PORT_MAX, PORT_MIN } from "@/lib/consts";

export const ServerStatusEnumSchema = z.enum([
    "running",
    "created",
    "exited",
    "paused",
    "restarting",
    "removing",
    "dead",
]);

const versionSchema = z.string().min(3).default("0.1");

export const ServerIdSchema = z.uuid();

export const ContainerIdSchema = z.string().optional();

export const NameSchema = z.string().min(4).max(20).trim();

export const PortSchema = z.int().gt(PORT_MIN).lt(PORT_MAX);

/** extraPorts list[tuple[str, int]] */
export const ExtraPortSchema = z.tuple([z.string(), z.int().positive()]);

/** environment: dict[str, str] | list[str] */
export const EnvironmentSchema = z.union([z.record(z.string(), z.string()), z.array(z.string())]);

export const ReforgerProcessStatusOutSchema = z.object({
    pid: z.int().positive().nullable(),
    status: ServerStatusEnumSchema,
});

export const ServerStatusOutSchema = z.object({
    container: ServerStatusEnumSchema,
    agent: ServerStatusEnumSchema,
    reforger: ReforgerProcessStatusOutSchema,
    uptimeS: z.int().nonnegative(),
});

export const ServerConfigSchema = z.object({
    version: versionSchema,
    id: ServerIdSchema,
    containerId: ContainerIdSchema,

    name: NameSchema,
    bindPort: PortSchema,
    bindAddress: z.ipv4().optional().nullable(),
    a2sPort: PortSchema.optional().nullable(),
    rconPort: PortSchema.optional().nullable(),

    status: ServerStatusEnumSchema.optional(),

    commandLine: z.array(z.string()).optional().nullable(),
    environment: EnvironmentSchema.optional().nullable(),
    extraPorts: z.array(ExtraPortSchema).optional().nullable(),
    reforgerConfig: z.record(z.string(), z.unknown()),
});

export const ServerSchema = z.object({
    id: ServerIdSchema,
    name: NameSchema,
    version: versionSchema,
    createdAt: z.number(),
    updatedAt: z.number(),
    serverConfigData: ServerConfigSchema,
});

export const ServerOutSchema = z.object({
    createdAt: z.int(),
    updatedAt: z.int(),
    serverConfigData: ServerConfigSchema,
});

export const ServersOutSchema = z.object({
    data: z.array(ServerOutSchema),
    count: z.int(),
});

// #region Forms

export const ExtraPortFormItemSchema = z.object({
    key: z.string().min(1),
    value: z.int().gt(PORT_MIN).lt(PORT_MAX),
});

export const ServerCreateFormSchema = z.object({
    name: NameSchema,
    bindPort: PortSchema,
    bindAddress: z.ipv4().optional(),
    a2sPort: PortSchema.optional(),
    rconPort: PortSchema.optional(),

    status: ServerStatusEnumSchema.optional(),

    commandLine: z.array(z.string()).optional(),
    environment: z.union([z.record(z.string(), z.any()), z.array(z.string())]).optional(),
    extraPorts: z.array(ExtraPortFormItemSchema).optional(),
    reforgerConfig: z
        .string()
        .min(1, "Reforger config is obligatory")
        .superRefine((str, ctx) => {
            try {
                JSON.parse(str);
            } catch {
                ctx.addIssue({ code: "custom", message: "Invalid JSON" });
            }
        }),
});

export const ServerUpdateFormSchema = ServerCreateFormSchema.omit({
    status: true,
    reforgerConfig: true,
})
    .partial()
    .extend({
        bindAddress: z.ipv4().optional().nullable(),
        a2sPort: PortSchema.optional().nullable(),
        rconPort: PortSchema.optional().nullable(),

        commandLine: z.array(z.string()).optional().nullable(),
        environment: z
            .union([z.record(z.string(), z.any()), z.array(z.string())])
            .optional()
            .nullable(),
        extraPorts: z.array(ExtraPortFormItemSchema).optional().nullable(),
        reforgerConfig: z
            .string()
            .min(1, "Reforger config is obligatory")
            .superRefine((str, ctx) => {
                try {
                    const value: unknown = JSON.parse(str);
                    if (typeof value !== "object" || value === null || Array.isArray(value)) {
                        ctx.addIssue({ code: "custom", message: "Config must be a JSON object" });
                    }
                } catch {
                    ctx.addIssue({ code: "custom", message: "Invalid JSON" });
                }
            }),

        containerId: ContainerIdSchema.nullable(),
    });

// #endregion

// #region ApiClient

export const ServerConfigCreateSchema = z.object({
    version: versionSchema,

    name: NameSchema,
    bindPort: PortSchema,
    bindAddress: z.ipv4().optional().nullable(),
    a2sPort: PortSchema.optional().nullable(),
    rconPort: PortSchema.optional().nullable(),

    commandLine: z.array(z.string()).optional().nullable(),
    environment: EnvironmentSchema.optional().nullable(),
    extraPorts: z.array(ExtraPortSchema).optional().nullable(),
    reforgerConfig: z.record(z.string(), z.unknown()),
});

export const ServerConfigUpdateSchema = ServerConfigCreateSchema.partial().extend({
    containerId: ContainerIdSchema.nullable(),
    reforgerConfig: z.record(z.string(), z.unknown()),
});

// #endregion
