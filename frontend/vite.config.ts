import { createLogger, defineConfig, loadEnv } from "vite";
import { readFile } from 'node:fs/promises';
import { existsSync, readFileSync } from 'node:fs';
import { redactLocalLogTokens } from './src/lib/localLogRedaction';
import react from "@vitejs/plugin-react";
import { resolve } from "node:path";
import AutoImport from "unplugin-auto-import/vite";
// import { readdyJsxRuntimeProxyPlugin } from "./vite.jsx-runtime-proxy";

const base = process.env.BASE_PATH || "/";
const isPreview = process.env.IS_PREVIEW ? true : false;
//const proxyPlugins = isPreview ? [readdyJsxRuntimeProxyPlugin()] : [];
// https://vite.dev/config/
export default defineConfig(({ mode, command }) => {
  // Read the local backend address before configuring the dev proxy. All API
  // prefixes belong to the same Django application and must follow this target.
  const env = loadEnv(mode, __dirname, "VITE_API_");
  const apiTarget = process.env.VITE_API_TARGET || env.VITE_API_TARGET || env.VITE_API_PROXY || "http://127.0.0.1:8000";
  // Microsoft Bookings needs an HTTPS ancestor. Use the local certificate on
  // the normal dev port when available; each developer supplies their own
  // ignored .cert files. An explicit opt-in fails clearly if they are absent.
  const certPath = resolve(__dirname, '.cert/localhost.pem');
  const keyPath = resolve(__dirname, '.cert/localhost.key');
  const hasLocalCert = existsSync(certPath) && existsSync(keyPath);
  if (command === 'serve' && process.env.VITE_DEV_HTTPS === '1' && !hasLocalCert) {
    throw new Error('Local HTTPS certificate missing. Create frontend/.cert/localhost.pem and localhost.key (for example with mkcert).');
  }
  const secureDev = command === 'serve' && process.env.VITE_DEV_HTTPS !== '0' && hasLocalCert;
  const localLogger = command === 'serve' && mode === 'eligibility-local' ? createLogger() : undefined;
  if (localLogger) {
    for (const method of ['info', 'warn', 'warnOnce', 'error'] as const) {
      const output = localLogger[method].bind(localLogger);
      localLogger[method] = (message, options) => output(redactLocalLogTokens(message), options);
    }
  }
  return {
  ...(localLogger ? { customLogger: localLogger } : {}),
  // Keep optimized dependencies local even when node_modules is a shared junction.
  cacheDir: resolve(__dirname, ".cache/vite"),
  define: {
    __BASE_PATH__: JSON.stringify(base),
    __IS_PREVIEW__: JSON.stringify(isPreview),
    __READDY_PROJECT_ID__: JSON.stringify(process.env.PROJECT_ID || ""),
    __READDY_VERSION_ID__: JSON.stringify(process.env.VERSION_ID || ""),
    __READDY_AI_DOMAIN__: JSON.stringify(process.env.READDY_AI_DOMAIN || ""),
  },
  plugins: [
    // ...proxyPlugins,
    react(),
    {
      name: 'local-contract-pdf-fixtures',
      apply: 'serve',
      configureServer(server) {
        const fixtures = new Set([
          '/contract-phase8-fictional-unsigned.pdf',
          '/contract-phase8-original-incomplete-unsigned.pdf',
        ]);
        server.middlewares.use(async (request, response, next) => {
          const path = request.url?.split('?', 1)[0];
          if (!path || !fixtures.has(path)) return next();
          try {
            const content = await readFile(resolve(__dirname, 'dev-fixtures', path.slice(1)));
            response.setHeader('Content-Type', 'application/pdf');
            response.end(content);
          } catch {
            response.statusCode = 404;
            response.end('Local contract PDF fixture unavailable.');
          }
        });
      },
    },
    AutoImport({
      include: [/[\\/]src[\\/].*\.[jt]sx?$/],
      exclude: [/[\\/]src[\\/].*(?:__tests__|\.test\.|\.spec\.|mocks)[\\/].*/],
      imports: [
        {
          react: [
            ["default", "React"],
            "useState",
            "useEffect",
            "useContext",
            "useReducer",
            "useCallback",
            "useMemo",
            "useRef",
            "useImperativeHandle",
            "useLayoutEffect",
            "useDebugValue",
            "useDeferredValue",
            "useId",
            "useInsertionEffect",
            "useSyncExternalStore",
            "useTransition",
            "startTransition",
            "lazy",
            "memo",
            "forwardRef",
            "createContext",
            "createElement",
            "cloneElement",
            "isValidElement",
          ],
        },
        {
          "react-router-dom": [
            "useNavigate",
            "useLocation",
            "useParams",
            "useSearchParams",
            "Link",
            "NavLink",
            "Navigate",
            "Outlet",
          ],
        },
        // React i18n
        {
          "react-i18next": ["useTranslation", "Trans"],
        },
        {
          "@/components/feature/AppIcon": ["AppIcon"],
        },
      ],
      // TypeScript already consumes the checked-in declaration file during
      // production builds; regenerating it scans the whole source tree and is
      // the main avoidable cost in the deploy build.
      dts: mode !== 'production',
    }),
  ],
  base,
  optimizeDeps: {
    // Shared by Users, onboarding and audit signatures. Prepare it at startup
    // so opening a lazy page does not first discover/rebundle this dependency.
    include: ['signature_pad'],
  },
  build: {
    // Production ships no source maps. The bundle previously emitted 297 .map files
    // (~22 MB, 71% of the build output) reachable from the deployed site, which hands
    // any visitor the original TypeScript — component logic, code comments, internal
    // file paths and API route names included. No error-monitoring service is wired
    // up (there is no Sentry/Bugsnag/Rollbar/Datadog dependency), so nothing consumes
    // them; if one is added later, switch this to 'hidden' so the maps are emitted for
    // upload but no sourceMappingURL comment points browsers at them.
    //
    // `vite dev` is unaffected: the dev server always serves inline source maps.
    sourcemap: mode === 'production' ? false : true,
    outDir: 'out',
  },
  resolve: {
    alias: {
      "@": resolve(__dirname, "./src"),
    },
  },
    server: {
    port: 3001,
    strictPort: true,
    host: "0.0.0.0",
    ...(secureDev ? { https: {
      cert: readFileSync(certPath),
      key: readFileSync(keyPath),
    } } : {}),
    // Forward API calls to the Django backend so the browser sees them as
    // same-origin (no CORS). Override :8000 with VITE_API_TARGET when another
    // checkout already uses it, for example in .env.development.local.
    proxy: {
      "/curriculum_api": {
        target: apiTarget,
        changeOrigin: true,
      },
      "/coach_api": {
        target: apiTarget,
        changeOrigin: true,
      },
      "/quiz_api": {
        target: apiTarget,
        changeOrigin: true,
      },
      // 127.0.0.1, NOT localhost: on Windows, Node resolves localhost to ::1
      // first and Django listens on IPv4 only — the failed IPv6 attempt costs
      // ~2.3s on EVERY proxied request.
      "/learner_api": {
        target: apiTarget,
        changeOrigin: true,
      },
      "/audit_api": {
        target: apiTarget,
        changeOrigin: true,
      },
      // HOURS-TEST workspace: same Django audit views, cloned database.
      "/hours_test_api": {
        target: apiTarget,
        changeOrigin: true,
      },
      "/manual_audit_api": {
        target: apiTarget,
        changeOrigin: true,
      },
      "/engagement_api": {
        target: apiTarget,
        changeOrigin: true,
      },
      "/enrolment_api": {
        target: apiTarget,
        changeOrigin: true,
      },
      "/progress_reviews_api": {
        target: apiTarget,
        changeOrigin: true,
      },
      // Authentication. Same-origin through the proxy so the kbc_session
      // cookie (HttpOnly, SameSite=Lax) is set on and sent back to :3001.
      "/login_api": {
        target: apiTarget,
        changeOrigin: true,
      },
      "/api": {
        target: apiTarget,
        changeOrigin: true,
      },
      "/ws": {
        target: apiTarget,
        changeOrigin: true,
        ws: true,
      },
      "/media": {
        target: apiTarget,
        changeOrigin: true,
      },
    },
  },
  };
});
