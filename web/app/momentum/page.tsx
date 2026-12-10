import { ScannerView } from "@/components/scanner-view";

export const metadata = { title: "Momentum" };

export default function Page() {
  return <ScannerView strategy="momentum" />;
}
