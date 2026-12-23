import { GeistMono } from "geist/font/mono";
import { GeistSans } from "geist/font/sans";
import type { Metadata, Viewport } from "next";
import Link from "next/link";
import type { ReactNode } from "react";

import "./globals.css";
import { Providers } from "./providers";

export const metadata: Metadata = {
  metadataBase: new URL(process.env.SITE_URL ?? "http://localhost:3000"),
  title: { default: "OAuth Launchpad", template: "%s · OAuth Launchpad" },
  description:
    "What it takes to set up an OAuth app and get it approved: the steps, the wait, and what an agent can do for you.",
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#fbfbfa" },
    { media: "(prefers-color-scheme: dark)", color: "#101113" },
  ],
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={`${GeistSans.variable} ${GeistMono.variable}`}>
      <body className="flex min-h-dvh flex-col font-sans">
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:m-2 focus:rounded-md focus:bg-ink focus:px-3 focus:py-2 focus:text-paper"
        >
          Skip to content
        </a>
        <header className="border-b border-line">
          <div className="page flex h-14 items-center justify-between gap-4">
            <Link href="/" className="font-semibold tracking-tight">
              OAuth Launchpad
            </Link>
            <nav aria-label="Main" className="flex items-center gap-5 text-sm text-ink-2">
              <Link href="/#library" className="hover:text-ink">
                Library
              </Link>
              <Link href="/how-it-works" className="hover:text-ink">
                How it works
              </Link>
            </nav>
          </div>
        </header>
        <main id="main" className="flex-1">
          <Providers>{children}</Providers>
        </main>
        <footer className="mt-24 border-t border-line">
          <p className="page py-6 text-sm text-ink-3">
            Guides are research, not advice from the providers. Check the linked source before you
            rely on a rule.
          </p>
        </footer>
      </body>
    </html>
  );
}
