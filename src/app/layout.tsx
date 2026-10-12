import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";
import "@/styles/components.css";

export const metadata: Metadata = {
  title: "Document Intelligence Workspace",
  description: "Upload documents and ask grounded questions.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
