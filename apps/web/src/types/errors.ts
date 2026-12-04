import type { z } from "zod";

import { AppErrorSchema } from "@/types";

export type AppErrorData = z.infer<typeof AppErrorSchema>;

export class AppError extends Error implements AppErrorData {
    readonly statusCode: number;
    readonly detail: string;

    constructor(data: AppErrorData) {
        super(data.detail);

        this.name = new.target.name;
        this.statusCode = data.statusCode;
        this.detail = data.detail;

        Object.setPrototypeOf(this, new.target.prototype);
    }
}
