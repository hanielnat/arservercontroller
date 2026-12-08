import { AlertTriangleIcon, RefreshCwIcon } from "lucide-react";

import { Button } from "@/components/ui/button";

type QueryErrorProps = {
  error: Error;
  onRetry?: () => void;
  title?: string;
};

export function QueryError({ error, onRetry, title = "Failed to load data" }: QueryErrorProps) {
  return (
    <div className="my-[20%] flex flex-1 flex-col items-center justify-center gap-4 p-8 text-center">
      <AlertTriangleIcon className="size-10 text-destructive" />

      <div>
        <h2 className="text-lg font-semibold">{title}</h2>
        <p className="mt-1 max-w-md text-sm text-muted-foreground">
          {error.message || "Unexpected error"}
        </p>
      </div>

      {onRetry ? (
        <Button variant="outline" onClick={onRetry}>
          <RefreshCwIcon className="size-4" />
          Retry
        </Button>
      ) : null}
    </div>
  );
}
