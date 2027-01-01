import { defineConfig } from "vite";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const resourceLicenses = [
  "Fonts/Figtree-OFL.txt", "Providers/LICENSE", "Providers/LICENSE-llamacpp",
];

export default defineConfig({
  plugins: [{
    name: "airflow-resource-licenses",
    generateBundle() {
      for (const license of resourceLicenses) {
        this.emitFile({
          type: "asset",
          fileName: "licenses/" + license,
          source: readFileSync(new URL("../../macos/Resources/" + license, import.meta.url)),
        });
      }
    },
  }],
  build: {
    rollupOptions: {
      input: {
        main: fileURLToPath(new URL("./index.html", import.meta.url)),
        overlay: fileURLToPath(new URL("./overlay.html", import.meta.url)),
        ask: fileURLToPath(new URL("./ask.html", import.meta.url)),
      },
    },
  },
});
