import { withWorkflow } from "workflow/next";

export default withWorkflow({
  typescript: { tsconfigPath: "tsconfig.hosted.json" },
  async rewrites() {
    const backend = process.env.RAGOPT_BACKEND_URL?.replace(/\/$/, "");
    return [
      { source: "/", destination: "/_ragopt/index.html" },
      { source: "/app", destination: "/_ragopt/index.html" },
      { source: "/assets/:path*", destination: "/_ragopt/assets/:path*" },
      ...(backend ? [
        { source: "/docs", destination: `${backend}/docs` },
        { source: "/openapi.json", destination: `${backend}/openapi.json` },
      ] : []),
    ];
  },
});
