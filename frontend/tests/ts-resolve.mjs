import fs from 'node:fs';
import path from 'node:path';
import { registerHooks } from 'node:module';
import { fileURLToPath, pathToFileURL } from 'node:url';

/** Resolve extensionless relative TypeScript imports when running native Node 24 tests. */
registerHooks({
  resolve(specifier, context, nextResolve) {
    if ((specifier.startsWith('./') || specifier.startsWith('../')) && !path.extname(specifier)) {
      const parentPath = context.parentURL ? fileURLToPath(context.parentURL) : process.cwd();
      const baseDir = path.dirname(parentPath);
      const candidates = [`${specifier}.ts`, `${specifier}.tsx`, `${specifier}/index.ts`, `${specifier}/index.tsx`];
      for (const rel of candidates) {
        const abs = path.resolve(baseDir, rel);
        if (fs.existsSync(abs)) {
          return nextResolve(pathToFileURL(abs).href, context);
        }
      }
    }
    return nextResolve(specifier, context);
  },
});
