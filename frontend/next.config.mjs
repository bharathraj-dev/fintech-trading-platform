/** @type {import('next').NextConfig} */
const nextConfig = {
	// Emit a self-contained server bundle so the runtime image does not need
	// node_modules. The Dockerfile copies .next/standalone and runs server.js.
	output: "standalone",
	reactStrictMode: true,
	poweredByHeader: false,
};

export default nextConfig;
