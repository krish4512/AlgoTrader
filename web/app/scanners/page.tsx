import { Suspense } from "react";
import { ScannersView } from "@/components/scanner-view";

export const metadata = { title: "Scanners" };

export default function Page() {
  return <Suspense><ScannersView /></Suspense>;
}
