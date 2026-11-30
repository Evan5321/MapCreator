// @ts-check
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';

// 以本配置文件所在目录为站点根，避免从仓库根执行 `vite build` 时找不到 index.html。
const webRoot = fileURLToPath(new URL('.', import.meta.url));
// 仓库级静态资源（图标 / 字体 / 许可证），构建时原样拷贝到 dist 根。
const assetsDir = fileURLToPath(new URL('../assets', import.meta.url));

export default defineConfig({
  root: webRoot,
  publicDir: assetsDir,
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    sourcemap: true,
  },
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      // 开发时把 API 与构建产物转发到本地 FastAPI
      '/api': 'http://127.0.0.1:8765',
      '/map': 'http://127.0.0.1:8765',
    },
  },
});
