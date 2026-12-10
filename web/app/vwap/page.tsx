import { ScannerView } from "@/components/scanner-view";

export const metadata = { title: "VWAP" };

export default function Page() {
  return <ScannerView strategy="vwap" />;
}
