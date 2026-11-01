import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Read on the server only (ExcelSheetView, lib/forms/xlsx-drawing); loaded from node_modules instead of bundled.
  serverExternalPackages: ["exceljs", "jszip"],
  turbopack: {
    root: __dirname,
  },
};

export default nextConfig;