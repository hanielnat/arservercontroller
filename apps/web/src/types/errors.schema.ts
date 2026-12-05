import * as z from "zod";

export const StatusCodeSchema = z.int().min(100).max(599);

export const AppErrorSchema = z.object({
    statusCode: StatusCodeSchema,
    detail: z.string(),
});
