import { AlertTriangleIcon } from "lucide-react";

import { Button } from "@/components/ui/button";

type RouteErrorProps = {
  error: Error;
  reset?: () => void;
};

export function RouteError({ error, reset }: RouteErrorProps) {
  return (
    <div className="my-[20%] flex flex-1 flex-col items-center justify-center gap-4 p-8 text-center">
      <AlertTriangleIcon className="size-10 text-destructive" />
      <div>
        <h2 className="text-lg font-semibold">Something went wrong</h2>
        <p className="mt-1 max-w-md text-sm text-muted-foreground">
          {error.message || "Unexpected error"}
        </p>
      </div>
      {reset ? (
        <Button variant="outline" onClick={reset}>
          Try again
        </Button>
      ) : null}
    </div>
  );
}
