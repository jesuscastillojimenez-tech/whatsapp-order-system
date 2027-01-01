import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // PANEL_DIST_DIR permite compilar una versión nueva en otra carpeta mientras el panel sigue funcionando
  // (en pleno servicio); al cambiar de versión las pantallas solo se apagan unos segundos.
  distDir: process.env.PANEL_DIST_DIR || ".next",
};

export default nextConfig;
