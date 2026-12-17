import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "ssquare Creative Copilot",
  description: "Plan Instagram carousels, posts and stories with ssquare templates — reviewed and approved by you.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
