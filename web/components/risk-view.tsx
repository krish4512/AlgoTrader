import { PositionCalculator } from "./position-calculator";
import { Panel } from "./ui";

export function RiskView() {
  return (
    <div className="max-w-4xl">
      <h1>Position size</h1>
      <p className="mb-4 max-w-[75ch] text-mute">
        How many shares keep the loss at your stop within a fixed share of the account. This does not place or suggest orders.
      </p>
      <Panel title="Calculator"><PositionCalculator /></Panel>
    </div>
  );
}
