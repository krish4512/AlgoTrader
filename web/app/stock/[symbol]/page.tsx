import type { Metadata } from "next";
import { Suspense } from "react";
import { StockView } from "@/components/stock-view";

const ticker = async (params: PageProps<"/stock/[symbol]">["params"]) =>
  decodeURIComponent((await params).symbol).toUpperCase();

export async function generateMetadata({ params }: PageProps<"/stock/[symbol]">): Promise<Metadata> {
  return { title: await ticker(params) };
}

export default function Page({ params }: PageProps<"/stock/[symbol]">) {
  return (
    <Suspense fallback={<p className="text-mute">Loading analysis...</p>}>
      {ticker(params).then((symbol) => <StockView key={symbol} symbol={symbol} />)}
    </Suspense>
  );
}
