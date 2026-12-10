"use client";
import { dayET, stampET } from "@/lib/format";
import { useLive } from "./live-provider";

/** Page heading plus when the shown results refer to, in market data time. */
export function ScanHeading({ title, children }: { title: string; children?: React.ReactNode }) {
  const { scan, status } = useLive();
  const closed = (status?.phase ?? scan?.phase) === "closed";
  return (
    <div className="mb-4 flex flex-wrap items-end justify-between gap-x-6 gap-y-1">
      <div>
        <h1>{title}</h1>
        {children && <p className="max-w-[75ch] text-mute">{children}</p>}
      </div>
      {scan?.as_of && (
        <p className="text-mute">
          {closed && <span className="text-ink">Market closed. Results are from the last session ({dayET(scan.as_of)}). </span>}
          Scan data as of {stampET(scan.as_of)}, computed {stampET(scan.generated_at)}.
        </p>
      )}
    </div>
  );
}

/** Why a list is empty: no scan yet, no connection, or nothing passed. */
export function useEmptyText(nothing: string): string {
  const { scan, conn } = useLive();
  if (scan?.as_of) return nothing;
  if (scan) return "The first scan has not finished yet. Results appear here when it does.";
  return conn === "lost" ? "The scanner backend is not reachable, so there are no results to show." : "Loading scan results...";
}
