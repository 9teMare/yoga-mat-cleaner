/** @type {import('next').NextConfig} */
const nextConfig = {
  // Static export -> frontend/out, served by FastAPI on the same port (no separate Node server in prod).
  output: "export",
  trailingSlash: true, // /u/ -> out/u/index.html (served by FastAPI StaticFiles)
  images: { unoptimized: true },
};
export default nextConfig;
