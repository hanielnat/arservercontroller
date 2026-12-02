import { useQuery } from "@tanstack/react-query";

import { formatUptime } from "@/features/servers";
import { serverStatusQueryOptions } from "@/features/servers/hooks/use-servers";
import { useSettings } from "@/hooks/providers/settings-provider";

export function ServerUptimeBadge({ id }: { id: string }) {
  const { settings } = useSettings();
  const uptime = useQuery({
    ...serverStatusQueryOptions(id, settings.queries.pollingEnabled),
    select: (data) => data.uptimeS,
  });
  return <span className="font-mono text-xs">{formatUptime(uptime.data ?? 0)}</span>;
}
