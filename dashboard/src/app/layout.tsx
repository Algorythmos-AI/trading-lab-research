import type { Metadata, Viewport } from "next";
import { GeistMono } from "geist/font/mono";
import { GeistSans } from "geist/font/sans";
import { FlaskConical } from "lucide-react";
import { headers } from "next/headers";
import { AutoRefresh } from "@/components/client/auto-refresh";
import { HoverLink } from "@/components/client/hover-link";
import { THEME_INIT_SCRIPT } from "@/components/client/theme-toggle";
import { SnapshotFooter, type FooterSnapshot } from "@/components/client/snapshot-footer";
import { SiteHeader } from "@/components/site-header";
import { deskNote } from "@/lib/desk-state";
import { requestTime } from "@/lib/now";
import { loadCryptoSnapshot, loadHftSnapshot, loadSnapshot, type CryptoResult } from "@/lib/snapshot";
import "./globals.css";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: { default: "Trading Lab status", template: "%s | Trading Lab" },
  description: "Private, read-only status of the paper-trading research lab.",
  robots: { index: false, follow: false, nocache: true, googleBot: { index: false, follow: false } },
  referrer: "no-referrer",
  formatDetection: { telephone: false, email: false, address: false },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: [
    { media: "(prefers-color-scheme: dark)", color: "#0f1519" },
    { media: "(prefers-color-scheme: light)", color: "#f2f4f5" },
  ],
};

function foot(
  s: { run_id?: string | null; schema_version?: number | null; redaction?: string | null; withheld?: number | null } | null,
): FooterSnapshot | null {
  return s
    ? { runId: s.run_id ?? null, schemaVersion: s.schema_version ?? null, redaction: s.redaction ?? null, withheld: s.withheld ?? null }
    : null;
}

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  // A closed desk's pages draw nothing from its snapshot (DEC-0036), so the layout does not read it; /api/health still does.
  const cryptoClosed = deskNote("crypto").state === "closed";
  const [result, crypto, hft] = await Promise.all([
    loadSnapshot(),
    cryptoClosed ? Promise.resolve<CryptoResult>({ status: "missing" }) : loadCryptoSnapshot(),
    loadHftSnapshot(),
  ]);
  const snap = result.status === "ok" ? result.snapshot : null;
  const hsnap = hft.status === "ok" ? hft.snapshot : null;
  const nonce = (await headers()).get("x-nonce") ?? undefined;
  return (
    <html lang="en-AU" className={`dark ${GeistSans.variable} ${GeistMono.variable}`} suppressHydrationWarning>
      <head>
        <script nonce={nonce} suppressHydrationWarning dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      </head>
      <body className="min-h-dvh">
        <a
          href="#main"
          className="bg-primary text-primary-foreground sr-only z-50 rounded-md px-3 py-2 focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
        >
          Skip to content
        </a>
        <SiteHeader result={result} crypto={crypto} hft={hft} now={requestTime().getTime()} />
        {result.status === "ok" && result.source === "fixture" ? (
          <div className="bg-info-soft text-info border-b">
            <p className="mx-auto flex max-w-6xl items-center gap-2 px-4 py-1.5 text-xs sm:px-6">
              <FlaskConical aria-hidden className="size-3.5" />
              Fixture data (DASHBOARD_FIXTURE=1). Nothing on this page is live.
            </p>
          </div>
        ) : null}
        <main id="main" className="mx-auto grid max-w-6xl gap-5 px-4 py-5 sm:px-6 sm:py-6">
          {children}
        </main>
        <footer className="text-muted-foreground mx-auto max-w-6xl px-4 pb-8 text-xs sm:px-6">
          <p>
            Read-only view: this site cannot place, cancel or change anything.{" "}
            <HoverLink href="/glossary" className="hover:text-foreground underline underline-offset-2">
              Glossary
            </HoverLink>
            .
            <SnapshotFooter
              desks={{
                stocks: foot(snap),
                crypto: cryptoClosed ? null : foot(crypto.status === "ok" ? crypto.snapshot : null),
                hft: hsnap ? { runId: hsnap.run_id ?? null, schemaVersion: hsnap.schema_version ?? null, withheld: null } : null,
              }}
            />
          </p>
        </footer>
        <AutoRefresh />
      </body>
    </html>
  );
}
