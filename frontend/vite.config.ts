import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// 開発時は、API（既定では 127.0.0.1:8000）へ、中継する。画面は、業務ルールを持たない（決定 0007）
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://127.0.0.1:8000", "/health": "http://127.0.0.1:8000" } },
  // ブラウザの操作確認（E2E）は、ビルドした画面を、preview で配り、API へ中継する。API の宛先は、環境変数で指定
  preview: { proxy: { "/api": process.env.API_ORIGIN ?? "http://127.0.0.1:8000" } },
});
