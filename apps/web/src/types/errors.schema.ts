import * as z from "zod";

const statusCodeSchema = z.int().min(100).max(599);

export const AppErrorSchema = z.object({
    statusCode: statusCodeSchema,
    detail: z.string(),
});
