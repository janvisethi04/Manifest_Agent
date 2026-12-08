import type { Metadata } from "next";
import type { ReactNode } from "react";
import "../generated/journey.css";

export const metadata: Metadata = {
  title: "Speak It Into Being — Hero",
  icons: { icon: "/favicon.ico" },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return <html lang="en"><body>{children}</body></html>;
}
