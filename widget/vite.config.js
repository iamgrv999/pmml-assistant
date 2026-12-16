import { defineConfig } from 'vite';

export default defineConfig({
  build: {
    lib: {
      entry: 'src/index.js',
      name: 'PMMLChatbot',
      fileName: 'pmml-chatbot',
      formats: ['iife'],
    },
    rollupOptions: {
      output: {
        assetFileNames: 'pmml-chatbot.[ext]',
      },
    },
    cssCodeSplit: false,
    outDir: 'dist',
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./tests/setup.js'],
  },
});
