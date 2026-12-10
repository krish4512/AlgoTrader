import type { Metadata, Viewport } from "next";
import { IBM_Plex_Sans } from "next/font/google";
import { LiveProvider } from "@/components/live-provider";
import { Shell } from "@/components/shell";
import "./globals.css";

// The width axis gives the dense tables a condensed cut of the same face.
const plex = IBM_Plex_Sans({ variable: "--font-plex", subsets: ["latin"], axes: ["wdth"] });

export const metadata: Metadata = {
  title: { default: "Dashboard | AlgoTrader Stocks", template: "%s | AlgoTrader Stocks" },
  description: "Intraday US stock scanner. Analysis only.",
};

export const viewport: Viewport = { themeColor: "#070a13", colorScheme: "dark" };

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={plex.variable}>
      <body>
        <LiveProvider>
          <Shell>{children}</Shell>
        </LiveProvider>
      </body>
    </html>
  );
}
