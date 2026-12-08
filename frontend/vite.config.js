import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { APP_BRAND } from './src/i18n/brand.js'

/** Thay thẻ <title> trong index.html bằng APP_BRAND.webTitle lúc dev/build để giữ một nguồn tên hiển thị duy nhất. */
function injectBrandHtmlTitle(html) {
  return html.replace(/<title>.*?<\/title>/i, `<title>${APP_BRAND.webTitle}</title>`)
}

/** Plugin Vite nhẹ đồng bộ tiêu đề trang HTML gốc từ cấu hình APP_BRAND. */
function brandHtmlTitlePlugin() {
  return {
    name: 'smartcall-brand-html-title',
    transformIndexHtml: injectBrandHtmlTitle,
  }
}

/** Cấu hình build ứng dụng Web; không khởi tạo kết nối tổng đài. */
export default defineConfig({
  plugins: [vue(), brandHtmlTitlePlugin()],
  // Giữ /api ở request; FastAPI khai báo prefix này tường minh, không dùng root_path thay route.
  server: {
    port: 8800,
    strictPort: true,
    proxy: { '/api': { target: 'http://127.0.0.1:8801', changeOrigin: false } },
  },
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
})
