import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { useServerStatus, useSeverity, type ServerStatusOut } from "@/features/servers";
import { useSettings } from "@/hooks/providers/settings-provider";
import { cn } from "@/lib/utils";

type StatusResource = Omit<ServerStatusOut, "uptimeS">;

export function ServerStatusBadge({
  id,
  resource = "container",
  className,
  ...props
}: {
  id: string;
  enabled?: boolean;
  resource?: keyof StatusResource;
} & React.ComponentProps<typeof Badge>) {
  const { settings } = useSettings();
  const { data, isPending, isError } = useServerStatus(
    id,
    id.length > 0 && settings.queries.pollingEnabled,
  );
  const { statusToSeverity } = useSeverity();

  if (isPending && !isError) {
    return <Skeleton className="h-6 w-24 rounded-lg" />;
  }

  if (isError) {
    return (
      <Badge variant="muted" className={cn(className)} {...props}>
        unknown
      </Badge>
    );
  }

  const status = data[resource];
  return (
    <Badge
      variant={statusToSeverity(typeof status === "object" ? status.status : status)}
      className={cn(className)}
      {...props}
    >
      {typeof status === "object" ? status.status : status}
    </Badge>
  );
}
