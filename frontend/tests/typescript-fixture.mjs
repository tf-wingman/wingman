import { registerHooks } from "node:module";
import { existsSync } from "node:fs";

// Node 26 strips these fixtures' types; resolve their existing extensionless imports.
registerHooks({
  resolve(specifier, context, next) {
    if (specifier.startsWith(".") && context.parentURL?.endsWith(".ts")) {
      const candidate = new URL(specifier + ".ts", context.parentURL);
      if (existsSync(candidate)) return next(candidate.href, context);
    }
    return next(specifier, context);
  },
});
