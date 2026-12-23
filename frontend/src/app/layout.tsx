import "@fontsource-variable/instrument-sans";
import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Social Media Manager",
  description: "Research, plan, write and schedule social content, with a person approving every post.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
