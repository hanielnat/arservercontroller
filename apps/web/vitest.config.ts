import { defineConfig, mergeConfig } from "vitest/config";

import viteConfig from "./vite.config";

export default defineConfig((configEnv) =>
    mergeConfig(
        viteConfig(configEnv),
        defineConfig({
            define: {
                "import.meta.env.USE_MOCK": JSON.stringify("true"),
            },
            test: {
                environment: "node",
                setupFiles: ["./tests/__setup.ts"],
                globals: false,
            },
        }),
    ),
);
